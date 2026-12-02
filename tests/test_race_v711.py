# -*- coding: utf-8 -*-
"""v7.11 — سباق الجهازين: الوردية والطلبية.

العيوب اللي الاختبارات دي بتحرسها:

1. إغلاق الوردية كان بيقرا ملخص الدرج من غير قفل، وبعدين يقفل. فاتورة
   موبايل تتسجل في اللحظة اللي بينهم: بتتعلق بوردية اتقفلت، وفلوسها مش
   داخلة في الأرقام اللي اتخزنت للوردية. مفيش خطأ ومفيش تحذير.
2. المرتجع: return_sale كان بيفحص الحالة في بايثون بس، فاتنين يرجّعوا نفس
   الفاتورة — مخزون مرتين واسترداد مرتين في الدرج.
3. استلام السواق: mark_picked كان بيقرا الحالة ويحدّثها من غير شرط،
   فسواقين يفتكروا إنهم شايلين نفس الطلبية.
4. التحضير: كان ممكن يرجّع الطلبية «جاهزة» بعد ما خرجت مع السواق.

Run: python3 tests/test_race_v711.py
"""
import os
import re
import shutil
import sys
import tempfile
import threading
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import delivery
from database import DB

APP = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


class _Base(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="race711_")
        self.addCleanup(shutil.rmtree, self.dir, True)
        self.path = os.path.join(self.dir, "pharmacy.db")
        self.db = DB(path=self.path)
        self.addCleanup(self.db.close)
        self.db.set_actor("admin")
        self.did = self.db.add_drug({"trade_en": "Panadol", "strength": "500mg",
                                     "form": "tab", "strips_per_box": 2,
                                     "tablets_per_strip": 10, "buy_price": 10,
                                     "sell_price": 40, "min_stock": 0})
        self.db.conn.execute("INSERT INTO batches(drug_id,expiry,qty_units)"
                             " VALUES(?,?,?)", (self.did, "2030-12-31", 400))
        self.db.conn.commit()
        self.driver = delivery.add_driver(self.db, "سواق", code="123456", user="admin")
        self.shift_id = self._open_shift()

    # ---------------- helpers ----------------
    def _open_shift(self, cashier="admin"):
        sh = self.db.open_shift(cashier, 0)
        return sh["id"] if isinstance(sh, dict) else sh

    def _sell(self, db, shift_id, qty=1, method="cash"):
        return db.create_sale_from_items(
            "admin", [{"drug_id": self.did, "unit": "box", "qty": qty}],
            payment_method=method, shift_id=shift_id, source="mobile")

    def _order(self, qty=1.0, payment_mode="cod"):
        oid = delivery.create_order(
            self.db, [{"drug_id": self.did, "qty_units": int(qty * 20),
                       "qty_display": qty, "unit_price": 40,
                       "line_total": 40 * qty}],
            customer_name="عميل", phone="0100", address="شارع",
            entered_by="admin", delivery_fee=0.0, payment_mode=payment_mode,
            when="2026-12-02")
        return oid

    def _stock(self):
        return self.db.conn.execute(
            "SELECT COALESCE(SUM(qty_units),0) FROM batches WHERE drug_id=?",
            (self.did,)).fetchone()[0]

    def _count(self, sql, args=()):
        return self.db.conn.execute(sql, args).fetchone()[0]


class ShiftCloseRace(_Base):
    """فاتورة موبايل في نفس لحظة إغلاق الوردية."""

    def test_a_sale_handed_a_closed_shift_is_saved_without_a_shift(self):
        """الضمانة المباشرة: الفاتورة تتحفظ، بس مش على درج مقفول."""
        self.db.close_shift(self.shift_id, counted_cash=0, actor="admin")
        sale_id, invoice_no, total, _ = self._sell(self.db, self.shift_id)
        row = self.db.conn.execute(
            "SELECT shift_id FROM sales WHERE id=?", (sale_id,)).fetchone()
        self.assertIsNone(row["shift_id"],
                          "فاتورة اتسجلت على وردية مقفولة (درج اتقفل خلاص)")
        without = self.db.sales_without_shift()
        self.assertIn(invoice_no, [r.get("invoice_no") for r in without],
                      "الفاتورة مش ظاهرة في «مبيعات بدون وردية»")

    def test_the_closed_shift_numbers_do_not_silently_gain_the_late_sale(self):
        self.db.close_shift(self.shift_id, counted_cash=0, actor="admin")
        self._sell(self.db, self.shift_id)
        stored = self.db.conn.execute(
            "SELECT expected_cash FROM shifts WHERE id=?", (self.shift_id,)).fetchone()
        self.assertEqual(round(float(stored["expected_cash"]), 2), 0.0,
                         "أرقام الوردية المقفولة اتغيرت بعد الإغلاق")

    def test_close_and_sale_at_the_same_instant_never_land_on_a_closed_shift(self):
        """السباق الحقيقي: خيط بيقفل وخيط بيبيع في نفس اللحظة."""
        self.db.close_shift(self.shift_id, counted_cash=0, actor="admin")
        for i in range(3):
            shift = self._open_shift()
            errors = []
            barrier = threading.Barrier(2)

            def closer():
                db = DB(path=self.path)
                try:
                    barrier.wait(timeout=10)
                    db.close_shift(shift, counted_cash=0, actor="admin")
                except Exception as e:            # pragma: no cover
                    errors.append("closer: %r" % (e,))
                finally:
                    db.close()

            def seller():
                db = DB(path=self.path)
                try:
                    barrier.wait(timeout=10)
                    self._sell(db, shift)
                except Exception as e:            # pragma: no cover
                    errors.append("seller: %r" % (e,))
                finally:
                    db.close()

            t1 = threading.Thread(target=closer)
            t2 = threading.Thread(target=seller)
            t1.start(); t2.start(); t1.join(20); t2.join(20)
            self.assertEqual(errors, [], "السباق رفع خطأ: %s" % errors)

            closed_at = self.db.conn.execute(
                "SELECT closed_at FROM shifts WHERE id=?", (shift,)).fetchone()["closed_at"]
            late = self.db.conn.execute(
                "SELECT COUNT(*) FROM sales WHERE shift_id=? AND created_at>?",
                (shift, closed_at)).fetchone()[0]
            self.assertEqual(late, 0,
                             "فاتورة اتكتبت بعد الإغلاق واتعلقت بالوردية المقفولة")
            # ولا فاتورة ضاعت: كل بيع اتعمل موجود
            total = self.db.conn.execute(
                "SELECT COUNT(*) FROM sales WHERE source='mobile'").fetchone()[0]
            self.assertEqual(total, i + 1, "بيع ضاع في السباق")

    def test_close_shift_takes_the_write_lock_before_reading_the_drawer(self):
        src = open(os.path.join(APP, "database.py"), encoding="utf-8").read()
        start = src.index("def close_shift(self, shift_id")
        body = src[start:src.index("def add_expense(", start)]
        self.assertIn("BEGIN IMMEDIATE", body)
        self.assertLess(body.index("BEGIN IMMEDIATE"), body.index("shift_summary(shift_id)"),
                        "القفل لازم ييجي قبل قراءة الملخص")


class LateSalesFlag(_Base):
    """الفواتير اللي بتتكتب بعد الإغلاق لازم تبان في سجل الورديات."""

    def test_a_sale_written_after_the_close_is_listed(self):
        self.db.close_shift(self.shift_id, counted_cash=0, actor="admin")
        # السباق نفسه: سطر اتكتب على الوردية المقفولة بعد الإغلاق
        self.db.conn.execute(
            "INSERT INTO sales (invoice_no,date,cashier,subtotal,discount,total,paid,"
            "change_amount,payment_method,status,shift_id,created_at,source,printed_at)"
            " VALUES ('INV-LATE','2026-12-02','mobile',40,0,40,40,0,'cash','completed',?,"
            " '2099-01-01 00:00:01','mobile','')", (self.shift_id,))
        self.db.conn.commit()
        late = self.db.late_sales_for_shift(self.shift_id)
        self.assertEqual(len(late), 1)
        self.assertEqual(late[0]["invoice_no"], "INV-LATE")

    def test_a_normal_close_lists_nothing(self):
        self._sell(self.db, self.shift_id)
        self.db.close_shift(self.shift_id, counted_cash=40, actor="admin")
        self.assertEqual(self.db.late_sales_for_shift(self.shift_id), [])


class DriverPickRace(_Base):
    """سواقين على نفس الطلبية في نفس اللحظة."""

    def _ready_order(self):
        oid = self._order()
        delivery.mark_prepared(self.db, oid, "admin")
        return oid

    def test_two_drivers_picking_at_once_claim_it_once(self):
        oid = self._ready_order()
        d2 = delivery.add_driver(self.db, "سواق ٢", code="654321", user="admin")
        ok, errors = [], []
        barrier = threading.Barrier(2)

        def pick(name, driver_id):
            db = DB(path=self.path)
            try:
                barrier.wait(timeout=10)
                delivery.mark_picked(db, oid, driver_id, ip="10.0.0.1")
                ok.append(name)
            except ValueError as e:
                errors.append(str(e))
            except Exception as e:                # pragma: no cover
                errors.append("unexpected %r" % (e,))
            finally:
                db.close()

        t1 = threading.Thread(target=pick, args=("a", self.driver))
        t2 = threading.Thread(target=pick, args=("b", d2))
        t1.start(); t2.start(); t1.join(20); t2.join(20)

        self.assertEqual(len(ok), 1, "الاتنين فكروا إنهم استلموا الطلبية: %s" % ok)
        self.assertEqual(len(errors), 1)
        self.assertIn("سواق تاني", errors[0])
        logs = self._count("SELECT COUNT(*) FROM delivery_pickup_log WHERE order_id=? AND ok=1",
                           (oid,))
        self.assertEqual(logs, 1, "سجل الاستلام فيه %d سطر" % logs)
        self.assertEqual(delivery.get_order(self.db, oid)["status"], "out")

    def test_a_picked_order_is_never_pushed_back_to_ready(self):
        oid = self._ready_order()
        delivery.mark_picked(self.db, oid, self.driver)
        res = delivery.mark_prepared(self.db, oid, "admin")
        self.assertTrue(res["already"])
        self.assertEqual(delivery.get_order(self.db, oid)["status"], "out",
                         "الطلبية رجعت «جاهزة» وهي مع السواق")

    def test_a_legacy_row_with_no_preparer_is_not_reopened(self):
        oid = self._order()
        self.db.conn.execute(
            "UPDATE delivery_orders SET status='out', prepared_by='' WHERE id=?", (oid,))
        self.db.conn.commit()
        with self.assertRaises(ValueError) as ctx:
            delivery.mark_prepared(self.db, oid, "admin")
        msg = str(ctx.exception)
        self.assertTrue("جاهزة" in msg or "مرحلة التحضير" in msg, msg)
        self.assertEqual(delivery.get_order(self.db, oid)["status"], "out")

    def test_preparing_twice_is_still_quiet(self):
        oid = self._order()
        first = delivery.mark_prepared(self.db, oid, "admin")
        second = delivery.mark_prepared(self.db, oid, "someone_else")
        self.assertFalse(first["already"])
        self.assertTrue(second["already"])
        self.assertEqual(second["prepared_by"], "admin")


class DoubleReturn(_Base):
    """الفاتورة متترجعش مرتين — لا من نفس الجهاز ولا من جهازين."""

    def _delivered(self):
        oid = self._order()
        delivery.mark_prepared(self.db, oid, "admin")
        delivery.mark_picked(self.db, oid, self.driver)
        res = delivery.deliver_order(self.db, oid, "admin", shift_id=self.shift_id)
        return oid, res

    def test_return_sale_cannot_run_twice_on_one_invoice(self):
        oid, res = self._delivered()
        self.assertEqual(self._stock(), 380)
        self.db.return_sale(int(res["sale_id"]), "admin", return_shift_id=self.shift_id)
        self.assertEqual(self._stock(), 400)
        with self.assertRaises(ValueError) as ctx:
            self.db.return_sale(int(res["sale_id"]), "admin", return_shift_id=self.shift_id)
        self.assertTrue("مرتجعة خلاص" in str(ctx.exception)
                        or "لا يمكن إرجاع" in str(ctx.exception), str(ctx.exception))
        self.assertEqual(self._stock(), 400, "المخزون رجع مرتين")
        self.assertEqual(self._count("SELECT COUNT(*) FROM sale_returns WHERE sale_id=?",
                                     (int(res["sale_id"]),)), 1,
                         "الاسترداد اتسجل مرتين في الدرج")

    def test_two_devices_refusing_the_same_order_return_it_once(self):
        oid, res = self._delivered()
        ok, errors = [], []
        barrier = threading.Barrier(2)

        def refuse(name):
            db = DB(path=self.path)
            try:
                barrier.wait(timeout=10)
                delivery.refuse_order(db, oid, name, shift_id=self.shift_id, reason="رفض")
                ok.append(name)
            except ValueError as e:
                errors.append(str(e))
            except Exception as e:                # pragma: no cover
                errors.append("unexpected %r" % (e,))
            finally:
                db.close()

        t1 = threading.Thread(target=refuse, args=("admin",))
        t2 = threading.Thread(target=refuse, args=("mobile",))
        t1.start(); t2.start(); t1.join(20); t2.join(20)

        self.assertEqual(len(ok), 1, "المرتجع اتنفذ من الاتنين: %s" % ok)
        self.assertEqual(len(errors), 1)
        self.assertEqual(self._count("SELECT COUNT(*) FROM sale_returns WHERE sale_id=?",
                                     (int(res["sale_id"]),)), 1)
        self.assertEqual(self._stock(), 400, "المخزون رجع %d مرة"
                         % ((self._stock() - 380) // 20))
        self.assertEqual(delivery.get_order(self.db, oid)["status"], "refused")


class PlainCasesStillWork(_Base):
    """الحالات العادية اللي ممنوع تتغير."""

    def test_full_happy_path(self):
        oid = self._order()
        delivery.mark_prepared(self.db, oid, "admin")
        delivery.mark_picked(self.db, oid, self.driver)
        res = delivery.deliver_order(self.db, oid, "admin", shift_id=self.shift_id)
        self.assertTrue(res["invoice_no"].startswith("INV"))
        self.assertEqual(delivery.get_order(self.db, oid)["status"], "delivered")
        ref = delivery.refuse_order(self.db, oid, "admin", shift_id=self.shift_id)
        self.assertIn("اترجعت الفاتورة", ref["note"])
        self.assertEqual(self._stock(), 400)

    def test_refusing_an_undelivered_order_writes_no_invoice(self):
        oid = self._order()
        delivery.mark_prepared(self.db, oid, "admin")
        delivery.mark_picked(self.db, oid, self.driver)
        ref = delivery.refuse_order(self.db, oid, "admin", shift_id=self.shift_id)
        self.assertIn("مفيش فاتورة", ref["note"])
        self.assertEqual(self._count("SELECT COUNT(*) FROM sales"), 0)
        self.assertEqual(delivery.get_order(self.db, oid)["status"], "refused")

    def test_a_plain_sale_still_lands_on_the_open_shift(self):
        sale_id, _, _, _ = self._sell(self.db, self.shift_id)
        row = self.db.conn.execute("SELECT shift_id FROM sales WHERE id=?",
                                   (sale_id,)).fetchone()
        self.assertEqual(int(row["shift_id"]), int(self.shift_id))
        summ = self.db.shift_summary(self.shift_id)
        self.assertEqual(round(float(summ["expected_cash"]), 2), 40.0)

    def test_version_is_at_least_this_batch(self):
        src = open(os.path.join(APP, "main.py"), encoding="utf-8").read()
        m = re.search(r"صيدلية المؤسسة v(\d+)\.(\d+)", src)
        self.assertIsNotNone(m)
        self.assertGreaterEqual((int(m.group(1)), int(m.group(2))), (7, 11))


if __name__ == "__main__":
    unittest.main(verbosity=2)

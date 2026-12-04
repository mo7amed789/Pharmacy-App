# -*- coding: utf-8 -*-
"""v7.10 — تسليم واحد بس لكل طلبية، حتى لو جهازين سلّموا في نفس اللحظة.

العيب: deliver_order كان بيقرا الطلبية في بايثون («مع السواق؟ ملّهاش
فاتورة؟») وبعدين ينادي البيع. جهازين على نفس الشبكة (لابتوب + موبايل) لو
وصلوا لنفس اللحظة، الاتنين يقراوا نفس الحالة صح، والاتنين يعملوا فاتورة:
مخزون ناقص مرتين وكاش زيادة مرتين.

الإصلاح: قفل كتابة (BEGIN IMMEDIATE) الأول، وتعليم الطلبية «جاري التسليم»
بشرط SQL واحد (WHERE status='out' AND sale_id IS NULL)، والفاتورة بتتسجل
على نفس الاتصال فأول commit بيحفظ الاتنين مع بعض. اللي بيوصل متأخر بيلاقي
sale_id موجود فيرجّع نفس الفاتورة بدل ما يعمل واحدة تانية.

Run: python3 tests/test_delivery_v710.py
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


class TwoDevicesOneOrder(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="dlv710_")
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
        _sh = self.db.open_shift("admin", 0)
        self.shift_id = _sh["id"] if isinstance(_sh, dict) else _sh
        self.oid = self._order()

    # ---------------- helpers ----------------
    def _order(self, qty=1.0):
        oid = delivery.create_order(
            self.db, [{"drug_id": self.did, "qty_units": int(qty * 20),
                       "qty_display": qty, "unit_price": 40,
                       "line_total": 40 * qty}],
            customer_name="عميل", phone="0100", address="شارع",
            entered_by="admin", delivery_fee=0.0, payment_mode="cod",
            when="2026-12-02")
        delivery.mark_prepared(self.db, oid, "admin")
        delivery.mark_picked(self.db, oid, self.driver)
        return oid

    def _stock(self):
        return self.db.conn.execute(
            "SELECT COALESCE(SUM(qty_units),0) FROM batches WHERE drug_id=?",
            (self.did,)).fetchone()[0]

    def _sales_for_order(self):
        return self.db.conn.execute(
            "SELECT id, invoice_no, total, payment_method, shift_id FROM sales"
            " WHERE source='delivery' ORDER BY id").fetchall()

    def _drawer_movements(self):
        """Cash that reached the drawer for this order: the cash sales rows."""
        return [r for r in self._sales_for_order() if r[3] == "cash"]

    # ---------------- the race ----------------
    def test_two_devices_completing_at_once_make_one_invoice(self):
        results, errors = [], []
        barrier = threading.Barrier(2)

        def device(name):
            db = DB(path=self.path)
            try:
                barrier.wait(timeout=10)
                res = delivery.deliver_order(db, self.oid, name, shift_id=self.shift_id)
                results.append(res)
            except Exception as e:            # pragma: no cover - the bug
                errors.append("%s: %r" % (name, e))
            finally:
                db.close()

        t1 = threading.Thread(target=device, args=("admin",))
        t2 = threading.Thread(target=device, args=("mobile",))
        t1.start(); t2.start(); t1.join(20); t2.join(20)

        self.assertEqual(errors, [], "تسليم من جهازين رفع خطأ: %s" % errors)
        sales = self._sales_for_order()
        self.assertEqual(len(sales), 1, "اتعملت %d فاتورة لطلبية واحدة" % len(sales))
        order = delivery.get_order(self.db, self.oid)
        self.assertEqual(order["status"], "delivered")
        self.assertEqual(int(order["sale_id"]), int(sales[0][0]))
        # one stock deduction: 400 - 20 units for a single box
        self.assertEqual(self._stock(), 380, "المخزون اتحرك %d مرة" % ((400 - self._stock()) // 20))
        # one cash movement
        self.assertEqual(len(self._drawer_movements()), 1,
                         "الدرج اتسجل فيه %d حركة كاش" % len(self._drawer_movements()))
        # both callers got the same invoice
        self.assertEqual(len(results), 2)
        self.assertEqual({int(r["sale_id"]) for r in results}, {int(sales[0][0])})

    def test_the_second_completion_returns_the_existing_invoice(self):
        first = delivery.deliver_order(self.db, self.oid, "admin", shift_id=self.shift_id)
        second = delivery.deliver_order(self.db, self.oid, "admin", shift_id=self.shift_id)
        self.assertEqual(int(first["sale_id"]), int(second["sale_id"]))
        self.assertEqual(first["invoice_no"], second["invoice_no"])
        self.assertTrue(second.get("already"))
        self.assertEqual(len(self._sales_for_order()), 1)
        self.assertEqual(self._stock(), 380)

    def test_the_second_completion_is_audited_so_it_leaves_a_trace(self):
        delivery.deliver_order(self.db, self.oid, "admin", shift_id=self.shift_id)
        delivery.deliver_order(self.db, self.oid, "mobile", shift_id=self.shift_id)
        rows = self.db.conn.execute(
            "SELECT action FROM audit_log WHERE action='delivery_delivered_twice'").fetchall()
        self.assertEqual(len(rows), 1)

    # ---------------- crash-shaped leftovers ----------------
    def test_a_row_left_in_delivering_with_a_sale_is_finished_not_duplicated(self):
        res = delivery.deliver_order(self.db, self.oid, "admin", shift_id=self.shift_id)
        # simulate the program dying between the sale commit and the final update
        self.db.conn.execute(
            "UPDATE delivery_orders SET status='delivering' WHERE id=?", (self.oid,))
        self.db.conn.commit()
        again = delivery.deliver_order(self.db, self.oid, "admin", shift_id=self.shift_id)
        self.assertEqual(int(again["sale_id"]), int(res["sale_id"]))
        self.assertEqual(len(self._sales_for_order()), 1)
        self.assertEqual(delivery.get_order(self.db, self.oid)["status"], "delivered")

    def test_an_order_that_is_not_with_a_driver_is_still_refused(self):
        other = delivery.create_order(
            self.db, [{"drug_id": self.did, "qty_units": 20, "qty_display": 1.0,
                       "unit_price": 40, "line_total": 40}],
            customer_name="عميل ٢", phone="0101", address="شارع",
            entered_by="admin", delivery_fee=0.0, payment_mode="cod",
            when="2026-12-02")
        with self.assertRaises(ValueError) as ctx:
            delivery.deliver_order(self.db, other, "admin", shift_id=self.shift_id)
        self.assertIn("مع سواق", str(ctx.exception))
        self.assertEqual(len(self._sales_for_order()), 0)

    def test_a_failed_sale_leaves_the_order_with_the_driver(self):
        # a quantity no batch can serve makes create_sale raise
        oid = self._order(qty=1.0)
        self.db.conn.execute("UPDATE batches SET qty_units=0 WHERE drug_id=?", (self.did,))
        self.db.conn.commit()
        with self.assertRaises(Exception):
            delivery.deliver_order(self.db, oid, "admin", shift_id=self.shift_id)
        order = delivery.get_order(self.db, oid)
        self.assertEqual(order["status"], "out", "الطلبية اتغيرت والبيع فشل")
        self.assertFalse(order.get("sale_id"))
        self.assertEqual(len(self._sales_for_order()), 0)


class DeliverySourceContract(unittest.TestCase):
    def test_the_claim_is_a_conditional_update_not_a_python_check(self):
        src = open(os.path.join(APP, "delivery.py"), encoding="utf-8").read()
        # v7.39: deliver_order gained an optional wait_seconds (the second device
        # waits for the first instead of raising), so match the signature prefix.
        start = src.index("def deliver_order(db, order_id, user, shift_id=None")
        body = src[start:src.index("def refuse_order(", start)]
        self.assertIn("BEGIN IMMEDIATE", src)
        self.assertIn("status='delivering'", body)
        self.assertIn("AND status='out' AND (sale_id IS NULL OR sale_id='')", body)
        self.assertIn("claimed.rowcount", body)
        self.assertIn("_existing_delivery", body)

    def test_delivering_is_not_a_user_selectable_status(self):
        self.assertNotIn("delivering", delivery.STATUSES)
        self.assertIn("delivering", delivery.AR_STATUS)

    def test_version_is_at_least_this_batch(self):
        src = open(os.path.join(APP, "main.py"), encoding="utf-8").read()
        m = re.search(r"صيدلية المؤسسة v(\d+)\.(\d+)", src)
        self.assertIsNotNone(m)
        self.assertGreaterEqual((int(m.group(1)), int(m.group(2))), (7, 10))


if __name__ == "__main__":
    unittest.main(verbosity=2)

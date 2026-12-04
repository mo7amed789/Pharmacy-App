# -*- coding: utf-8 -*-
"""v7.39 — تسليم من جهازين: اللي بيوصل متأخر بياخد الفاتورة، مش رسالة خطأ.

العيب (كان من v7.10): التسليم بيمر بلحظة تكون الطلبية فيها «جاري التسليم»
ولسه ملهاش فاتورة — لأن create_sale_from_items بيعمل commit في النص. جهاز
تاني بيقرا في اللحظة دي كان بيرمي ValueError («الطلبية دي مش مع سواق»)،
فالكاشير بيشوف خطأ بدل ما يشوف إن الطلبية اتسجلت خلاص.

الإصلاح: قبل ما الجهاز التاني ياخد قفل الكتابة، لو لقى الطلبية
«جاري التسليم» بيستنى (من غير قفل) لحد ما الفاتورة تتسجل ويرجّعها. لو
محدش خلّص في الوقت المحدد، بياخد رسالة مفهومة بدل خطأ غامض.

وv7.39 كمان: تحذير الطلبية اللي محدش قبلها بقى بعد ٣ دقايق مش ٥.

Run: python3 tests/test_delivery_v739.py
Exit 0 only if ALL tests pass.
"""
import os
import shutil
import sys
import tempfile
import threading
import time
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import delivery
from database import DB


class TwoDevicesOneOrderV739(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="dlv739_")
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

    def _order(self):
        oid = delivery.create_order(
            self.db, [{"drug_id": self.did, "qty_units": 20, "qty_display": 1,
                       "unit_price": 40, "line_total": 40}],
            customer_name="عميل", phone="0100", address="شارع",
            entered_by="admin", delivery_fee=0.0, payment_mode="cod",
            when="2026-12-04")
        delivery.mark_prepared(self.db, oid, "admin")
        delivery.mark_picked(self.db, oid, self.driver)
        return oid

    def _sales(self):
        return self.db.conn.execute(
            "SELECT id, total, payment_method FROM sales WHERE source='delivery'").fetchall()

    # ---------------- the deterministic interleaving ----------------
    def test_the_second_device_waits_out_the_first_and_gets_its_invoice(self):
        """الجهاز الأول واقف في نص التسليم (الحالة «جاري التسليم» متسجلة،
        والفاتورة لسه)، والجهاز التاني بيوصل في اللحظة دي: لازم يستنى
        وياخد نفس الفاتورة — مش خطأ."""
        inside = threading.Event()
        release = threading.Event()
        first = {}

        def device_one():
            c = DB(path=self.path)
            real = c.create_sale_from_items

            def slow(*a, **k):
                inside.set()          # الحالة «جاري التسليم» اتسجلت خلاص
                release.wait(timeout=10)
                return real(*a, **k)
            c.create_sale_from_items = slow
            try:
                first["res"] = delivery.deliver_order(c, self.oid, "admin",
                                                      shift_id=self.shift_id)
            finally:
                c.close()

        t = threading.Thread(target=device_one)
        t.start()
        self.assertTrue(inside.wait(timeout=10), "الجهاز الأول ما وصلش لحظة التسجيل")

        second = {}

        def device_two():
            c = DB(path=self.path)
            try:
                second["res"] = delivery.deliver_order(c, self.oid, "mobile",
                                                       shift_id=self.shift_id)
            except Exception as e:                     # pragma: no cover - the bug
                second["err"] = repr(e)
            finally:
                c.close()

        t2 = threading.Thread(target=device_two)
        t2.start()
        time.sleep(0.4)            # الجهاز التاني بيسأل والطلبلة لسه «جاري التسليم»
        release.set()              # الجهاز الأول بيخلّص ويكتب الفاتورة
        t.join(20)
        t2.join(20)

        self.assertNotIn("err", second, "الجهاز التاني واخد خطأ بدل الفاتورة: %s"
                         % second.get("err"))
        self.assertEqual(int(second["res"]["sale_id"]), int(first["res"]["sale_id"]))
        self.assertEqual(second["res"]["invoice_no"], first["res"]["invoice_no"])

        # الفلوس والمخزون زي ما هي: فاتورة واحدة، حركة كاش واحدة، خصم مخزون واحد
        sales = self._sales()
        self.assertEqual(len(sales), 1, "اتعملت %d فاتورة لطلبية واحدة" % len(sales))
        self.assertEqual(self.db.conn.execute(
            "SELECT COALESCE(SUM(qty_units),0) FROM batches WHERE drug_id=?",
            (self.did,)).fetchone()[0], 380)
        self.assertEqual(len([s for s in sales if s[2] == "cash"]), 1)
        fresh = delivery.get_order(self.db, self.oid)
        self.assertEqual(fresh["status"], "delivered")
        self.assertEqual(int(fresh["sale_id"]), int(sales[0][0]))

    def test_a_stuck_delivering_row_gives_a_clear_message_not_a_crash(self):
        """لو الطلبية عالقة «جاري التسليم» ومحدش خلّص، الجهاز التاني بياخد
        رسالة مفهومة في وقت قصير، ومبتتعملش فاتورة تانية."""
        self.db.conn.execute("UPDATE delivery_orders SET status='delivering' WHERE id=?",
                             (self.oid,))
        self.db.conn.commit()
        started = time.time()
        with self.assertRaises(ValueError) as ctx:
            delivery.deliver_order(self.db, self.oid, "admin",
                                   shift_id=self.shift_id, wait_seconds=0.3)
        self.assertIn("جهاز تاني", str(ctx.exception))
        self.assertLess(time.time() - started, 5.0)
        self.assertEqual(self._sales(), [])
        self.assertEqual(delivery.get_order(self.db, self.oid)["status"], "delivering")

    def test_the_wait_is_bounded_and_returns_the_normal_result_when_fast(self):
        first = delivery.deliver_order(self.db, self.oid, "admin", shift_id=self.shift_id)
        second = delivery.deliver_order(self.db, self.oid, "mobile", shift_id=self.shift_id)
        self.assertEqual(int(first["sale_id"]), int(second["sale_id"]))
        self.assertEqual(len(self._sales()), 1)


class WarningThresholdV739(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="dlv739b_")
        self.addCleanup(shutil.rmtree, self.dir, True)
        self.db = DB(path=os.path.join(self.dir, "pharmacy.db"))
        self.addCleanup(self.db.close)
        self.db.set_actor("admin")
        self.did = self.db.add_drug({"trade_en": "P", "strength": "500mg", "form": "tab",
                                     "strips_per_box": 2, "tablets_per_strip": 10,
                                     "buy_price": 10, "sell_price": 40, "min_stock": 0})
        self.db.conn.execute("INSERT INTO batches(drug_id,expiry,qty_units) VALUES(?,?,?)",
                             (self.did, "2030-12-31", 100))
        self.db.conn.commit()

    def _order_minutes_ago(self, minutes):
        from datetime import datetime, timedelta
        oid = delivery.create_order(
            self.db, [{"drug_id": self.did, "qty_units": 20, "qty_display": 1,
                       "unit_price": 40, "line_total": 40}],
            customer_name="ع", entered_by="admin", payment_mode="cod", when="2026-12-04")
        stamp = (datetime.now() - timedelta(minutes=minutes)).isoformat(timespec="seconds")
        self.db.conn.execute("UPDATE delivery_orders SET entered_at=? WHERE id=?",
                             (stamp, oid))
        self.db.conn.commit()
        return oid

    def test_threshold_is_three_minutes(self):
        self.assertEqual(delivery.UNACCEPTED_WARN_MIN, 3)

    def test_warning_fires_at_three_minutes_not_before(self):
        self._order_minutes_ago(2)
        self.assertEqual(delivery.unaccepted_summary(self.db)["late"], 0)
        self._order_minutes_ago(4)
        s = delivery.unaccepted_summary(self.db)
        self.assertEqual(s["count"], 2)
        self.assertEqual(s["late"], 1)
        self.assertGreaterEqual(s["oldest_min"], 4)
        self.assertEqual(s["warn_min"], 3)


if __name__ == "__main__":
    unittest.main(verbosity=2)

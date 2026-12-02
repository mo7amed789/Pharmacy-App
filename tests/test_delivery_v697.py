# -*- coding: utf-8 -*-
"""v6.97 — استلام السواق في معاملة واحدة.

قبل كده كان فيه commit بين تحديث الطلبية وسطر سجل الاستلام: لو الجهاز
وقع في النص، الطلبية تفضل «خرجت مع السواق» ومفيش دليل مين خدها.
دلوقتي يا الاتنين يا ولا واحد.

Run: python3 tests/test_delivery_v697.py
"""
import os
import shutil
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import delivery
from database import DB

SRC = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


class PickupTransactionTests(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="dlv697_")
        self.addCleanup(shutil.rmtree, self.dir, True)
        self.db = DB(path=os.path.join(self.dir, "pharmacy.db"))
        self.addCleanup(self.db.close)
        self.db.set_actor("admin")
        self.did = self.db.add_drug({"trade_en": "Panadol", "strength": "500mg",
                                     "form": "tab", "strips_per_box": 2,
                                     "tablets_per_strip": 10, "buy_price": 10,
                                     "sell_price": 40, "min_stock": 0})
        self.db.conn.execute("INSERT INTO batches(drug_id,expiry,qty_units)"
                             " VALUES(?,?,?)", (self.did, "2030-12-31", 100))
        self.db.conn.commit()
        self.order = delivery.create_order(
            self.db, [{"drug_id": self.did, "qty_units": 10, "qty_display": 0.5,
                       "unit_price": 40, "line_total": 400}],
            customer_name="عميل", phone="0100", address="شارع",
            entered_by="admin", delivery_fee=0, payment_mode="cod",
            when="2026-12-01")
        delivery.mark_prepared(self.db, self.order, "admin")
        self.driver = delivery.add_driver(self.db, "سواق", code="123456", user="admin")

    def _status(self):
        row = self.db.conn.execute(
            "SELECT status, driver_id, picked_at FROM delivery_orders WHERE id=?",
            (self.order,)).fetchone()
        return dict(row)

    def test_a_good_pickup_writes_both_rows(self):
        delivery.mark_picked(self.db, self.order, self.driver, ip="1.2.3.4")
        st = self._status()
        self.assertEqual("out", st["status"])
        self.assertEqual(self.driver, st["driver_id"])
        logs = self.db.conn.execute(
            "SELECT * FROM delivery_pickup_log WHERE order_id=? AND ok=1",
            (self.order,)).fetchall()
        self.assertEqual(1, len(logs))

    def test_a_failure_while_logging_leaves_the_order_untouched(self):
        before = self._status()
        # نخلي سطر السجل يفشل زي ما الكهربا بتقطع في النص
        self.db.conn.execute("DROP TABLE delivery_pickup_log")
        self.db.conn.commit()
        with self.assertRaises(Exception):
            delivery.mark_picked(self.db, self.order, self.driver, ip="1.2.3.4")
        after = self._status()
        self.assertEqual(before["status"], after["status"])
        self.assertEqual(before["driver_id"], after["driver_id"])
        self.assertEqual(before["picked_at"], after["picked_at"])

    def test_the_order_can_still_be_picked_up_after_that_failure(self):
        self.db.conn.execute("DROP TABLE delivery_pickup_log")
        self.db.conn.commit()
        with self.assertRaises(Exception):
            delivery.mark_picked(self.db, self.order, self.driver)
        self.db.conn.execute(
            "CREATE TABLE delivery_pickup_log (id INTEGER PRIMARY KEY AUTOINCREMENT,"
            " order_id INTEGER, driver_id INTEGER, ok INTEGER, reason TEXT,"
            " ip TEXT, created_at TEXT)")
        self.db.conn.commit()
        delivery.mark_picked(self.db, self.order, self.driver)
        self.assertEqual("out", self._status()["status"])


class WiringTests(unittest.TestCase):
    def test_mark_picked_has_one_commit(self):
        src = open(os.path.join(SRC, "delivery.py"), encoding="utf-8").read()
        start = src.index("def mark_picked(")
        end = src.index("def log_pickup_fail(")
        body = src[start:end]
        self.assertEqual(1, body.count("db.conn.commit()"), body)
        self.assertIn("db.conn.rollback()", body)

    def test_licence_cards_are_not_committed(self):
        src = open(os.path.join(SRC, ".gitignore"), encoding="utf-8").read()
        self.assertIn("licence_cards/", src)

    def test_run_all_registers_this_test(self):
        src = open(os.path.join(SRC, "tests", "run_all.py"), encoding="utf-8").read()
        self.assertIn('"test_delivery_v697.py"', src)


if __name__ == "__main__":
    unittest.main(verbosity=2)

# -*- coding: utf-8 -*-
"""v6.99 — الطلبية بتتحاسب بسعرها هي، مش بسعر الرف النهارده.

الحالة اللي كانت بتوجع: طلبية اتاخدت على 40، السعر اتغيّر لـ45 قبل
التسليم، والفاتورة اتسجلت 45 — والسواق حصّل 40، فدرج الشيفت يطلع ناقص.

Run: python3 tests/test_delivery_v699.py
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


class OrderPriceTests(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="dlv699_")
        self.addCleanup(shutil.rmtree, self.dir, True)
        self.db = DB(path=os.path.join(self.dir, "pharmacy.db"))
        self.addCleanup(self.db.close)
        self.db.set_actor("admin")
        self.did = self.db.add_drug({"trade_en": "Panadol", "strength": "500mg",
                                     "form": "tab", "strips_per_box": 2,
                                     "tablets_per_strip": 10, "buy_price": 10,
                                     "sell_price": 40, "min_stock": 0})
        self.db.conn.execute("INSERT INTO batches(drug_id,expiry,qty_units)"
                             " VALUES(?,?,?)", (self.did, "2030-12-31", 200))
        self.db.conn.commit()
        self.driver = delivery.add_driver(self.db, "سواق", code="123456", user="admin")

    def _fields(self, sell=40):
        return {"trade_en": "Panadol", "strength": "500mg", "form": "tab",
                "strips_per_box": 2, "tablets_per_strip": 10, "buy_price": 10,
                "sell_price": sell, "min_stock": 0}

    def _order(self, unit_price=40, line_total=40, qty=1.0):
        oid = delivery.create_order(
            self.db, [{"drug_id": self.did, "qty_units": int(qty * 20),
                       "qty_display": qty, "unit_price": unit_price,
                       "line_total": line_total}],
            customer_name="عميل", phone="0100", address="شارع",
            entered_by="admin", delivery_fee=0, payment_mode="cod",
            when="2026-12-01")
        delivery.mark_prepared(self.db, oid, "admin")
        delivery.mark_picked(self.db, oid, self.driver)
        return oid

    def _deliver(self, oid):
        return delivery.deliver_order(self.db, oid, "admin")

    # ---------- the 40 → 45 case ----------
    def test_a_price_change_never_rewrites_the_customer_bill(self):
        oid = self._order(unit_price=40, line_total=40)
        self.assertEqual(40.0, delivery.get_order(self.db, oid)["total"])
        self.db.update_drug(self.did, self._fields(sell=45))
        res = self._deliver(oid)
        self.assertEqual(40.0, res["total"])                      # الفاتورة
        self.assertEqual(40.0, delivery.get_order(self.db, oid)["total"])   # الطلبية
        sale = self.db.conn.execute("SELECT total FROM sales WHERE id=?",
                                    (res["sale_id"],)).fetchone()
        self.assertEqual(40.0, float(sale["total"]))
        # اللي مع السواق = اللي حصّله = 40
        due = delivery.cash_due_for_driver(self.db, self.driver)
        self.assertEqual(40.0, due["cash"])

    def test_the_order_row_keeps_its_own_total(self):
        oid = self._order(unit_price=40, line_total=40)
        self.db.update_drug(self.did, self._fields(sell=45))
        self._deliver(oid)
        self.assertEqual(40.0, delivery.get_order(self.db, oid)["total"])

    # ---------- unchanged behaviour ----------
    def test_a_same_price_delivery_is_unchanged(self):
        oid = self._order(unit_price=40, line_total=40)
        res = self._deliver(oid)
        self.assertEqual(40.0, res["total"])
        self.assertEqual(40.0, delivery.get_order(self.db, oid)["total"])

    def test_a_line_discount_on_the_order_is_carried_through(self):
        oid = self._order(unit_price=40, line_total=35)
        res = self._deliver(oid)
        self.assertEqual(35.0, res["total"])

    def test_a_lower_catalog_price_does_not_lower_the_bill(self):
        oid = self._order(unit_price=40, line_total=40)
        self.db.update_drug(self.did, self._fields(sell=30))
        self.assertEqual(40.0, self._deliver(oid)["total"])

    # ---------- the fallback ----------
    def test_an_order_with_no_captured_price_still_delivers(self):
        oid = self._order(unit_price=40, line_total=40)
        self.db.conn.execute("UPDATE delivery_order_items SET unit_price=NULL"
                             " WHERE order_id=?", (oid,))
        self.db.conn.commit()
        res = self._deliver(oid)          # مفيش استثناء
        self.assertEqual(40.0, res["total"])   # سعر الكتالوج

    def test_a_zero_price_falls_back_too(self):
        oid = self._order(unit_price=0, line_total=0)
        res = self._deliver(oid)
        self.assertEqual(40.0, res["total"])


class WiringTests(unittest.TestCase):
    def test_the_order_total_is_not_overwritten(self):
        src = open(os.path.join(SRC, "delivery.py"), encoding="utf-8").read()
        start = src.index("def deliver_order(")
        end = src.index("def refuse_order(")
        body = src[start:end]
        self.assertNotIn("deliver_shift_id=?, total=?", body)

    def test_items_spec_carries_the_order_price(self):
        src = open(os.path.join(SRC, "delivery.py"), encoding="utf-8").read()
        start = src.index("def _items_spec(")
        end = src.index("def deliver_order(")
        body = src[start:end]
        self.assertIn('spec_item["unit_price"] = up', body)
        self.assertIn('spec_item["discount"] = disc', body)

    def test_the_shared_sale_builder_carries_the_price(self):
        src = open(os.path.join(SRC, "database.py"), encoding="utf-8").read()
        start = src.index("def create_sale_from_items(")
        end = src.index("def ", src.index("return self.create_sale(", start))
        self.assertIn('spec_item["unit_price"] = spec.get("unit_price")',
                      src[start:end])

    def test_run_all_registers_this_test(self):
        src = open(os.path.join(SRC, "tests", "run_all.py"), encoding="utf-8").read()
        self.assertIn('"test_delivery_v699.py"', src)


if __name__ == "__main__":
    unittest.main(verbosity=2)

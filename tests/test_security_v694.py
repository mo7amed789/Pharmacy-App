# -*- coding: utf-8 -*-
"""v6.94 — تعديل المخزون وأسعار الوحدات: الحماية في طبقة البيانات.

نفس قاعدة v6.89/v6.90: الكاشير مش بيعمل الحاجات دي من الشاشة أصلاً،
والحماية هنا بتقفل طريق الـPython console. سلوك الكاشير ما اتغيّرش.

Run: python3 tests/test_security_v694.py
"""
import os
import shutil
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import database


class GuardTests(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="sec694_")
        self.addCleanup(shutil.rmtree, self.dir, True)
        self.db = database.DB(os.path.join(self.dir, "pharmacy.db"))
        self.addCleanup(self.db.close)
        self.admin = "admin"
        self.cash = "cashier"
        self.addCleanup(setattr, self.db, "actor", "")
        self.drug = self.db.add_drug({"trade_en": "Panadol", "strength": "500mg",
                                      "form": "tab", "strips_per_box": 10,
                                      "tablets_per_strip": 10, "buy_price": 5,
                                      "sell_price": 8, "min_stock": 2})
        self.sup = self.db.add_supplier("مورد", "0100", "")
        self.db.record_purchase(
            self.sup, "PUR-1",
            [{"drug": self.db.get_drug(self.drug), "qty_boxes": 5,
              "buy_price": 5.0, "sell_price": 8.0, "batch_no": "B1",
              "expiry": "2030-12-31"}], paid=25.0, user=self.admin)
        self.unit = self.db.add_drug_unit(self.drug, "شريط", 10, 1.5)

    def as_user(self, name):
        self.db.set_actor(name)
        return self.db

    # ---------- stock ----------
    def test_a_cashier_cannot_adjust_stock_from_the_database_layer(self):
        self.as_user("cashier")
        with self.assertRaises(PermissionError):
            self.db.adjust_stock(self.drug, -3, "تالف", "cashier")

    def test_an_admin_can_still_adjust_stock(self):
        self.as_user("admin")
        self.db.adjust_stock(self.drug, -3, "تالف", "admin")   # مش بيرفع استثناء

    def test_a_script_with_no_user_still_works(self):
        self.as_user("")
        self.db.adjust_stock(self.drug, 5, "جرد", "")

    # ---------- unit prices ----------
    def test_a_cashier_cannot_change_a_unit_price(self):
        self.as_user("cashier")
        with self.assertRaises(PermissionError):
            self.db.update_drug_unit(self.unit, sell_price=0.5)

    def test_a_cashier_cannot_add_or_delete_units(self):
        self.as_user("cashier")
        with self.assertRaises(PermissionError):
            self.db.add_drug_unit(self.drug, "علبة", 100, 70.0)
        with self.assertRaises(PermissionError):
            self.db.delete_drug_unit(self.unit)

    def test_an_admin_can_change_a_unit_price(self):
        self.as_user("admin")
        self.assertTrue(self.db.update_drug_unit(self.unit, sell_price=1.75))

    # ---------- the cashier's own job is untouched ----------
    def test_a_cashier_can_still_sell_and_read(self):
        self.as_user("cashier")
        sid, no, total, change = self.db.create_sale(
            "cashier", [{"drug": self.db.get_drug(self.drug), "pack_level": "box",
                      "qty_display": 1}])
        self.assertTrue(sid)
        self.assertEqual(1, len(self.db.sales_on()))
        self.assertTrue(self.db.get_drug(self.drug))


class WiringTests(unittest.TestCase):
    def test_every_owner_only_stock_and_price_method_is_guarded(self):
        src = open(os.path.join(os.path.dirname(os.path.dirname(
            os.path.abspath(__file__))), "database.py"), encoding="utf-8").read()
        for name in ("adjust_stock", "add_drug_unit", "update_drug_unit",
                     "delete_drug_unit"):
            start = src.index("def %s(" % name)
            body = src[start:start + 400]
            self.assertIn("_guard_admin()", body, name)

    def test_run_all_registers_this_test(self):
        src = open(os.path.join(os.path.dirname(os.path.dirname(
            os.path.abspath(__file__))), "tests", "run_all.py"), encoding="utf-8").read()
        self.assertIn('"test_security_v694.py"', src)


if __name__ == "__main__":
    unittest.main(verbosity=2)

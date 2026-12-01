# -*- coding: utf-8 -*-
"""v6.95 — أماكن الأصناف والجرعات: الحماية في طبقة البيانات.

الشاشتين دول أصلاً للمدير بس، فالحماية هنا بتقفل طريق الـPython console
من غير ما تغيّر أي حاجة في شغل الكاشير.

Run: python3 tests/test_security_v695.py
"""
import os
import shutil
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import database

SRC = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


class GuardTests(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="sec695_")
        self.addCleanup(shutil.rmtree, self.dir, True)
        self.db = database.DB(os.path.join(self.dir, "pharmacy.db"))
        self.addCleanup(self.db.close)
        self.addCleanup(setattr, self.db, "actor", "")
        self.drug = self.db.add_drug({"trade_en": "Panadol", "strength": "500mg",
                                      "form": "tab", "strips_per_box": 10,
                                      "tablets_per_strip": 10, "buy_price": 5,
                                      "sell_price": 8, "min_stock": 2})
        sup = self.db.add_supplier("مورد", "0100", "")
        self.db.record_purchase(
            sup, "PUR-1",
            [{"drug": self.db.get_drug(self.drug), "qty_boxes": 5,
              "buy_price": 5.0, "sell_price": 8.0, "batch_no": "B1",
              "expiry": "2030-12-31"}], paid=25.0, user="")
        self.loc = self.db.add_location("رف A")
        self.dose = self.db.add_dosage(code="D1", name_ar="مرتين", name_en="twice")

    # ---------- cashier ----------
    def test_a_cashier_cannot_touch_locations(self):
        self.db.set_actor("cashier")
        with self.assertRaises(PermissionError):
            self.db.add_location("رف B")
        with self.assertRaises(PermissionError):
            self.db.set_drug_location(self.drug, self.loc)
        with self.assertRaises(PermissionError):
            self.db.delete_location(self.loc)

    def test_a_cashier_cannot_touch_dosages(self):
        self.db.set_actor("cashier")
        with self.assertRaises(PermissionError):
            self.db.add_dosage(code="D2", name_ar="تلاتة", name_en="three")
        with self.assertRaises(PermissionError):
            self.db.delete_dosage(self.dose)

    # ---------- admin and scripts ----------
    def test_an_admin_can_still_manage_both(self):
        self.db.set_actor("admin")
        shelf = self.db.add_location("رف B")
        self.assertTrue(shelf)
        self.db.set_drug_location(self.drug, shelf)
        self.db.delete_location(self.loc)
        did = self.db.add_dosage(code="D3", name_ar="تلاتة", name_en="three")
        self.assertTrue(did)
        self.db.delete_dosage(self.dose)

    def test_a_script_with_no_user_still_works(self):
        self.db.set_actor("")
        self.assertTrue(self.db.add_location("رف C"))
        self.assertTrue(self.db.add_dosage(code="D4", name_ar="أربعة", name_en="four"))

    # ---------- the cashier's own job ----------
    def test_a_cashier_can_still_sell_and_read_master_data(self):
        self.db.set_actor("cashier")
        sid, no, total, change = self.db.create_sale(
            "cashier", [{"drug": self.db.get_drug(self.drug), "pack_level": "box",
                         "qty_display": 1}])
        self.assertTrue(sid)
        self.assertTrue(self.db.locations())
        self.assertTrue(self.db.dosages())


class WiringTests(unittest.TestCase):
    def _src(self, *p):
        return open(os.path.join(SRC, *p), encoding="utf-8").read()

    def test_every_master_data_method_is_guarded(self):
        src = self._src("database.py")
        for name in ("add_location", "delete_location", "set_drug_location",
                     "add_dosage", "delete_dosage"):
            start = src.index("def %s(" % name)
            self.assertIn("_guard_admin()", src[start:start + 400], name)

    def test_the_licence_card_title_has_no_emoji(self):
        self.assertNotIn("🔑", self._src("licence_ui.py"))

    def test_run_all_registers_this_test(self):
        self.assertIn('"test_security_v695.py"', self._src("tests", "run_all.py"))


if __name__ == "__main__":
    unittest.main(verbosity=2)

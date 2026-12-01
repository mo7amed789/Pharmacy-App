# -*- coding: utf-8 -*-
"""v6.90 — البند 7، الشريحة الثانية: الإعدادات المالية والاستيراد للمدير بس.

شاشة الإعدادات بتظهر للمدير فقط، لكن الدوال نفسها مكانتش بتسأل مين
بينادي. دلوقتي: مفاتيح الإعدادات المسجّلة (أسعار، حدود آجل، عدّ الدرج،
اسم الصيدلية...) واستيراد ملف الأصناف بيرفضوا لو المستخدم مش مدير.
إعدادات الواجهة العادية (لون، خط) زي ما هي — الكاشير بيغيّرها لنفسه.

Run: python3 tests/test_security_v690.py
"""
import os
import shutil
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import database

SRC = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


class SettingsGuardTests(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="sec690_")
        self.addCleanup(shutil.rmtree, self.dir, True)
        self.db = database.DB(os.path.join(self.dir, "pharmacy.db"))
        self.addCleanup(self.db.close)

    def test_a_cashier_cannot_change_a_money_setting(self):
        self.db.set_actor("cashier")
        for key in ("credit_default_limit", "shift_count_tolerance",
                    "shift_diff_reason", "expiry_near_days", "pharmacy_name"):
            with self.assertRaises(PermissionError, msg=key):
                self.db.set_setting(key, "999")

    def test_the_admin_can_change_them(self):
        self.db.set_actor("admin")
        self.db.set_setting("credit_default_limit", "500")
        self.assertEqual("500", self.db.get_setting("credit_default_limit"))

    def test_a_cashier_can_still_change_their_own_ui_preferences(self):
        self.db.set_actor("cashier")
        self.db.set_setting("ui_accent", "blue")
        self.assertEqual("blue", self.db.get_setting("ui_accent"))

    def test_no_actor_means_no_change_for_scripts(self):
        self.db.actor = ""
        self.db.set_setting("credit_default_limit", "250")
        self.assertEqual("250", self.db.get_setting("credit_default_limit"))


class ImportGuardTests(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="sec690b_")
        self.addCleanup(shutil.rmtree, self.dir, True)
        self.db = database.DB(os.path.join(self.dir, "pharmacy.db"))
        self.addCleanup(self.db.close)
        self.csv = os.path.join(self.dir, "drugs.csv")
        with open(self.csv, "w", encoding="utf-8-sig", newline="") as f:
            f.write("trade_en,trade_ar,strength,form,strips_per_box,tablets_per_strip,"
                    "buy_price,sell_price,min_stock\n")
            f.write("TestDrug,دواء,500mg,tab,10,10,5,8,3\n")

    def test_a_cashier_cannot_import_a_price_list(self):
        self.db.set_actor("cashier")
        with self.assertRaises(PermissionError):
            self.db.import_drugs_csv(self.csv)

    def test_the_admin_can_import(self):
        self.db.set_actor("admin")
        res = self.db.import_drugs_csv(self.csv)
        first = res[0] if isinstance(res, tuple) else res
        self.assertGreaterEqual(int(first or 0), 1)


class WiringTests(unittest.TestCase):
    def test_the_guard_is_wired(self):
        src = open(os.path.join(SRC, "database.py"), encoding="utf-8").read()
        body = src.split("def set_setting(self, key, value):", 1)[1][:400]
        self.assertIn("self._guard_admin()", body)
        imp = src.split("def import_drugs_csv(self, path, user=", 1)[1][:600]
        self.assertIn("self._guard_admin()", imp)

    def test_run_all_registers_this_test(self):
        src = open(os.path.join(SRC, "tests", "run_all.py"), encoding="utf-8").read()
        self.assertIn('"test_security_v690.py"', src)


if __name__ == "__main__":
    unittest.main(verbosity=2)

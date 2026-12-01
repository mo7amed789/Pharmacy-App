# -*- coding: utf-8 -*-
"""v6.89 — حماية المدير بقت في قاعدة البيانات، مش في الشاشة بس.

الثغرة (من مراجعة الأمان، البند 7): شاشة الكاشير بتمنع تعديل الأصناف
والأسعار، لكن دوال قاعدة البيانات نفسها مكانتش بتسأل مين اللي بينادي.
كاشير فاتح Python console كان يقدر يعدّل سعر.

اللي بيتغير هنا: add_drug و update_drug بيرفضوا لو المستخدم المسجّل
مش مدير. مسار المزامنة والاستيراد الداخلي (_commit=False) زي ما هو،
والاختبارات اللي مبتسجّلش مستخدم زي ما هي.

Run: python3 tests/test_security_v689.py
"""
import os
import shutil
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import database

SRC = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _drug(**kw):
    fields = {"trade_en": "Panadol", "trade_ar": "بنادول", "strength": "500mg",
              "form": "tab", "strips_per_box": 10, "tablets_per_strip": 10,
              "buy_price": 10.0, "sell_price": 15.0, "min_stock": 5}
    fields.update(kw)
    return fields


class RoleGuardTests(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="sec689_")
        self.addCleanup(shutil.rmtree, self.dir, True)
        self.db = database.DB(os.path.join(self.dir, "pharmacy.db"))
        self.addCleanup(self.db.close)
        self.drug_id = self.db.add_drug(_drug())
        self.addCleanup(setattr, self.db, "actor", "")

    def test_a_cashier_cannot_change_a_price(self):
        self.db.set_actor("cashier")
        with self.assertRaises(PermissionError):
            self.db.update_drug(self.drug_id, _drug(sell_price=99.0))
        row = self.db.conn.execute(
            "SELECT sell_price FROM drugs WHERE id=?", (self.drug_id,)).fetchone()
        self.assertEqual(15.0, float(row["sell_price"]))

    def test_a_cashier_cannot_add_a_drug(self):
        self.db.set_actor("cashier")
        with self.assertRaises(PermissionError):
            self.db.add_drug(_drug(trade_en="NewDrug"))

    def test_the_admin_can_do_both(self):
        self.db.set_actor("admin")
        self.db.update_drug(self.drug_id, _drug(sell_price=20.0))
        row = self.db.conn.execute(
            "SELECT sell_price FROM drugs WHERE id=?", (self.drug_id,)).fetchone()
        self.assertEqual(20.0, float(row["sell_price"]))
        self.db.add_drug(_drug(trade_en="AdminDrug"))

    def test_the_sync_and_import_paths_keep_working_for_a_cashier(self):
        # المزامنة والاستيراد بينادوا الدوال بـ _commit=False من جوه البرنامج
        self.db.set_actor("cashier")
        self.db.update_drug(self.drug_id, _drug(sell_price=17.5), _commit=False)
        self.db.add_drug(_drug(trade_en="SyncDrug"), _commit=False)
        self.db.conn.commit()
        row = self.db.conn.execute(
            "SELECT sell_price FROM drugs WHERE id=?", (self.drug_id,)).fetchone()
        self.assertEqual(17.5, float(row["sell_price"]))

    def test_no_actor_means_no_change_for_scripts_and_tests(self):
        self.db.actor = ""
        self.db.update_drug(self.drug_id, _drug(sell_price=18.0))
        row = self.db.conn.execute(
            "SELECT sell_price FROM drugs WHERE id=?", (self.drug_id,)).fetchone()
        self.assertEqual(18.0, float(row["sell_price"]))

    def test_the_refusal_message_is_arabic(self):
        self.db.set_actor("cashier")
        try:
            self.db.update_drug(self.drug_id, _drug(sell_price=99.0))
        except PermissionError as e:
            self.assertIn("للمدير فقط", str(e))
        else:
            self.fail("no refusal")


class WiringTests(unittest.TestCase):
    def test_the_guard_is_in_both_write_paths(self):
        src = open(os.path.join(SRC, "database.py"), encoding="utf-8").read()
        self.assertIn("def _guard_admin(self):", src)
        add = src.split("def add_drug(self, fields, _commit=True):", 1)[1][:200]
        upd = src.split("def update_drug(self, drug_id, fields, _commit=True):", 1)[1][:400]
        self.assertIn("self._guard_admin()", add)
        self.assertIn("self._guard_admin()", upd)


if __name__ == "__main__":
    unittest.main(verbosity=2)

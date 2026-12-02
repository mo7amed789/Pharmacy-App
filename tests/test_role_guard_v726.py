"""v7.26 — a cashier cannot create accounts or rotate the phone PIN.

Run: python3 -m unittest tests.test_role_guard_v726 -v
"""
import os
import tempfile
import unittest

from database import DB


class RoleGuard(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = os.path.join(self.tmp.name, "pharmacy.db")
        self.db = DB(self.path)
        self.db.set_setting("first_run_password_pending", "0")
        self.db.create_user("cashier1", "staff-password-1", "cashier", "موظف", None)

    def tearDown(self):
        self.db.close()
        self.tmp.cleanup()

    def test_a_cashier_cannot_create_another_admin(self):
        self.db.set_actor("cashier1", "desktop")
        with self.assertRaises(PermissionError):
            self.db.create_user("boss2", "staff-password-1", "admin", "x", None)
        self.db.set_actor("admin", "desktop")
        self.assertIsNone(self.db.user_role("boss2"))

    def test_an_admin_still_can_create_users(self):
        self.db.set_actor("admin", "desktop")
        self.db.create_user("cashier2", "staff-password-1", "cashier", "موظف ٢", None)
        self.assertEqual(self.db.user_role("cashier2"), "cashier")

    def test_internal_startup_calls_still_work(self):
        # seeding and maintenance scripts run with no known actor
        self.db.set_actor("", "")
        self.db.create_user("scripted", "staff-password-1", "cashier", "س", None)
        self.assertEqual(self.db.user_role("scripted"), "cashier")

    def test_a_cashier_cannot_rotate_the_phone_pin(self):
        before = self.db.ensure_mobile_pin()
        self.db.set_actor("cashier1", "mobile")
        with self.assertRaises(PermissionError):
            self.db.regenerate_mobile_pin()
        self.assertEqual(self.db.ensure_mobile_pin(), before)

    def test_an_admin_can_still_rotate_the_phone_pin(self):
        before = self.db.ensure_mobile_pin()
        self.db.set_actor("admin", "desktop")
        after = self.db.regenerate_mobile_pin()
        self.assertNotEqual(before, after)

    def test_a_cashier_can_still_sell(self):
        did = self.db.add_drug(dict(trade_en="SELL", trade_ar="", scientific="", company="",
                                    form="Tabs", strength="", category="", strips_per_box=1,
                                    tablets_per_strip=1, buy_price=1, sell_price=2,
                                    min_stock=0, barcode=""))
        self.db.conn.execute(
            "INSERT INTO batches (drug_id,batch_no,expiry,qty_units,buy_price_unit,created_at)"
            " VALUES (?,?,?,?,?,?)", (did, "t", "2030-01-01", 10, 1, "2026-12-02"))
        self.db.conn.commit()
        self.db.set_actor("cashier1", "desktop")
        sid = self.db.create_sale_from_items("cashier1", [{"drug_id": did, "unit": "box", "qty": 1}],
                                             payment_method="cash", source="pc")
        self.assertTrue(sid)


if __name__ == "__main__":
    unittest.main()

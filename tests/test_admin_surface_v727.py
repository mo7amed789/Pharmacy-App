"""v7.27 - the admin-only surface is closed at the database layer.

A cashier keeps the counter and the cash that passes over it. Anything that
changes access, the pharmacy's rules, the logs, the books from the supplier
side, or the master data is the manager's.

Run: python3 -m unittest tests.test_admin_surface_v727 -v
"""
import os
import tempfile
import unittest

from database import DB


class AdminSurface(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = os.path.join(self.tmp.name, "pharmacy.db")
        self.db = DB(self.path)
        self.db.set_setting("first_run_password_pending", "0")
        self.db.create_user("cashier1", "staff-password-1", "cashier", "موظف", None)

    def tearDown(self):
        self.db.close()
        self.tmp.cleanup()

    def _as_cashier(self):
        self.db.set_actor("cashier1", "desktop")

    def test_settings_are_admin_only(self):
        self._as_cashier()
        with self.assertRaises(PermissionError):
            self.db.set_setting("shared_pin_enabled", "1")
        self.db.set_actor("admin", "desktop")
        self.db.set_setting("shared_pin_enabled", "1")
        self.assertEqual(self.db.get_setting("shared_pin_enabled"), "1")

    def test_the_activity_log_is_admin_only(self):
        self._as_cashier()
        for call in (lambda: self.db.audit_list(10),
                     lambda: self.db.audit_query(text="x"),
                     lambda: self.db.audit_actions(),
                     lambda: self.db.audit_count(),
                     lambda: self.db.system_log_query()):
            with self.assertRaises(PermissionError):
                call()
        self.db.set_actor("admin", "desktop")
        self.assertIsInstance(self.db.audit_list(10), list)

    def test_backup_is_admin_only(self):
        self._as_cashier()
        with self.assertRaises(PermissionError):
            self.db.backup("t")
        self.db.set_actor("admin", "desktop")
        path = self.db.backup("t")
        self.assertTrue(os.path.exists(path))

    def test_reports_stay_open_for_the_counter_screens(self):
        # v7.27 keeps the reports open on purpose: the dashboard and the ops
        # screens call report_daily/report_inventory_value for every user, and
        # a permission error there would land on a cashier's screen.
        self._as_cashier()
        self.db.report_daily("2026-12-02")
        self.db.report_inventory_value()

    def test_supplier_money_is_admin_only(self):
        self._as_cashier()
        with self.assertRaises(PermissionError):
            self.db.record_purchase(1, "INV-1", [], paid=0.0, user="cashier1")

    def test_master_data_is_admin_only(self):
        self._as_cashier()
        with self.assertRaises(PermissionError):
            self.db.add_location("رف أ")
        with self.assertRaises(PermissionError):
            self.db.add_dosage("D1", "جرعة", "dose")
        self.db.set_actor("admin", "desktop")
        self.assertTrue(self.db.add_location("رف أ"))

    def test_a_cashier_keeps_the_counter(self):
        did = self.db.add_drug(dict(trade_en="CNT", trade_ar="", scientific="", company="",
                                    form="Tabs", strength="", category="", strips_per_box=1,
                                    tablets_per_strip=1, buy_price=1, sell_price=2,
                                    min_stock=0, barcode=""))
        self.db.conn.execute(
            "INSERT INTO batches (drug_id,batch_no,expiry,qty_units,buy_price_unit,created_at)"
            " VALUES (?,?,?,?,?,?)", (did, "t", "2030-01-01", 10, 1, "2026-12-02"))
        self.db.conn.commit()
        self._as_cashier()
        sid = self.db.create_sale_from_items("cashier1", [{"drug_id": did, "unit": "box", "qty": 1}],
                                             payment_method="cash", source="pc")
        self.assertTrue(sid)
        self.db.add_expense("نثري", 15.0, user="cashier1")

    def test_internal_calls_still_work(self):
        self.db.set_actor("", "")
        self.db.set_setting("any_key", "1")
        self.assertEqual(self.db.get_setting("any_key"), "1")


if __name__ == "__main__":
    unittest.main()

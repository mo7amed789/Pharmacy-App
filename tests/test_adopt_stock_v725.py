"""v7.25 — adopting unassigned stock is the admin's button, never automatic.

Run: python3 -m unittest tests.test_adopt_stock_v725 -v
"""
import os
import tempfile
import unittest

from database import DB


class AdoptStock(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = os.path.join(self.tmp.name, "pharmacy.db")
        db = DB(self.path)
        db.set_setting("first_run_password_pending", "0")
        self.b1 = db.add_branch("admin", "الفرع الرئيسي", "")
        self.b2 = db.add_branch("admin", "فرع تاني", "")
        db.create_user("منى", "staff-password-1", "cashier", "منى", self.b1)
        self.d_null = self._drug(db, "NO-BRANCH", None)
        self.d_one = self._drug(db, "IN-BRANCH-1", self.b1)
        self.d_two = self._drug(db, "IN-BRANCH-2", self.b2)
        db.close()

    def tearDown(self):
        self.tmp.cleanup()

    @staticmethod
    def _drug(db, name, branch_id):
        did = db.add_drug(dict(trade_en=name, trade_ar="", scientific="", company="", form="Tabs",
                               strength="", category="", strips_per_box=1, tablets_per_strip=1,
                               buy_price=1, sell_price=2, min_stock=0, barcode=""))
        db.conn.execute(
            "INSERT INTO batches (drug_id,batch_no,expiry,qty_units,buy_price_unit,created_at,branch_id)"
            " VALUES (?,?,?,?,?,?,?)", (did, "t", "2030-01-01", 10, 1, "2026-12-02", branch_id))
        db.conn.commit()
        return did

    def branch_of(self, drug_id):
        db = DB(self.path, init=False)
        try:
            return db.conn.execute("SELECT branch_id FROM batches WHERE drug_id=?",
                                   (drug_id,)).fetchone()["branch_id"]
        finally:
            db.close()

    def test_startup_never_touches_unassigned_rows(self):
        for _ in range(3):
            db = DB(self.path)
            db.close()
        self.assertIsNone(self.branch_of(self.d_null))
        self.assertEqual(self.branch_of(self.d_one), self.b1)

    def test_count_reports_only_unassigned_stock(self):
        db = DB(self.path, init=False)
        try:
            self.assertEqual(db.unassigned_stock_count(), 1)
        finally:
            db.close()

    def test_adopting_moves_exactly_the_unassigned_rows(self):
        db = DB(self.path)
        try:
            moved = db.adopt_unassigned_stock("admin", self.b2)
        finally:
            db.close()
        self.assertEqual(moved, 1)
        self.assertEqual(self.branch_of(self.d_null), self.b2)
        self.assertEqual(self.branch_of(self.d_one), self.b1)
        self.assertEqual(self.branch_of(self.d_two), self.b2)

    def test_a_second_press_does_nothing(self):
        db = DB(self.path)
        try:
            self.assertEqual(db.adopt_unassigned_stock("admin", self.b2), 1)
            self.assertEqual(db.adopt_unassigned_stock("admin", self.b2), 0)
        finally:
            db.close()

    def test_the_audit_row_carries_the_count_and_the_branch(self):
        db = DB(self.path)
        try:
            db.adopt_unassigned_stock("admin", self.b2)
            row = db.conn.execute(
                "SELECT action, details, after_json FROM audit_log WHERE action='adopt_unassigned_stock'"
                " ORDER BY id DESC LIMIT 1").fetchone()
        finally:
            db.close()
        self.assertIsNotNone(row)
        self.assertIn("drugs=1", row["details"])
        self.assertIn("فرع تاني", row["details"])
        self.assertIn('"drugs": 1', row["after_json"].replace("'", '"'))

    def test_a_cashier_cannot_adopt(self):
        db = DB(self.path)
        try:
            with self.assertRaises(PermissionError):
                db.adopt_unassigned_stock("منى", self.b1)
        finally:
            db.close()
        self.assertIsNone(self.branch_of(self.d_null))

    def test_after_adoption_the_cashier_sees_the_stock(self):
        db = DB(self.path)
        try:
            db.adopt_unassigned_stock("admin", self.b1)
            db.set_scope(self.b1, "منى")
            self.assertEqual(db.available_stock(self.d_null), 10)
        finally:
            db.close()

    def test_the_screen_shows_the_line_to_the_admin_only(self):
        import io
        here = os.path.dirname(os.path.abspath(__file__))
        with io.open(os.path.join(here, "..", "ui_tabs_system.py"), encoding="utf-8") as fh:
            src = fh.read()
        self.assertIn("unassigned_stock_count()", src)
        self.assertIn("if not self.is_admin:", src)
        self.assertIn("adopt_unassigned_stock", src)


if __name__ == "__main__":
    unittest.main()

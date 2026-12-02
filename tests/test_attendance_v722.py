"""v7.22 — who is on duty right now (open attendance records only).

Run: python3 -m unittest tests.test_attendance_v722 -v
"""
import os
import tempfile
import unittest

from database import DB


class OnDuty(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = os.path.join(self.tmp.name, "pharmacy.db")
        self.db = DB(self.path)
        self.db.set_setting("first_run_password_pending", "0")
        self.b1 = self.db.add_branch("admin", "فرع أول", "شارع 1")
        self.b2 = self.db.add_branch("admin", "فرع تاني", "شارع 2")
        for name, bid in (("منى", self.b1), ("سامي", self.b2), ("هدى", self.b1)):
            self.db.create_user(name, "staff-password-1", "cashier", name, bid)

    def tearDown(self):
        self.db.close()
        self.tmp.cleanup()

    def test_nobody_on_duty_at_first(self):
        self.assertEqual(self.db.on_duty(), [])

    def test_checked_in_people_are_listed_with_name_branch_and_minutes(self):
        self.db.check_in("منى")
        rows = self.db.on_duty()
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["username"], "منى")
        self.assertEqual(rows[0]["full_name"], "منى")
        self.assertEqual(rows[0]["branch_name"], "فرع أول")
        self.assertIsNotNone(rows[0]["minutes"])
        self.assertGreaterEqual(rows[0]["minutes"], 0)

    def test_branch_filter_shows_only_that_branch(self):
        self.db.check_in("منى")
        self.db.check_in("سامي")
        self.assertEqual([r["username"] for r in self.db.on_duty(self.b1)], ["منى"])
        self.assertEqual([r["username"] for r in self.db.on_duty(self.b2)], ["سامي"])
        self.assertEqual(sorted(r["username"] for r in self.db.on_duty()), ["سامي", "منى"])

    def test_checking_out_removes_the_person(self):
        self.db.check_in("منى")
        self.db.check_out("منى")
        self.assertEqual(self.db.on_duty(), [])

    def test_it_is_read_only(self):
        self.db.check_in("منى")
        before = self.db.conn.execute("SELECT COUNT(*) c FROM attendance").fetchone()["c"]
        self.db.on_duty()
        after = self.db.conn.execute("SELECT COUNT(*) c FROM attendance").fetchone()["c"]
        self.assertEqual(before, after)

    def test_the_attendance_screen_shows_the_on_duty_list(self):
        import io
        here = os.path.dirname(os.path.abspath(__file__))
        with io.open(os.path.join(here, "..", "ui_tabs_ops.py"), encoding="utf-8") as fh:
            src = fh.read()
        self.assertIn("on_duty(", src)
        self.assertIn("على رأس العمل دلوقتي", src)


if __name__ == "__main__":
    unittest.main()

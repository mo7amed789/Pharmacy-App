"""v7.28 - attendance period totals per employee (read only).

Run: python3 -m unittest tests.test_attendance_totals_v728 -v
"""
import os
import tempfile
import unittest

from database import DB


class Totals(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = os.path.join(self.tmp.name, "pharmacy.db")
        self.db = DB(self.path)
        self.db.set_setting("first_run_password_pending", "0")
        self.b1 = self.db.add_branch("admin", "فرع أول", "شارع 1")
        for name in ("منى", "سامي"):
            self.db.create_user(name, "staff-password-1", "cashier", name, self.b1)

    def tearDown(self):
        self.db.close()
        self.tmp.cleanup()

    def _add(self, user, cin, cout):
        self.db.attendance_add_manual("admin", user, cin, cout, "اختبار")

    def test_totals_add_up_per_employee(self):
        self._add("منى", "2026-12-01 09:00", "2026-12-01 17:00")   # 8h
        self._add("منى", "2026-12-02 09:00", "2026-12-02 13:30")   # 4.5h
        self._add("سامي", "2026-12-02 10:00", "2026-12-02 12:00")  # 2h
        t = self.db.attendance_totals("admin", "2026-12-01", "2026-12-02")
        self.assertEqual(t["people"], 2)
        self.assertEqual(t["total_hours"], 14.5)
        mona = [r for r in t["rows"] if r["username"] == "منى"][0]
        self.assertEqual(mona["hours"], 12.5)
        self.assertEqual(mona["days"], 2)
        self.assertEqual(mona["branches"], ["فرع أول"])

    def test_an_open_shift_is_counted_as_open_not_as_hours(self):
        self._add("منى", "2026-12-01 09:00", "2026-12-01 17:00")
        self.db.check_in("سامي")
        t = self.db.attendance_totals("admin", "2026-12-01", "2026-12-02")
        self.assertEqual(t["open"], 1)
        sami = [r for r in t["rows"] if r["username"] == "سامي"][0]
        self.assertEqual(sami["hours"], 0.0)
        self.assertEqual(sami["open"], 1)

    def test_an_empty_period_is_zero_not_an_error(self):
        t = self.db.attendance_totals("admin", "2026-01-01", "2026-01-02")
        self.assertEqual(t["rows"], [])
        self.assertEqual(t["total_hours"], 0.0)

    def test_a_cashier_only_gets_his_own_totals(self):
        self._add("منى", "2026-12-01 09:00", "2026-12-01 17:00")
        self._add("سامي", "2026-12-01 09:00", "2026-12-01 10:00")
        t = self.db.attendance_totals("سامي", "2026-12-01", "2026-12-01")
        self.assertEqual([r["username"] for r in t["rows"]], ["سامي"])
        self.assertEqual(t["total_hours"], 1.0)

    def test_the_totals_do_not_touch_the_records(self):
        self._add("منى", "2026-12-01 09:00", "2026-12-01 17:00")
        before = [dict(r) for r in self.db.conn.execute(
            "SELECT * FROM attendance ORDER BY id").fetchall()]
        self.db.attendance_totals("admin", "2026-12-01", "2026-12-01")
        after = [dict(r) for r in self.db.conn.execute(
            "SELECT * FROM attendance ORDER BY id").fetchall()]
        self.assertEqual(before, after)


if __name__ == "__main__":
    unittest.main()

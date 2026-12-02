"""v7.34: attendance is recorded against the shift it was worked in.

Run: python3 -m unittest tests.test_attendance_shift_v734 -v
"""
import os
import tempfile
import unittest
from datetime import datetime, timedelta

from database import DB


class AttendanceShiftLink(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = os.path.join(self.tmp.name, "pharmacy.db")
        self.db = DB(self.path)
        self.db.set_setting("first_run_password_pending", "0")
        self.b1 = self.db.add_branch("admin", "الفرع الرئيسي", "")
        for name in ("mona", "sami"):
            self.db.create_user(name, "staff-password-1", "cashier", name, self.b1)

    def tearDown(self):
        self.db.close()
        self.tmp.cleanup()

    def _att(self, user):
        return [dict(r) for r in self.db.conn.execute(
            "SELECT * FROM attendance WHERE username=? ORDER BY id", (user,)).fetchall()]

    def test_check_in_during_open_shift_is_linked(self):
        sid = self.db.open_shift("mona", 0.0)
        self.db.join_shift("sami")
        self.db.check_in("sami")
        self.assertEqual(self._att("sami")[0]["shift_id"], sid)

    def test_check_in_before_shift_is_linked_when_shift_opens_or_joined(self):
        self.db.check_in("mona")
        self.db.check_in("sami")
        sid = self.db.open_shift("mona", 0.0)
        self.assertEqual(self._att("mona")[0]["shift_id"], sid)
        self.assertIsNone(self._att("sami")[0]["shift_id"])
        self.db.join_shift("sami")
        self.assertEqual(self._att("sami")[0]["shift_id"], sid)

    def test_check_in_without_a_shift_stays_unlinked(self):
        self.db.check_in("mona")
        self.assertIsNone(self._att("mona")[0]["shift_id"])

    def test_old_unlinked_rows_still_count_by_overlap(self):
        now = datetime.now().replace(microsecond=0)
        sid = self.db.open_shift("mona", 0.0)
        self.db.conn.execute("UPDATE shifts SET opened_at=? WHERE id=?",
                             ((now - timedelta(hours=2)).isoformat(), sid))
        self.db.conn.execute(
            "INSERT INTO attendance (username, branch_id, check_in, check_out) VALUES (?,?,?,?)",
            ("mona", self.b1, (now - timedelta(hours=2)).isoformat(), now.isoformat()))
        self.db.conn.commit()
        r = self.db.shift_roster(sid)[0]
        self.assertAlmostEqual(r["hours"], 2.0, places=1)

    def test_row_linked_to_another_shift_is_not_counted_here(self):
        now = datetime.now().replace(microsecond=0)
        s1 = self.db.open_shift("mona", 0.0)
        self.db.close_shift(s1, counted_cash=0.0, actor="mona")
        s2 = self.db.open_shift("mona", 0.0)
        self.db.conn.execute("UPDATE shifts SET opened_at=? WHERE id=?",
                             ((now - timedelta(hours=3)).isoformat(), s2))
        # worked in shift s1, but the times overlap shift s2
        self.db.conn.execute(
            "INSERT INTO attendance (username, branch_id, check_in, check_out, shift_id) VALUES (?,?,?,?,?)",
            ("mona", self.b1, (now - timedelta(hours=2)).isoformat(), now.isoformat(), s1))
        self.db.conn.commit()
        self.assertIsNone(self.db.shift_roster(s2)[0]["hours"])

    def test_migration_is_idempotent_and_period_totals_unchanged(self):
        now = datetime.now().replace(microsecond=0)
        self.db.conn.execute(
            "INSERT INTO attendance (username, branch_id, check_in, check_out) VALUES (?,?,?,?)",
            ("mona", self.b1, (now - timedelta(hours=4)).isoformat(), (now - timedelta(hours=1)).isoformat()))
        self.db.conn.commit()
        day = now.strftime("%Y-%m-%d")
        before = self.db.attendance_totals("admin", day, day)
        self.db._migrate_roles_branches()
        self.db._migrate_roles_branches()
        cols = [r[1] for r in self.db.conn.execute("PRAGMA table_info(attendance)").fetchall()]
        self.assertEqual(cols.count("shift_id"), 1)
        self.assertEqual(self.db.attendance_totals("admin", day, day), before)
        self.assertIsNone(self._att("mona")[0]["shift_id"])


if __name__ == "__main__":
    unittest.main()

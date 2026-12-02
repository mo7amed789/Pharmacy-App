"""v7.24 — the shift roster: who is in the shift and how long each one was in it.

Run: python3 -m unittest tests.test_shift_roster_v724 -v
"""
import os
import tempfile
import unittest
from datetime import datetime, timedelta

from database import DB


class ShiftRoster(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = os.path.join(self.tmp.name, "pharmacy.db")
        self.db = DB(self.path)
        self.db.set_setting("first_run_password_pending", "0")
        self.b1 = self.db.add_branch("admin", "الفرع الرئيسي", "")
        for name in ("منى", "سامي"):
            self.db.create_user(name, "staff-password-1", "cashier", name, self.b1)

    def tearDown(self):
        self.db.close()
        self.tmp.cleanup()

    def test_roster_lists_members_with_hours_clipped_to_the_shift(self):
        now = datetime.now().replace(microsecond=0)
        sid = self.db.open_shift("منى", 100.0)
        self.db.join_shift("سامي")
        self.db.conn.execute("UPDATE shifts SET opened_at=? WHERE id=?",
                             ((now - timedelta(minutes=30)).isoformat(), sid))
        self.db.conn.execute(
            "INSERT INTO attendance (username, branch_id, check_in, check_out) VALUES (?,?,?,?)",
            ("منى", self.b1, (now - timedelta(hours=1)).isoformat(), ""))
        self.db.conn.commit()
        rows = {r["username"]: r for r in self.db.shift_roster(sid)}
        self.assertEqual(set(rows), {"منى", "سامي"})
        self.assertIsNotNone(rows["منى"]["hours"])
        self.assertGreater(rows["منى"]["hours"], 0)
        self.assertIsNone(rows["سامي"]["hours"])

    def test_hours_never_count_time_before_the_shift_opened(self):
        now = datetime.now().replace(microsecond=0)
        opened = now - timedelta(hours=2)
        sid = self.db.open_shift("منى", 0.0)
        self.db.conn.execute("UPDATE shifts SET opened_at=? WHERE id=?",
                             (opened.isoformat(), sid))
        self.db.conn.execute(
            "INSERT INTO attendance (username, branch_id, check_in, check_out) VALUES (?,?,?,?)",
            ("منى", self.b1, (opened - timedelta(hours=2)).isoformat(), now.isoformat()))
        self.db.conn.commit()
        rows = self.db.shift_roster(sid)
        self.assertEqual(rows[0]["check_in"], opened.isoformat())
        self.assertAlmostEqual(rows[0]["hours"], 2.0, places=1)

    def test_a_closed_shift_stops_counting_at_the_close_time(self):
        now = datetime.now().replace(microsecond=0)
        opened, closed = now - timedelta(hours=5), now - timedelta(hours=0.5)
        sid = self.db.open_shift("منى", 0.0)
        self.db.conn.execute("UPDATE shifts SET opened_at=?, closed_at=? WHERE id=?",
                             (opened.isoformat(), closed.isoformat(), sid))
        self.db.conn.execute(
            "INSERT INTO attendance (username, branch_id, check_in, check_out) VALUES (?,?,?,?)",
            ("منى", self.b1, (opened - timedelta(hours=1)).isoformat(), now.isoformat()))
        self.db.conn.commit()
        rows = self.db.shift_roster(sid)
        self.assertAlmostEqual(rows[0]["hours"], 4.5, places=1)

    def test_unknown_shift_returns_nothing_instead_of_failing(self):
        self.assertEqual(self.db.shift_roster(99999), [])
        self.assertEqual(self.db.shift_roster("x"), [])

    def test_roster_is_read_only(self):
        sid = self.db.open_shift("منى", 0.0)
        before = self.db.conn.execute("SELECT COUNT(*) c FROM shift_members").fetchone()["c"]
        self.db.shift_roster(sid)
        after = self.db.conn.execute("SELECT COUNT(*) c FROM shift_members").fetchone()["c"]
        self.assertEqual(before, after)


if __name__ == "__main__":
    unittest.main()

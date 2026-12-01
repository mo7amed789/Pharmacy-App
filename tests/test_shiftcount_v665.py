# -*- coding: utf-8 -*-
"""v6.65 — عدّ الدرج عند إغلاق الوردية: الفرق بيتسجل باسم اللي قفلها،
والسبب مطلوب لو الصيدلية فعّلت الشرط. مفيش أي شطب أو تعديل على أي مبلغ."""
import os
import shutil
import sys
import tempfile
import unittest
from datetime import date, timedelta

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
HERE = os.path.dirname(os.path.abspath(__file__))
APP = os.path.abspath(os.path.join(HERE, ".."))
sys.path.insert(0, APP)


class ShiftCountV665(unittest.TestCase):
    def setUp(self):
        from database import DB
        self.work = tempfile.mkdtemp(prefix="v665_")
        self.db = DB(path=os.path.join(self.work, "t.db"))

    def tearDown(self):
        try:
            self.db.close()
        finally:
            shutil.rmtree(self.work, ignore_errors=True)

    def _shift(self):
        self.db.open_shift("admin", 100.0)
        return self.db.open_shift_for("admin")["id"]

    def test_columns_exist_and_defaults_are_neutral(self):
        cols = [r[1] for r in self.db.conn.execute("PRAGMA table_info(shifts)").fetchall()]
        self.assertIn("closed_by", cols)
        self.assertIn("difference_note", cols)
        tol, required = self.db.shift_count_rules()
        self.assertEqual(tol, 0.0)
        self.assertFalse(required)

    def test_difference_is_recorded_with_the_closer(self):
        sid = self._shift()
        summ = self.db.close_shift(sid, 90.0, actor="admin")
        # المتوقع 100 (رصيد بداية الوردية) والمعدود 90 → عجز 10
        self.assertAlmostEqual(summ["expected_cash"], 100.0, places=2)
        self.assertAlmostEqual(summ["difference"], -10.0, places=2)
        row = self.db.conn.execute(
            "SELECT closed_by, difference, counted_cash FROM shifts WHERE id=?", (sid,)).fetchone()
        self.assertEqual(row["closed_by"], "admin")
        self.assertAlmostEqual(row["difference"], -10.0, places=2)
        self.assertAlmostEqual(row["counted_cash"], 90.0, places=2)

    def test_difference_never_changes_money(self):
        sid = self._shift()
        before = self.db.conn.execute("SELECT balance FROM customers").fetchall()
        self.db.close_shift(sid, 55.0, actor="admin")
        after = self.db.conn.execute("SELECT balance FROM customers").fetchall()
        self.assertEqual([r["balance"] for r in before], [r["balance"] for r in after])

    def test_reason_optional_by_default(self):
        sid = self._shift()
        summ = self.db.close_shift(sid, 50.0, actor="admin")
        self.assertEqual(summ["difference_note"], "")

    def test_reason_required_when_the_pharmacy_turns_it_on(self):
        self.db.set_setting("shift_diff_reason", "1")
        self.db.set_setting("shift_count_tolerance", "5.00")
        sid = self._shift()
        # الفرق 3 ج.م داخل المسموح → مفيش سبب مطلوب
        self.db.close_shift(sid, 97.0, actor="admin")
        self.db.open_shift("admin", 100.0)
        sid2 = self.db.open_shift_for("admin")["id"]
        with self.assertRaises(ValueError):
            self.db.close_shift(sid2, 80.0, actor="admin")      # 20 > 5
        # الوردية لسه مفتوحة بعد الرفض
        st = self.db.conn.execute("SELECT status FROM shifts WHERE id=?", (sid2,)).fetchone()["status"]
        self.assertEqual(st, "open")
        summ = self.db.close_shift(sid2, 80.0, actor="admin", reason="فكة ناقصة")
        self.assertEqual(summ["difference_note"], "فكة ناقصة")

    def test_differences_list_shows_who_closed(self):
        sid = self._shift()
        self.db.close_shift(sid, 100.0, actor="admin")
        rows = self.db.shift_differences()
        self.assertTrue(rows)
        self.assertEqual(rows[0]["closed_by"], "admin")
        self.assertIn("difference", rows[0])

    def test_close_is_audited_with_the_closer_and_reason(self):
        sid = self._shift()
        self.db.close_shift(sid, 70.0, actor="admin", reason="عجز فكة")
        row = self.db.conn.execute(
            "SELECT user, after_json FROM audit_log WHERE action='close_shift' ORDER BY id DESC LIMIT 1").fetchone()
        self.assertEqual(row["user"], "admin")
        self.assertIn("عجز فكة", row["after_json"] or "")

    def test_ui_has_the_difference_screen_and_the_settings(self):
        ops = open(os.path.join(APP, "ui_tabs_ops.py"), encoding="utf-8").read()
        sys_src = open(os.path.join(APP, "ui_tabs_system.py"), encoding="utf-8").read()
        self.assertIn("def shift_diff_dialog", ops)
        self.assertIn("فروق الورديات", ops)
        self.assertIn("self.db.shift_count_rules()", ops)
        self.assertIn('self.db.get_setting("shift_count_tolerance", "0")', sys_src)
        self.assertIn('self.db.get_setting("shift_diff_reason", "0")', sys_src)


if __name__ == "__main__":
    unittest.main()

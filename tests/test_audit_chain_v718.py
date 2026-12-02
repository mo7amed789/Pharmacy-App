# -*- coding: utf-8 -*-
"""v7.18 — سلسلة هاش لسجل النشاط + المستخدم المحصور كقيمة مش كنص (Finding 16).

اللي الاختبارات دي بتحرسه:

1. سجل النشاط بيتبني بسلسلة هاش: كل صف بيحمل بصمة الصف اللي قبله.
2. تعديل صف (حتى بعد إسقاط تريجر المنع) بيتكتشف، والفحص بيقول رقم الصف.
3. حذف صف في النص بيتكتشف.
4. الصفوف القديمة اللي قبل السلسلة (row_hash فاضي) مبتتكسرش السلسلة.
5. المستخدم المحصور بقى بيتقرأ من دالة SQLite كقيمة — اسم فيه علامة تنصيص
   بيشتغل عادي ومش بيقدر يغيّر شكل الاستعلام.

Run: python3 tests/test_audit_chain_v718.py
"""
import os
import re
import shutil
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from database import DB  # noqa: E402

APP = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


class _Base(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="chain718_")
        self.addCleanup(shutil.rmtree, self.dir, True)
        self.db = DB(path=os.path.join(self.dir, "pharmacy.db"))
        self.addCleanup(self.db.close)
        self.db.set_actor("admin")
        for i in range(4):
            self.db.add_drug({"trade_en": "D%d" % i, "trade_ar": "ص%d" % i,
                              "form": "tab", "buy_price": 10.0,
                              "sell_price": 20.0, "strips_per_box": 2,
                              "tablets_per_strip": 10})
        self.ids = [r[0] for r in self.db.conn.execute(
            "SELECT id FROM audit_log ORDER BY id").fetchall()]

    def _drop_guards(self):
        for name in ("trg_audit_log_no_update", "trg_audit_log_no_delete"):
            try:
                self.db.conn.execute("DROP TRIGGER %s" % name)
            except Exception:
                pass


class TestChain(_Base):
    def test_fresh_chain_ok(self):
        ok, detail = self.db.verify_audit_chain()
        self.assertTrue(ok, detail)
        self.assertIn("صف", detail)

    def test_edited_row_detected(self):
        mid = self.ids[len(self.ids) // 2]
        self._drop_guards()
        self.db.conn.execute(
            "UPDATE audit_log SET details=details||' x' WHERE id=?", (mid,))
        self.db.conn.commit()
        ok, detail = self.db.verify_audit_chain()
        self.assertFalse(ok)
        # الحذف بيتكتشف: إما سلسلة مكسورة عند الصف اللي بعده، أو صف متعدّل
        self.assertTrue(("مكسورة" in detail) or ("الصف" in detail), detail)

    def test_deleted_row_detected(self):
        mid = self.ids[len(self.ids) // 2]
        self._drop_guards()
        self.db.conn.execute("DELETE FROM audit_log WHERE id=?", (mid,))
        self.db.conn.commit()
        ok, detail = self.db.verify_audit_chain()
        self.assertFalse(ok)
        # الحذف بيتكتشف: إما سلسلة مكسورة عند الصف اللي بعده، أو صف متعدّل
        self.assertTrue(("مكسورة" in detail) or ("الصف" in detail), detail)

    def test_legacy_rows_do_not_break_chain(self):
        # صف قديم من قبل السلسلة: row_hash فاضي — بيتخطى
        self._drop_guards()
        self.db.conn.execute(
            "INSERT INTO audit_log (user, action, details, created_at, prev_hash, row_hash)"
            " VALUES ('admin','legacy','قديم','2026-01-01T00:00:00','','')")
        self.db.conn.commit()
        ok, detail = self.db.verify_audit_chain()
        self.assertTrue(ok, detail)

    def test_append_only_triggers_still_there(self):
        names = [r[0] for r in self.db.conn.execute(
            "SELECT name FROM sqlite_master WHERE type='trigger'").fetchall()]
        self.assertIn("trg_audit_log_no_update", names)
        self.assertIn("trg_audit_log_no_delete", names)

    def test_new_rows_are_hashed(self):
        rows = self.db.conn.execute(
            "SELECT row_hash, prev_hash FROM audit_log ORDER BY id").fetchall()
        self.assertTrue(rows)
        self.assertTrue(all(r["row_hash"] for r in rows))
        # كل صف مربوط باللي قبله
        for prev, cur in zip(rows, rows[1:]):
            self.assertEqual(cur["prev_hash"], prev["row_hash"])


class TestScopeUserParameter(_Base):
    def test_quote_in_username_is_a_value_not_sql(self):
        try:
            self.db.create_user("o'brien", "Passw0rd!234", role="cashier")
        except Exception:
            pass
        self.db.set_scope(None, "o'brien")
        sql = self.db._ssql("s.")
        self.assertIn("scope_user()", sql)
        self.assertNotIn("o'brien", sql)
        n = self.db.conn.execute(
            "SELECT count(*) FROM sales s WHERE 1=1" + sql).fetchone()[0]
        self.assertEqual(n, 0)

    def test_no_hand_quoted_helper_left(self):
        with open(os.path.join(APP, "database.py"), encoding="utf-8") as f:
            src = f.read()
        self.assertNotIn("def _q(v):", src)


class TestVersion(unittest.TestCase):
    def test_version_at_least_7_18(self):
        with open(os.path.join(APP, "main.py"), encoding="utf-8") as f:
            m = re.search(r"صيدلية المؤسسة v(\d+)\.(\d+)", f.read())
        self.assertIsNotNone(m)
        self.assertGreaterEqual((int(m.group(1)), int(m.group(2))), (7, 18))


if __name__ == "__main__":
    unittest.main(verbosity=2)

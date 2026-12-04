# -*- coding: utf-8 -*-
"""v7.41 — كلمات السر الأولى: مستحيل تضيع.

اللي بيتأكد هنا:
  * الكلمات بتفضل محفوظة في الإعدادات لحد ما الصيدلي يأكد إنه كتبها،
    وبتتمسح بعد التأكيد بس (قبل كده كانت بتتمسح بمجرد القراءة فضاعت)؛
  * الشاشة: modal، عالية التباين، فيها زرار نسخ، وزرار الإقفال مقفول
    لحد ما يعلّم على «كتبتها»، وEsc مش بيقفلها؛
  * reset_admin.py: بياخد نسخة احتياطية، بيعمل كلمات جديدة بتشتغل،
    بيمسح حساب الموظف، وبيطبع الكلمات؛ ولو ما اتأكدش مفيش حاجة بتتغير.

Run: python3 tests/test_first_run_v741.py
Exit 0 only if ALL tests pass.
"""
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

APP = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, APP)

import first_run  # noqa: E402
from database import DB  # noqa: E402


class StoreTest(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="fr741_")
        self.addCleanup(shutil.rmtree, self.dir, True)
        self.path = os.path.join(self.dir, "pharmacy.db")
        self.db = DB(path=self.path)
        self.addCleanup(self.db.close)

    def _set(self, data):
        self.db.set_setting("first_run_credentials", json.dumps(data))

    def test_pending_reads_only_known_accounts(self):
        self._set({"admin": "A1b2C3d4E5f6", "cashier": "Z9y8X7w6V5u4",
                   "someone": "nope"})
        got = first_run.pending_credentials(self.db)
        self.assertEqual(sorted(got), ["admin", "cashier"])
        self.assertEqual(got["admin"], "A1b2C3d4E5f6")

    def test_clear_removes_them(self):
        self._set({"admin": "A1b2C3d4E5f6"})
        first_run.clear_pending(self.db)
        self.assertEqual(first_run.pending_credentials(self.db), {})

    def test_fresh_database_has_pending_credentials(self):
        got = first_run.pending_credentials(self.db)
        self.assertEqual(sorted(got), ["admin", "cashier"])
        self.assertTrue(all(len(p) == 12 for p in got.values()))
        self.assertIsNone(self.db.authenticate("admin", "admin123"))


class ConfirmFlowTest(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="fr741b_")
        self.addCleanup(shutil.rmtree, self.dir, True)
        self.db = DB(path=os.path.join(self.dir, "pharmacy.db"))
        self.addCleanup(self.db.close)

    def test_not_confirmed_keeps_the_passwords(self):
        before = first_run.pending_credentials(self.db)
        self.assertTrue(before)
        ok = first_run.show_passwords(
            self.db, before, dialog_factory=lambda p, parent=None: False)
        self.assertFalse(ok)
        self.assertEqual(first_run.pending_credentials(self.db), before)

    def test_confirmed_clears_the_passwords(self):
        before = first_run.pending_credentials(self.db)
        ok = first_run.show_passwords(
            self.db, before, dialog_factory=lambda p, parent=None: True)
        self.assertTrue(ok)
        self.assertEqual(first_run.pending_credentials(self.db), {})

    def test_crashing_dialog_does_not_lose_them(self):
        before = first_run.pending_credentials(self.db)

        def boom(_p, parent=None):
            raise RuntimeError("no display")

        first_run.show_passwords(self.db, before, dialog_factory=boom)
        self.assertEqual(first_run.pending_credentials(self.db), before)


class DialogTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from PySide6.QtWidgets import QApplication
        cls.app = QApplication.instance() or QApplication([])

    def test_dialog_is_modal_and_needs_explicit_confirmation(self):
        from PySide6.QtCore import QEvent, Qt
        from PySide6.QtGui import QKeyEvent

        dlg = first_run.make_dialog({"admin": "A1b2C3d4E5f6",
                                     "cashier": "Z9y8X7w6V5u4"})
        self.addCleanup(dlg.deleteLater)
        self.assertTrue(dlg.isModal())
        self.assertFalse(dlg.done_button.isEnabled())     # مقفول في الأول
        texts = [w.text() for w in dlg.password_labels]
        self.assertIn("A1b2C3d4E5f6", texts)
        self.assertIn("Z9y8X7w6V5u4", texts)

        dlg.check_box.setChecked(True)
        self.assertTrue(dlg.done_button.isEnabled())

        # Esc ما بيقفلش الشاشة
        dlg.show()
        ev = QKeyEvent(QEvent.KeyPress, Qt.Key_Escape, Qt.NoModifier)
        self.app.sendEvent(dlg, ev)
        self.assertNotEqual(dlg.result(), 1)
        dlg.close()

    def test_copy_button_puts_both_passwords_on_the_clipboard(self):
        from PySide6.QtWidgets import QApplication
        dlg = first_run.make_dialog({"admin": "A1b2C3d4E5f6",
                                     "cashier": "Z9y8X7w6V5u4"})
        self.addCleanup(dlg.deleteLater)
        dlg.copy_button.click()
        got = QApplication.clipboard().text()
        self.assertIn("admin: A1b2C3d4E5f6", got)
        self.assertIn("cashier: Z9y8X7w6V5u4", got)
        self.assertEqual(dlg.copy_button.text(), first_run.COPIED_TEXT)

    def test_close_button_does_nothing_until_confirmed(self):
        from PySide6.QtGui import QCloseEvent
        dlg = first_run.make_dialog({"admin": "A1b2C3d4E5f6"})
        self.addCleanup(dlg.deleteLater)
        dlg.show()
        dlg.close()                      # محاولة قفل بالغلط
        self.assertTrue(dlg.isVisible())
        dlg.check_box.setChecked(True)
        dlg.close()
        self.assertFalse(dlg.isVisible())


class ResetScriptTest(unittest.TestCase):
    SCRIPT = os.path.join(APP, "reset_admin.py")

    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="fr741c_")
        self.addCleanup(shutil.rmtree, self.dir, True)
        self.path = os.path.join(self.dir, "pharmacy.db")
        db = DB(path=self.path)
        db.create_user("منى", "staff-password-1", "cashier", "منى", None)
        db.close()

    def _env(self):
        # v7.43: ويندوز بيفك ترميز المخرجات بـ cp1252، والرسائل عربية —
        # بنثبت UTF-8 للطفل والأب مع بعض بدل ما السكربت يقع أو النص يتلخبط.
        import os
        env = dict(os.environ)
        env["PYTHONIOENCODING"] = "utf-8"
        return env

    def _run(self, *args, stdin_text=None):
        return subprocess.run(
            [sys.executable, self.SCRIPT, "--db", self.path] + list(args),
            cwd=APP, capture_output=True, text=True,
            encoding="utf-8", errors="replace", env=self._env(),
            input=stdin_text if stdin_text is not None else "",
            timeout=180)

    def test_yes_reseeds_admin_and_prints_working_passwords(self):
        res = self._run("--yes")
        self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
        pw = dict(re.findall(r"^\s+(admin|cashier):\s+(\S+)$", res.stdout,
                             re.MULTILINE))
        self.assertEqual(sorted(pw), ["admin", "cashier"], res.stdout)
        db = DB(path=self.path, init=False)
        try:
            self.assertIsNotNone(db.authenticate("admin", pw["admin"]))
            self.assertIsNotNone(db.authenticate("cashier", pw["cashier"]))
            # حساب الموظف اتشال
            self.assertIsNone(db.authenticate("منى", "staff-password-1"))
            users = [r[0] for r in db.conn.execute("SELECT username FROM users")]
            self.assertEqual(sorted(users), ["admin", "cashier"])
            # البرنامج هيعرضهم تاني في الشاشة الكبيرة
            self.assertEqual(db.get_setting("first_run_password_pending"), "1")
            self.assertTrue(first_run.pending_credentials(db))
        finally:
            db.close()
        backups = [f for f in os.listdir(self.dir) if ".before-reset-" in f]
        self.assertEqual(len(backups), 1, os.listdir(self.dir))

    def test_cancel_changes_nothing(self):
        res = self._run(stdin_text="لأ\n")
        self.assertEqual(res.returncode, 1, res.stdout + res.stderr)
        self.assertIn("اتلغى", res.stdout)
        db = DB(path=self.path, init=False)
        try:
            self.assertIsNotNone(db.authenticate("منى", "staff-password-1"))
        finally:
            db.close()
        self.assertEqual([f for f in os.listdir(self.dir) if ".before-reset-" in f], [])

    def test_missing_database_says_where_it_looked(self):
        res = subprocess.run(
            [sys.executable, self.SCRIPT, "--db",
             os.path.join(self.dir, "nope.db"), "--yes"],
            cwd=APP, capture_output=True, text=True,
            encoding="utf-8", errors="replace", env=self._env(), timeout=120)
        self.assertEqual(res.returncode, 2)
        self.assertIn("مش لاقي", res.stdout)
        self.assertIn("nope.db", res.stdout)


if __name__ == "__main__":
    unittest.main(verbosity=2)

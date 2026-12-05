# -*- coding: utf-8 -*-
"""v7.43 — «المتابعة عن بُعد» مش رسالة خطأ جافة.

قبل كده، لو مفيش ملف remote_monitor.json، زرار «تفعيل» كان بيطلع
«ملف remote_monitor.json غير موجود أو ناقص.» من غير أي شرح. دلوقتي:
  * الزرار نفسه بيقول «إزاي تفعّل؟» لما مفيش إعداد؛
  * الضغط عليه بيشرح إيه هي المتابعة، وإنها مش مفعّلة ومفيش حاجة بتتبعت،
    وإزاي تتفعّل، ومعاه زرار بينشئ ملف الإعداد من المثال؛
  * ملف الإعداد بيتعمل صح وبنفس محتوى المثال.

Run: python3 tests/test_remote_help_v743.py
Exit 0 only if ALL tests pass.
"""
import io
import json
import os
import shutil
import sys
import tempfile
import unittest
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

APP = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, APP)


def read(name):
    with io.open(os.path.join(APP, name), encoding="utf-8") as f:
        return f.read()


class TestSource(unittest.TestCase):
    def setUp(self):
        self.src = read("ui_tabs_system.py")

    def test_dead_end_message_is_gone(self):
        self.assertNotIn("غير موجود أو ناقص", self.src)

    def test_enable_explains_instead_of_erroring(self):
        body = self.src.split("def remote_enable(self):", 1)[1].split("def remote_set_email_key", 1)[0]
        self.assertIn("self.remote_setup_help()", body)
        self.assertIn("if not self._remote_configured():", body)
        self.assertNotIn("showerror", body)

    def test_help_text_says_it_is_off_and_how(self):
        body = self.src.split("def remote_setup_help(self):", 1)[1].split("def _remote_create_config", 1)[0]
        self.assertIn("مش مفعّلة", body)
        self.assertIn("مفيش أي حاجة بتتبعت", body)
        self.assertIn("docs/supabase_owner_monitor.sql", body)
        self.assertIn("أنشئ ملف الإعداد", body)

    def test_button_label_follows_state(self):
        self.assertIn('btn.setText("✅ تفعيل" if self._remote_configured() else "❔ إزاي تفعّل؟")',
                      self.src)


class TestBehaviour(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from PySide6.QtWidgets import QApplication
        cls.app = QApplication.instance() or QApplication(sys.argv[:1])
        import ui_tabs_system as U
        cls.U = U

    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="rmhelp743_")
        self.cfg = os.path.join(self.dir, "remote_monitor.json")
        shutil.copyfile(os.path.join(APP, "remote_monitor.example.json"),
                        os.path.join(self.dir, "remote_monitor.example.json"))
        import remote_monitor
        self.rm = remote_monitor
        self.patch = mock.patch.object(remote_monitor, "config_path", lambda: self.cfg)
        self.patch.start()

    def tearDown(self):
        self.patch.stop()
        shutil.rmtree(self.dir, ignore_errors=True)

    def _stub(self):
        stub = type("Stub", (), {})()
        stub.remote_refresh = lambda: None
        stub._remote_open_config = lambda: None
        return stub

    def test_configured_is_false_without_file(self):
        self.assertFalse(self.U.SystemTabsMixin._remote_configured(self._stub()))

    def test_configured_is_true_with_valid_file(self):
        with io.open(self.cfg, "w", encoding="utf-8") as f:
            json.dump({"url": "https://abc.supabase.co", "anon_key": "k",
                       "email": "d@e.com", "password": "p"}, f)
        self.assertTrue(self.U.SystemTabsMixin._remote_configured(self._stub()))

    def test_create_config_copies_the_example(self):
        with mock.patch.object(self.U.messagebox, "showinfo", lambda *a, **k: None):
            self.U.SystemTabsMixin._remote_create_config(self._stub())
        self.assertTrue(os.path.exists(self.cfg))
        with io.open(self.cfg, encoding="utf-8") as f:
            got = json.load(f)
        self.assertIn("url", got)
        self.assertIn("anon_key", got)

    def test_create_config_never_overwrites(self):
        with io.open(self.cfg, "w", encoding="utf-8") as f:
            f.write('{"url": "https://mine.supabase.co", "anon_key": "k", '
                    '"email": "d@e.com", "password": "p"}')
        with mock.patch.object(self.U.messagebox, "showinfo", lambda *a, **k: None):
            self.U.SystemTabsMixin._remote_create_config(self._stub())
        with io.open(self.cfg, encoding="utf-8") as f:
            self.assertIn("mine.supabase.co", f.read())


if __name__ == "__main__":
    unittest.main(verbosity=2)

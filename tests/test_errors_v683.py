# -*- coding: utf-8 -*-
"""v6.83 — رسائل الخطأ للناس: جملة عربية واحدة + كود، والتفاصيل في اللوج."""
import os
import re
import socket
import sqlite3
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import errors

FORBIDDEN = ("Error", "Exception", "Traceback", "sqlite3", "ValueError",
             "KeyError", "RuntimeError", "MemoryError", "PySide6", ".py",
             "C:\\", "/tmp", "NoneType", "object at 0x")

SAMPLES = [
    (sqlite3.OperationalError("database is locked"), "save"),
    (sqlite3.IntegrityError("UNIQUE constraint failed: drugs.id"), "save"),
    (sqlite3.DatabaseError("file is not a database"), "open"),
    (ConnectionError("connection refused"), "sync"),
    (socket.timeout("timed out"), "sync"),
    (PermissionError(13, "Permission denied"), "write"),
    (FileNotFoundError(2, "No such file or directory"), "open"),
    (ValueError("invalid literal for int() with base 10: 'abc'"), "save"),
    (KeyError("trade_ar"), "save"),
    (RuntimeError("boom"), "save"),
    (MemoryError(), "save"),
]


class FriendlyTests(unittest.TestCase):
    def test_no_technical_words_reach_the_dialog(self):
        for exc, ctx in SAMPLES:
            code, sentence = errors.friendly(exc, ctx, action="حفظ الطلبية")
            for bad in FORBIDDEN:
                self.assertNotIn(bad, sentence,
                                 "%s ظهر في رسالة %s" % (bad, type(exc).__name__))
            self.assertRegex(code, r"^[0-9A-F]{4}$")

    def test_every_message_is_arabic(self):
        for exc, ctx in SAMPLES:
            _code, sentence = errors.friendly(exc, ctx, action="حفظ الطلبية")
            self.assertTrue(re.search(r"[\u0600-\u06FF]", sentence),
                            "رسالة من غير عربي: %r" % sentence)

    def test_known_causes_get_their_own_sentence(self):
        cases = {
            (sqlite3.OperationalError("database is locked"), "save"): "مشغول",
            (ConnectionError("x"), "sync"): "الإنترنت",
            (PermissionError(13, "denied"), "write"): "مقفول",
            (ValueError("x"), "driver_code"): "الكود",
            (ValueError("x"), "stock"): "المخزن",
            (ValueError("x"), "printer"): "الطابعة",
            (ValueError("x"), "backup_password"): "كلمة سر",
        }
        for (exc, ctx), word in cases.items():
            _code, sentence = errors.friendly(exc, ctx)
            self.assertIn(word, sentence, "سبب %s مش مفهوم من الرسالة" % ctx)

    def test_unknown_error_names_the_action_and_gives_a_code(self):
        code, sentence = errors.friendly(RuntimeError("boom"), "save",
                                         action="حفظ الطلبية")
        self.assertIn("حفظ الطلبية", sentence)
        self.assertIn("جرّب تاني", sentence)
        self.assertTrue(code)

    def test_dialog_text_carries_the_code(self):
        text = errors.dialog_text("4F2A", "جملة")
        self.assertIn("كود: 4F2A", text)


class LoggingTests(unittest.TestCase):
    def setUp(self):
        self.old = errors.LOG_PATH
        errors.LOG_PATH = os.path.join(tempfile.mkdtemp(prefix="err683_"),
                                       "error.log")
        self.addCleanup(setattr, errors, "LOG_PATH", self.old)

    def test_the_traceback_and_the_code_land_in_the_log_only(self):
        try:
            raise RuntimeError("internal detail 42")
        except RuntimeError as e:
            code = errors.report(e, "save", action="حفظ", show=lambda *a: None)
        with open(errors.LOG_PATH, encoding="utf-8") as f:
            log = f.read()
        self.assertIn(code, log)
        self.assertIn("RuntimeError", log)
        self.assertIn("internal detail 42", log)
        self.assertIn("Traceback", log)

    def test_report_shows_one_sentence_with_the_code(self):
        seen = {}
        try:
            raise ValueError("internal detail")
        except ValueError as e:
            errors.report(e, "save", action="حفظ الطلبية",
                          show=lambda text, title, parent: seen.update(text=text))
        self.assertIn("كود:", seen["text"])
        self.assertNotIn("internal detail", seen["text"])
        self.assertNotIn("ValueError", seen["text"])


class WiringTests(unittest.TestCase):
    def setUp(self):
        self.src = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

    def _read(self, name):
        with open(os.path.join(self.src, name), encoding="utf-8") as f:
            return f.read()

    def test_the_drivers_screen_never_calls_a_missing_qt_method(self):
        src = self._read("ui_delivery.py")
        self.assertNotIn("QMessageBox.showerror", src)
        self.assertNotIn("QMessageBox.showinfo", src)
        self.assertIn("def _dlv_err", src)
        self.assertIn("ui_dialogs.showerror", src)

    def test_the_global_handler_shows_a_sentence_not_an_exception(self):
        src = self._read("main.py")
        self.assertNotIn('"الخطأ: %s', src)
        self.assertIn("import errors as _errors", src)
        self.assertIn("كود: %s", src)


class DialogChokepointTests(unittest.TestCase):
    """كل شاشات البرنامج بتعدي من ui_dialogs.showerror — فلازم ينضّف."""

    def setUp(self):
        self.old = errors.LOG_PATH
        errors.LOG_PATH = os.path.join(tempfile.mkdtemp(prefix="err683b_"),
                                       "error.log")
        self.addCleanup(setattr, errors, "LOG_PATH", self.old)

    def test_a_technical_message_becomes_one_sentence_and_a_code(self):
        seen = {}
        try:
            import ui_dialogs
        except Exception:
            self.skipTest("ui_dialogs مش متاح في البيئة دي")
        orig = ui_dialogs._run_fluent_message
        ui_dialogs._run_fluent_message = lambda title, msg, kind, **kw: seen.update(
            text=msg, title=title, kind=kind)
        try:
            ui_dialogs.showerror(
                "خطأ",
                "تعذر حفظ الطلبية: sqlite3.OperationalError: database is locked")
        finally:
            ui_dialogs._run_fluent_message = orig
        text = seen["text"]
        for bad in ("sqlite3", "OperationalError", "database is locked"):
            self.assertNotIn(bad, text)
        self.assertIn("كود:", text)
        self.assertIn("حفظ الطلبية", text)

    def test_a_plain_arabic_message_is_left_alone(self):
        seen = {}
        try:
            import ui_dialogs
        except Exception:
            self.skipTest("ui_dialogs مش متاح في البيئة دي")
        orig = ui_dialogs._run_fluent_message
        ui_dialogs._run_fluent_message = lambda title, msg, kind, **kw: seen.update(text=msg)
        try:
            ui_dialogs.showerror("تنبيه", "الكود مش صح — جرّب تاني")
        finally:
            ui_dialogs._run_fluent_message = orig
        self.assertEqual(seen["text"], "الكود مش صح — جرّب تاني")

    def test_technical_detection(self):
        self.assertTrue(errors.looks_technical("Traceback (most recent call last):"))
        self.assertTrue(errors.looks_technical("AttributeError: x"))
        self.assertTrue(errors.looks_technical("فتح C:\\pharmacy\\x.db"))
        self.assertFalse(errors.looks_technical("الكمية أكبر من المتاح"))
        self.assertFalse(errors.looks_technical(""))


if __name__ == "__main__":
    unittest.main(verbosity=2)

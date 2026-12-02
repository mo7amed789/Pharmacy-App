# -*- coding: utf-8 -*-
"""v7.14 — رسالة التلف.

قبل كده لو الملف اتلف في النص أثناء الشغل، الكاشير كان بيشوف «جرّب تاني»
وبكود، يعني يعيد البيع على ملف تالف ويخسر الفاتورة كل مرة من غير ما يعرف
إن المشكلة في الملف نفسه.

Run: python3 tests/test_corrupt_v714.py
"""
import io
import os
import re
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import errors  # noqa: E402

APP = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


class TestCorruptSentence(unittest.TestCase):
    def test_malformed_names_the_file(self):
        code, sentence = errors.from_dialog_text(
            "خطأ في قاعدة البيانات",
            "sqlite3.DatabaseError: database disk image is malformed")
        self.assertTrue(code)
        self.assertIn("تلف", sentence)
        self.assertIn("نسخة احتياطية", sentence)
        self.assertNotIn("ابعت الكود", sentence)

    def test_not_a_database_names_the_file(self):
        code, sentence = errors.from_dialog_text(
            "خطأ", "DatabaseError: file is not a database")
        self.assertTrue(code)
        self.assertIn("تلف", sentence)

    def test_locked_still_says_busy(self):
        code, sentence = errors.from_dialog_text(
            "خطأ", "OperationalError: database is locked")
        self.assertIn("مشغول", sentence)
        self.assertNotIn("تلف", sentence)

    def test_version_at_least_7_14(self):
        with io.open(os.path.join(APP, "main.py"), encoding="utf-8") as f:
            src = f.read()
        m = re.search(r"صيدلية المؤسسة v(\d+)\.(\d+)", src)
        self.assertIsNotNone(m)
        self.assertGreaterEqual((int(m.group(1)), int(m.group(2))), (7, 14))


if __name__ == "__main__":
    unittest.main(verbosity=2)

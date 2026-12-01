# -*- coding: utf-8 -*-
"""v6.84 — الويب: رفض الشبكة بكلام مفهوم، وأخطاء السيرفر بجملة + كود."""
import os
import re
import sqlite3
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import errors
import mobile_server

SRC = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


class NetRefusalTests(unittest.TestCase):
    def test_the_sentence_names_the_allowed_networks(self):
        text = mobile_server.net_blocked_sentence()
        self.assertIn("مش مسموحة", text)
        self.assertIn("الشبكات المسموحة", text)
        self.assertIn("192.168.137.0/24", text)
        self.assertIn("اتصل بالصيدلي", text)

    def test_the_page_is_arabic_html_not_a_bare_error(self):
        html = mobile_server.net_blocked_html()
        self.assertTrue(html.startswith("<!doctype html>"))
        self.assertIn('dir="rtl"', html)
        self.assertIn("مش مسموحة", html)
        self.assertIn("الشبكات المسموحة", html)
        self.assertNotIn("network not allowed", html)

    def test_the_driver_route_serves_the_page_and_the_api_the_sentence(self):
        src = open(os.path.join(SRC, "mobile_server.py"), encoding="utf-8").read()
        self.assertNotIn('send_error(403, "network not allowed")', src)
        self.assertIn("net_blocked_html()", src)
        self.assertIn('{"error": net_blocked_sentence()}', src)


class ServerErrorTests(unittest.TestCase):
    def setUp(self):
        self.old = errors.LOG_PATH
        errors.LOG_PATH = os.path.join(tempfile.mkdtemp(prefix="web684_"),
                                       "error.log")
        self.addCleanup(setattr, errors, "LOG_PATH", self.old)

    def test_a_server_error_is_one_sentence_plus_a_code(self):
        try:
            raise RuntimeError("internal detail 42")
        except RuntimeError as e:
            payload = mobile_server.internal_error_payload(e, "GET")
        self.assertIn("code", payload)
        self.assertRegex(payload["code"], r"^[0-9A-F]{4}$")
        for bad in ("Error", "Exception", "Traceback", "internal detail"):
            self.assertNotIn(bad, payload["error"])

    def test_the_technical_detail_goes_to_the_log_only(self):
        try:
            raise sqlite3.OperationalError("database is locked")
        except sqlite3.OperationalError as e:
            payload = mobile_server.internal_error_payload(e, "POST")
        self.assertIn("مشغول", payload["error"])
        with open(errors.LOG_PATH, encoding="utf-8") as f:
            log = f.read()
        self.assertIn("database is locked", log)
        self.assertIn(payload["code"], log)

    def test_the_server_never_sends_the_old_bare_message(self):
        src = open(os.path.join(SRC, "mobile_server.py"), encoding="utf-8").read()
        self.assertNotIn('{"error": "خطأ داخلي في السيرفر"}', src)
        self.assertEqual(src.count("internal_error_payload(e,"), 2)


class PharmacistPageTests(unittest.TestCase):
    def setUp(self):
        self.html = open(os.path.join(SRC, "mobile.html"), encoding="utf-8").read()

    def test_the_page_shows_the_code_when_the_server_sends_one(self):
        self.assertIn("function errText", self.html)
        self.assertIn("(كود: '", self.html)

    def test_both_error_paths_use_the_helper(self):
        self.assertNotIn("showMsg(d.error||", self.html)
        self.assertEqual(self.html.count("showMsg(errText(d,"), 2)


if __name__ == "__main__":
    unittest.main(verbosity=2)

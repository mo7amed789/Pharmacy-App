# -*- coding: utf-8 -*-
"""v6.87 — إغلاق ثغرات من مراجعة الأمان (بدون أي تغيير في سلوك البيع).

1) طلب POST من صفحة تانية على الشبكة يترفض: نوع البيانات لازم JSON،
   والأصل (Origin) لازم يطابق الـHost. و do_OPTIONS مبقاش يعلن X-Mobile-PIN.
2) عدّادات الذاكرة (_RATE و _PIN_FAILS) بتتنضّف كل شدة، فمبتكبرش للأبد.
3) التحديث مبقاش ينزّل مجلد tests على جهاز الصيدلية.
4) نسخ سيرفر الموبايل القديمة اتشالت من الريبو.

Run: python3 tests/test_security_v687.py
"""
import collections
import os
import sys
import time
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import mobile_server
import updater

SRC = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
H = mobile_server._make_handler(":memory:")


class _Fake(object):
    _post_guard = H._post_guard

    def __init__(self, headers):
        self.headers = headers


def _guard(headers):
    return _Fake(headers)._post_guard()


class PostGuardTests(unittest.TestCase):
    def test_a_normal_json_post_from_the_same_origin_passes(self):
        ok, why = _guard({"Content-Type": "application/json; charset=utf-8",
                          "Content-Length": "42",
                          "Host": "192.168.137.1:8080",
                          "Origin": "http://192.168.137.1:8080"})
        self.assertTrue(ok, why)

    def test_a_post_without_origin_still_passes(self):
        # the driver page and the phone page are same-origin; some clients
        # send no Origin at all and must keep working.
        ok, why = _guard({"Content-Type": "application/json",
                          "Content-Length": "10", "Host": "10.0.0.5:8443"})
        self.assertTrue(ok, why)

    def test_a_form_post_is_refused(self):
        ok, why = _guard({"Content-Type": "application/x-www-form-urlencoded",
                          "Content-Length": "10", "Host": "10.0.0.5:8080"})
        self.assertFalse(ok)
        self.assertIn("JSON", why)

    def test_a_text_plain_post_is_refused(self):
        ok, _ = _guard({"Content-Type": "text/plain", "Content-Length": "10",
                        "Host": "10.0.0.5:8080"})
        self.assertFalse(ok)

    def test_a_post_from_another_page_is_refused(self):
        ok, why = _guard({"Content-Type": "application/json", "Content-Length": "10",
                          "Host": "10.0.0.5:8080",
                          "Origin": "https://evil.example"})
        self.assertFalse(ok)
        self.assertIn("صفحة تانية", why)

    def test_an_empty_body_post_is_allowed(self):
        # /api/logout posts no body and no content-type.
        ok, why = _guard({"Content-Length": "0", "Host": "10.0.0.5:8080",
                          "Origin": "http://10.0.0.5:8080"})
        self.assertTrue(ok, why)

    def test_the_guard_runs_before_any_handler(self):
        src = open(os.path.join(SRC, "mobile_server.py"), encoding="utf-8").read()
        post = src.split("def do_POST(self):", 1)[1]
        self.assertLess(post.index("_post_guard()"), post.index('path == "/api/login"'))

    def test_options_no_longer_advertises_the_pin_header(self):
        src = open(os.path.join(SRC, "mobile_server.py"), encoding="utf-8").read()
        opts = src.split("def do_OPTIONS(self):", 1)[1].split("def ", 1)[0]
        self.assertNotIn('"Content-Type, X-Mobile-PIN"', src)
        self.assertIn('"Content-Type, Authorization"', opts)


class CounterPurgeTests(unittest.TestCase):
    def setUp(self):
        H._RATE.clear()
        H._PIN_FAILS.clear()
        H._LAST_PURGE[0] = 0.0
        self.addCleanup(H._RATE.clear)
        self.addCleanup(H._PIN_FAILS.clear)

    def test_stale_entries_are_dropped_and_live_ones_kept(self):
        now = time.time()
        H._RATE["9.9.9.9"] = collections.deque([now - 999])
        H._RATE["8.8.8.8"] = collections.deque([now])
        H._PIN_FAILS["9.9.9.9"] = {"count": 0, "locked_until": 0}
        H._PIN_FAILS["7.7.7.7"] = {"count": 2, "locked_until": now + 30}
        H._purge_counters(_Fake({}))
        self.assertNotIn("9.9.9.9", H._RATE)
        self.assertIn("8.8.8.8", H._RATE)
        self.assertNotIn("9.9.9.9", H._PIN_FAILS)
        self.assertIn("7.7.7.7", H._PIN_FAILS)

    def test_a_locked_ip_is_never_purged_early(self):
        now = time.time()
        H._PIN_FAILS["6.6.6.6"] = {"count": 0, "locked_until": now + 600}
        H._purge_counters(_Fake({}))
        self.assertIn("6.6.6.6", H._PIN_FAILS)

    def test_the_purge_is_rate_limited_itself(self):
        H._LAST_PURGE[0] = time.time()
        H._RATE["5.5.5.5"] = collections.deque([time.time() - 999])
        H._purge_counters(_Fake({}))
        self.assertIn("5.5.5.5", H._RATE)


class UpdaterSkipsTestsTests(unittest.TestCase):
    def test_tests_are_never_shipped(self):
        self.assertIn("tests", updater.UPDATE_SKIP_DIRS)

    def test_the_walk_uses_the_skip_list(self):
        src = open(os.path.join(SRC, "updater.py"), encoding="utf-8").read()
        self.assertIn("d not in UPDATE_SKIP_DIRS", src)


class OldServerCopiesGoneTests(unittest.TestCase):
    def test_the_artifacts_are_gitignored(self):
        gi = open(os.path.join(SRC, ".gitignore"), encoding="utf-8").read()
        for rel in ("tests/srv623/", "tests/srv68/", "tests/cloud626/"):
            self.assertIn(rel, gi)


class WiringTests(unittest.TestCase):
    def test_run_all_registers_the_new_tests(self):
        src = open(os.path.join(SRC, "tests", "run_all.py"), encoding="utf-8").read()
        self.assertIn('"test_suggest_v686.py"', src)
        self.assertIn('"test_security_v687.py"', src)

    def test_the_version_string_is_bumped(self):
        import re
        src = open(os.path.join(SRC, "main.py"), encoding="utf-8").read()
        # v7.01: الإصدار بقى 7.x — المقارنة على (major, minor) بدل ما
        # الاختبار يتعلّق بالرقم 6 ويفشل أول ما نطلع لـ7.
        m = re.search(r"صيدلية المؤسسة v(\d+)\.(\d+)", src)
        self.assertIsNotNone(m)
        self.assertGreaterEqual((int(m.group(1)), int(m.group(2))), (6, 87))


if __name__ == "__main__":
    unittest.main(verbosity=2)

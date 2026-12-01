# -*- coding: utf-8 -*-
"""v6.46 — المحدّث لا يعلّق: مهلة، تقدّم، إلغاء، ومقارنة نسخة صحيحة.

يعمل بدون إنترنت: كل الاختبارات على خادم HTTP محلي.

    python3 -m unittest discover -s tests -p "test_updater_v646.py" -v
"""
import http.server
import io
import os
import shutil
import socket
import sys
import tempfile
import threading
import time
import unittest
import zipfile

HERE = os.path.dirname(os.path.abspath(__file__))
APP = os.path.abspath(os.path.join(HERE, ".."))
sys.path.insert(0, APP)

import updater  # noqa: E402
from database import DB  # noqa: E402


def free_port():
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    return port


class _Server:
    """خادم HTTP محلي بمعالج مخصّص، يعمل في خيط ويُغلق مع الاختبار."""

    def __init__(self, handler_cls):
        self.httpd = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler_cls)
        self.port = self.httpd.server_address[1]
        self.thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)
        self.thread.start()

    def close(self):
        self.httpd.shutdown()
        self.httpd.server_close()


def make_zip(files, repo="Pharmacy-App", sha="abc123"):
    buf = io.BytesIO()
    root = "%s-%s/" % (repo, sha)
    with zipfile.ZipFile(buf, "w") as zf:
        for rel, content in files.items():
            zf.writestr(root + rel, content)
    return buf.getvalue()


class StallHandler(http.server.BaseHTTPRequestHandler):
    """يقبل الاتصال ولا يرسل شيئاً: يحاكي اتصالاً معلّقاً."""

    def do_GET(self):
        time.sleep(6)

    def log_message(self, *a):
        pass


class TrickleHandler(http.server.BaseHTTPRequestHandler):
    """يرسل رؤوساً ثم بيانات ببطء: يحاكي تنزيلاً لا ينتهي."""

    def do_GET(self):
        self.send_response(200)
        self.send_header("Content-Type", "application/zip")
        self.send_header("Content-Length", str(10 * 1024 * 1024))
        self.end_headers()
        try:
            for _ in range(60):
                self.wfile.write(b"x" * 1024)
                self.wfile.flush()
                time.sleep(0.2)
        except (BrokenPipeError, ConnectionResetError):
            pass

    def log_message(self, *a):
        pass


class ZipHandler(http.server.BaseHTTPRequestHandler):
    """يخدم أرشيف تحديث حقيقياً من الذاكرة."""

    payload = b""

    def do_GET(self):
        self.send_response(200)
        self.send_header("Content-Type", "application/zip")
        self.send_header("Content-Length", str(len(self.payload)))
        self.end_headers()
        self.wfile.write(self.payload)

    def log_message(self, *a):
        pass


def fresh_db():
    d = tempfile.mkdtemp(prefix="upd646_")
    return DB(path=os.path.join(d, "pharmacy.db")), d


class TimeoutTest(unittest.TestCase):
    def test_a_stalled_connection_raises_an_arabic_timeout(self):
        srv = _Server(StallHandler)
        self.addCleanup(srv.close)
        started = time.time()
        with self.assertRaises(updater.UpdateError) as ctx:
            updater._http_bytes("http://127.0.0.1:%d/zip" % srv.port,
                                timeout=1, deadline=2)
        elapsed = time.time() - started
        self.assertLess(elapsed, 5, "استغرق %.1fs — المفروض يقطع بسرعة" % elapsed)
        self.assertIn("مهلة", str(ctx.exception))

    def test_a_trickling_download_stops_at_the_deadline(self):
        srv = _Server(TrickleHandler)
        self.addCleanup(srv.close)
        started = time.time()
        with self.assertRaises(updater.UpdateError) as ctx:
            updater._http_bytes("http://127.0.0.1:%d/zip" % srv.port,
                                timeout=5, deadline=1)
        elapsed = time.time() - started
        self.assertLess(elapsed, 6, "استغرق %.1fs" % elapsed)
        self.assertIn("مهلة", str(ctx.exception))

    def test_cancel_stops_a_running_download(self):
        srv = _Server(TrickleHandler)
        self.addCleanup(srv.close)
        seen = {"chunks": 0, "cancel": False}

        def on_progress(done, total):
            seen["chunks"] += 1
            if seen["chunks"] >= 1:
                seen["cancel"] = True

        with self.assertRaises(updater.UpdateError) as ctx:
            updater._http_bytes("http://127.0.0.1:%d/zip" % srv.port,
                                timeout=5, deadline=10,
                                on_progress=on_progress,
                                cancel=lambda: seen["cancel"])
        self.assertIn("أُلغي", str(ctx.exception))

    def test_progress_reports_bytes(self):
        srv = _Server(ZipHandler)
        self.addCleanup(srv.close)
        ZipHandler.payload = make_zip({"main.py": "print(1)\n"})
        seen = []
        data = updater._http_bytes("http://127.0.0.1:%d/zip" % srv.port,
                                   timeout=5, deadline=10,
                                   on_progress=lambda done, total: seen.append((done, total)))
        self.assertEqual(data, ZipHandler.payload)
        self.assertTrue(seen)
        self.assertEqual(seen[-1][0], len(ZipHandler.payload))
        self.assertEqual(seen[-1][1], len(ZipHandler.payload))


class ApplyUpdateTest(unittest.TestCase):
    def setUp(self):
        self.db, self.db_dir = fresh_db()
        self.base = tempfile.mkdtemp(prefix="app646_")
        srv = _Server(ZipHandler)
        self.srv = srv
        self.addCleanup(srv.close)
        self.addCleanup(self._cleanup)
        self.template = "http://127.0.0.1:%d/zip?o=%%s&r=%%s&s=%%s" % srv.port
        self._real_template = updater.ZIP_URL_TEMPLATE
        updater.ZIP_URL_TEMPLATE = self.template
        self.addCleanup(lambda: setattr(updater, "ZIP_URL_TEMPLATE", self._real_template))

    def _cleanup(self):
        self.db.close()
        shutil.rmtree(self.base, ignore_errors=True)
        shutil.rmtree(self.db_dir, ignore_errors=True)

    def _write(self, rel, content):
        path = os.path.join(self.base, *rel.split("/"))
        os.makedirs(os.path.dirname(path) or self.base, exist_ok=True)
        with open(path, "w", encoding="utf-8") as f:
            f.write(content)
        return path

    def _read(self, rel):
        with open(os.path.join(self.base, *rel.split("/")), encoding="utf-8") as f:
            return f.read()

    def test_install_reports_both_phases_and_replaces_files(self):
        ZipHandler.payload = make_zip({"main.py": "# new\n", "ui_theme.py": "# theme\n"})
        self._write("main.py", "# old\n")
        phases = []

        updated, rollback = updater.apply_update(
            self.db, self.base, "abc123", deadline=10,
            progress=lambda phase, done, total: phases.append((phase, done, total)))

        self.assertEqual(updated, 2)
        self.assertEqual(self._read("main.py"), "# new\n")
        self.assertEqual(self._read("ui_theme.py"), "# theme\n")
        kinds = {p[0] for p in phases}
        self.assertEqual(kinds, {"download", "install"})
        install = [p for p in phases if p[0] == "install"]
        self.assertEqual(install[-1][1], 2)      # آخر ملف
        self.assertEqual(install[-1][2], 2)
        self.assertTrue(rollback and os.path.isdir(rollback))

    def test_cancel_before_install_changes_nothing(self):
        ZipHandler.payload = make_zip({"main.py": "# new\n", "extra.py": "# extra\n"})
        self._write("main.py", "# old\n")
        with self.assertRaises(updater.UpdateError) as ctx:
            updater.apply_update(self.db, self.base, "abc123", deadline=10,
                                 cancel=lambda: True)
        self.assertIn("أُلغي", str(ctx.exception))
        self.assertEqual(self._read("main.py"), "# old\n")
        self.assertFalse(os.path.exists(os.path.join(self.base, "extra.py")))

    def test_old_progress_callback_still_works(self):
        """أي مستدعٍ قديم يمرّر (done, total) لا ينكسر."""
        ZipHandler.payload = make_zip({"main.py": "# new\n"})
        seen = []
        updater.apply_update(self.db, self.base, "abc123", deadline=10,
                             progress=lambda done, total: seen.append((done, total)))
        self.assertTrue(seen)
        self.assertEqual(seen[-1][0], 1)


class VersionCompareTest(unittest.TestCase):
    """بعد git pull البرنامج مايقولش "فيه تحديث" غلط."""

    def setUp(self):
        self.db, self.db_dir = fresh_db()
        self.addCleanup(self.db.close)
        self.addCleanup(shutil.rmtree, self.db_dir, True)
        self.sha = "1" * 40

    def test_local_git_sha_reads_the_git_folder_without_git_exe(self):
        base = tempfile.mkdtemp(prefix="git646_")
        self.addCleanup(shutil.rmtree, base, True)
        git = os.path.join(base, ".git")
        os.makedirs(os.path.join(git, "refs", "heads"))
        with open(os.path.join(git, "HEAD"), "w") as f:
            f.write("ref: refs/heads/main\n")
        with open(os.path.join(git, "refs", "heads", "main"), "w") as f:
            f.write(self.sha + "\n")
        real_run = updater.subprocess.run

        def no_git(*a, **k):
            raise OSError("git not found")
        updater.subprocess.run = no_git
        try:
            self.assertEqual(updater.local_git_sha(base), self.sha)
        finally:
            updater.subprocess.run = real_run

    def test_pulled_checkout_is_up_to_date_even_with_an_old_install_stamp(self):
        self.db.set_setting(updater.K_APPLIED_SHA, "2" * 40)     # آخر تثبيت قديم
        real_local, real_latest = updater.local_git_sha, updater.latest_commit
        updater.local_git_sha = lambda base_dir=None: self.sha
        updater.latest_commit = lambda: {"sha": self.sha, "date": "2026-12-01T00:00:00Z",
                                         "message": "v6.46"}
        try:
            result = updater.check_for_update(self.db)
        finally:
            updater.local_git_sha, updater.latest_commit = real_local, real_latest
        self.assertEqual(result["status"], "up_to_date")

    def test_a_real_newer_commit_is_still_offered(self):
        real_local, real_latest = updater.local_git_sha, updater.latest_commit
        updater.local_git_sha = lambda base_dir=None: self.sha
        updater.latest_commit = lambda: {"sha": "3" * 40, "date": "2026-12-01T00:00:00Z",
                                         "message": "v6.47"}
        try:
            result = updater.check_for_update(self.db)
        finally:
            updater.local_git_sha, updater.latest_commit = real_local, real_latest
        self.assertEqual(result["status"], "update_available")
        self.assertEqual(result["latest"]["sha"], "3" * 40)


if __name__ == "__main__":
    unittest.main()

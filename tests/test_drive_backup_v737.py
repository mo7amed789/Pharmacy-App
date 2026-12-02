"""v7.37: Google Drive upload of the encrypted backup. Stub transport only: no Google, no internet.

Run: python3 -m unittest tests.test_drive_backup_v737 -v
"""
import base64
import hashlib
import json
import os
import socket
import tempfile
import threading
import unittest
from datetime import datetime
import urllib.parse
import urllib.request
from datetime import datetime, timedelta

import drive_backup as DB_
import secure_backup as sb
from database import DB


class StubGoogle:
    """In-memory stand-in for accounts.google.com and the Drive v3 API."""

    def __init__(self):
        self.requests = []
        self.files = {}            # id -> dict(name, parents, appProperties, bytes)
        self.challenge = None
        self.codes = {}
        self.fail_network = 0      # raise this many network errors first
        self.refresh_error = None  # e.g. "invalid_grant"
        self.puts = []
        self.partial = False
        self._n = 0
        self.refresh_token = "RT-secret-refresh-token-xyz"

    def _id(self):
        self._n += 1
        return "id%d" % self._n

    def seed(self, name, ours=True, parent="F1", age_days=0):
        fid = self._id()
        self.files[fid] = {"name": name, "parents": [parent], "bytes": b"x",
                           "appProperties": dict(DB_.APP_PROP) if ours else {}}
        return fid

    def request(self, method, url, headers=None, data=None, timeout=60):
        self.requests.append((method, url))
        if self.fail_network > 0:
            self.fail_network -= 1
            raise DB_.DriveError("net", "network")
        u = urllib.parse.urlparse(url)
        q = urllib.parse.parse_qs(u.query)
        if url.startswith(DB_.TOKEN_URL):
            f = urllib.parse.parse_qs((data or b"").decode())
            if f["grant_type"][0] == "authorization_code":
                v = f["code_verifier"][0]
                ch = base64.urlsafe_b64encode(hashlib.sha256(v.encode()).digest()).decode().rstrip("=")
                if ch != self.challenge or f["code"][0] not in self.codes:
                    return DB_.Resp(400, {}, b'{"error":"invalid_grant"}')
                return DB_.Resp(200, {}, json.dumps({"refresh_token": self.refresh_token, "access_token": "AT1"}).encode())
            if self.refresh_error:
                return DB_.Resp(400, {}, json.dumps({"error": self.refresh_error}).encode())
            return DB_.Resp(200, {}, b'{"access_token":"AT1"}')
        if url.startswith(DB_.REVOKE_URL):
            return DB_.Resp(200, {}, b"{}")
        auth = (headers or {}).get("Authorization", "")
        if auth != "Bearer AT1":
            return DB_.Resp(401, {}, b"{}")
        if url.startswith(DB_.UPLOAD_URL) and method == "POST":
            meta = json.loads(data.decode())
            fid = self._id()
            self.files[fid] = {"name": meta["name"], "parents": meta["parents"],
                               "appProperties": meta.get("appProperties", {}), "bytes": b""}
            return DB_.Resp(200, {"location": "https://upload.example/session/" + fid}, b"{}")
        if url.startswith("https://upload.example/session/") and method == "PUT":
            fid = url.rsplit("/", 1)[1]
            rng = headers["Content-Range"]
            self.puts.append(rng)
            self.files[fid]["bytes"] += data
            total = int(rng.split("/")[1])
            if len(self.files[fid]["bytes"]) >= total:
                return DB_.Resp(200, {}, json.dumps({"id": fid, "name": self.files[fid]["name"]}).encode())
            hdr = {"range": "bytes=0-%d" % (len(self.files[fid]["bytes"]) - 1)} if self.partial else {}
            return DB_.Resp(308, hdr, b"")
        if url.startswith(DB_.FILES_URL):
            rest = u.path.rsplit("/files", 1)[1].strip("/")
            if method == "POST":
                meta = json.loads(data.decode())
                fid = self._id()
                self.files[fid] = {"name": meta["name"], "parents": [], "appProperties": meta.get("appProperties", {}),
                                   "bytes": b"", "folder": True}
                return DB_.Resp(200, {}, json.dumps({"id": fid}).encode())
            if method == "GET" and rest:
                if rest in self.files:
                    return DB_.Resp(200, {}, json.dumps({"id": rest, "trashed": False}).encode())
                return DB_.Resp(404, {}, b"{}")
            if method == "GET":
                qq = q["q"][0]
                assert "appProperties has" in qq, "list query must be limited to app-created files"
                parent = qq.split("'")[1]
                out = [{"id": i, "name": f["name"]} for i, f in self.files.items()
                       if parent in f["parents"] and f["appProperties"].get("pharmacyApp") == "secure-backup"]
                return DB_.Resp(200, {}, json.dumps({"files": out}).encode())
            if method == "DELETE" and rest in self.files:
                del self.files[rest]
                return DB_.Resp(204, {}, b"")
        return DB_.Resp(404, {}, b"{}")


class DriveBase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.base = self.tmp.name
        self.db = DB(os.path.join(self.base, "p.db"))
        self.db.set_setting("first_run_password_pending", "0")
        self.g = StubGoogle()
        DB_.set_transport(self.g)
        self._real = DB_.UrlTransport.request
        DB_.UrlTransport.request = lambda *a, **k: (_ for _ in ()).throw(AssertionError("real network used"))
        self._cc = socket.create_connection
        # loopback to our own OAuth catcher is the only socket a test may open
        self._real_dpapi = sb._dpapi
        self.dpapi_entropy = []

        def fake_dpapi(data, protect=True, entropy=None):
            self.dpapi_entropy.append(entropy)
            return data[::-1]
        sb._dpapi = fake_dpapi
        DB_._ALLOW_PLAIN = False
        self.sleeps = []

    def tearDown(self):
        sb._dpapi = self._real_dpapi
        DB_.UrlTransport.request = self._real
        DB_.set_transport(None)
        DB_.CHUNK = 8 * 1024 * 1024
        self.db.close()
        self.tmp.cleanup()

    def make_backup(self, name=None):
        sb.save_passphrase(self.base, "correct horse battery staple")
        folder = os.path.join(self.base, "bk")
        os.makedirs(folder, exist_ok=True)
        res = sb.run_backup(self.db, self.base, self.db.path, folder=folder, now=name)
        self.assertTrue(res["ok"], res)
        return res["path"]

    def ready(self, enabled=True):
        DB_.set_client(self.db, self.base, "cid.apps.example", "client-SECRET-abc")
        DB_._save_cred(self.base, dict(DB_._load_cred(self.base), refresh_token=self.g.refresh_token))
        DB_.set_enabled(self.db, enabled)


@unittest.skipUnless(sb.crypto_available(), "cryptography missing")
class DriveUpload(DriveBase):
    def test_off_by_default_nothing_is_sent(self):
        path = self.make_backup()
        self.assertFalse(DB_.is_enabled(self.db))
        self.assertIsNone(DB_.after_backup(self.db, self.base, {"ok": True, "path": path}))
        r = DB_.upload_now(self.db, self.base, path, sleep=self.sleeps.append)
        self.assertFalse(r["ok"])
        self.assertEqual(self.g.requests, [])

    def test_run_daily_does_not_touch_the_network_when_off(self):
        self.make_backup(name=datetime(2026, 1, 1))  # stamp مختلف عشان الاسم ميضربش مع run_daily
        self.db.set_setting(sb.K_FOLDER, os.path.join(self.base, "bk"))
        r = sb.run_daily(self.db, self.base, self.db.path)
        self.assertTrue(r["ok"])
        self.assertEqual(self.g.requests, [])

    def test_refuses_without_passphrase(self):
        path = self.make_backup()
        sb.forget_passphrase(self.base)
        self.ready()
        r = DB_.upload_now(self.db, self.base, path, sleep=self.sleeps.append)
        self.assertFalse(r["ok"])
        self.assertIn("كلمة سر", r["msg"])
        self.assertEqual(self.g.requests, [])

    def test_refuses_a_file_that_is_not_our_encrypted_backup(self):
        self.make_backup()
        plain = os.path.join(self.base, sb.PREFIX + "20260101_000000" + sb.SUFFIX)
        with open(plain, "wb") as f:
            f.write(b"SQLite format 3\x00 not encrypted")
        self.ready()
        r = DB_.upload_now(self.db, self.base, plain, sleep=self.sleeps.append)
        self.assertFalse(r["ok"])
        self.assertEqual(self.g.requests, [])
        other = os.path.join(self.base, "notes.txt")
        open(other, "w").write("hi")
        self.assertFalse(DB_.upload_now(self.db, self.base, other, sleep=self.sleeps.append)["ok"])
        self.assertEqual(self.g.requests, [])

    def test_uploads_the_encrypted_file_into_an_app_folder(self):
        path = self.make_backup()
        self.ready()
        r = DB_.upload_now(self.db, self.base, path, sleep=self.sleeps.append)
        self.assertTrue(r["ok"], r)
        ups = [f for f in self.g.files.values() if not f.get("folder")]
        self.assertEqual(len(ups), 1)
        with open(path, "rb") as fh:
            self.assertEqual(ups[0]["bytes"], fh.read())
        self.assertTrue(ups[0]["bytes"].startswith(sb.MAGIC_V2))
        self.assertEqual(ups[0]["appProperties"], DB_.APP_PROP)
        self.assertEqual(ups[0]["name"], os.path.basename(path))
        self.assertTrue(self.db.get_setting(DB_.K_LAST))
        # only one folder is created, then reused
        DB_.upload_now(self.db, self.base, path, sleep=self.sleeps.append)
        self.assertEqual(len([f for f in self.g.files.values() if f.get("folder")]), 1)

    def test_big_file_goes_up_in_resumable_chunks(self):
        path = self.make_backup()
        self.ready()
        DB_.CHUNK = 4096
        self.g.partial = True
        r = DB_.upload_now(self.db, self.base, path, sleep=self.sleeps.append)
        self.assertTrue(r["ok"], r)
        self.assertGreater(len(self.g.puts), 1)
        ups = [f for f in self.g.files.values() if not f.get("folder")]
        with open(path, "rb") as fh:
            self.assertEqual(ups[0]["bytes"], fh.read())

    def test_remote_retention_deletes_only_our_old_files_and_keeps_the_newest(self):
        path = self.make_backup()
        self.ready()
        now = datetime.now()
        old = sb.PREFIX + (now - timedelta(days=40)).strftime("%Y%m%d_%H%M%S") + sb.SUFFIX
        new = sb.PREFIX + (now - timedelta(days=2)).strftime("%Y%m%d_%H%M%S") + sb.SUFFIX
        DB_.upload_now(self.db, self.base, path, sleep=self.sleeps.append)   # creates the folder
        folder = self.db.get_setting(DB_.K_FOLDER_ID)
        a = self.g.seed(old, True, folder)
        b = self.g.seed(new, True, folder)
        foreign_old = self.g.seed(old.replace(".bak", "-x.bak"), False, folder)     # not ours: no app marker
        foreign_name = self.g.seed(sb.PREFIX + "19990101_000000" + sb.SUFFIX, False, folder)
        self.db.set_setting(sb.K_KEEP, 7)
        r = DB_.upload_now(self.db, self.base, path, sleep=self.sleeps.append)
        self.assertTrue(r["ok"])
        self.assertNotIn(a, self.g.files)
        for keep in (b, foreign_old, foreign_name):
            self.assertIn(keep, self.g.files)
        deletes = [u for m, u in self.g.requests if m == "DELETE"]
        self.assertTrue(all(any(x in u for x in (a,)) for u in deletes[-1:]))

    def test_the_newest_remote_copy_is_never_pruned(self):
        path = self.make_backup()
        self.ready()
        folder = "F9"
        self.db.set_setting(DB_.K_FOLDER_ID, folder)
        self.g.files[folder] = {"name": "f", "parents": [], "appProperties": {}, "bytes": b"", "folder": True}
        only = self.g.seed(sb.PREFIX + "20200101_000000" + sb.SUFFIX, True, folder)
        tok = "AT1"
        removed = DB_.prune_remote(self.g, tok, folder, 7)
        self.assertEqual(removed, [])
        self.assertIn(only, self.g.files)

    def test_retries_network_errors_with_growing_delay_then_gives_up(self):
        path = self.make_backup()
        self.ready()
        self.g.fail_network = 2
        r = DB_.upload_now(self.db, self.base, path, sleep=self.sleeps.append)
        self.assertTrue(r["ok"], r)
        self.assertEqual(self.sleeps, [30, 120])
        self.sleeps.clear()
        self.g.fail_network = 10
        r = DB_.upload_now(self.db, self.base, path, sleep=self.sleeps.append)
        self.assertFalse(r["ok"])
        self.assertEqual(self.sleeps, [30, 120])
        self.assertTrue(self.db.get_setting(DB_.K_ERROR))
        self.assertNotIn("Traceback", r["msg"])

    def test_revoked_login_is_a_plain_arabic_message_and_not_retried(self):
        path = self.make_backup()
        self.ready()
        self.g.refresh_error = "invalid_grant"
        r = DB_.upload_now(self.db, self.base, path, sleep=self.sleeps.append)
        self.assertFalse(r["ok"])
        self.assertIn("اربط حساب Google", r["msg"])
        self.assertEqual(self.sleeps, [])

    def test_after_backup_uploads_off_the_calling_thread(self):
        path = self.make_backup()
        self.ready()
        seen = {}
        orig = self.g.request

        def spy(*a, **k):
            seen["thread"] = threading.current_thread().name
            return orig(*a, **k)
        self.g.request = spy
        t = DB_.after_backup(self.db, self.base, {"ok": True, "path": path}, sleep=self.sleeps.append)
        self.assertIsNotNone(t)
        t.join(10)
        self.assertEqual(seen["thread"], "drive-backup-upload")
        self.assertNotEqual(t.ident, threading.main_thread().ident)

    def test_secrets_never_reach_logs_or_plain_files(self):
        path = self.make_backup()
        self.ready()
        DB_.upload_now(self.db, self.base, path, sleep=self.sleeps.append)
        raw = open(DB_.cred_path(self.base), "rb").read()
        self.assertTrue(raw.startswith(b"DPAPI\n"))
        self.assertNotIn(b"client-SECRET-abc", raw)
        self.assertNotIn(self.g.refresh_token.encode(), raw)
        self.assertIn(DB_.DPAPI_ENTROPY, self.dpapi_entropy)
        for secret in ("client-SECRET-abc", self.g.refresh_token, "AT1"):
            n = self.db.conn.execute("SELECT COUNT(*) FROM audit_log WHERE details LIKE ?", ("%" + secret + "%",)).fetchone()[0]
            n += self.db.conn.execute("SELECT COUNT(*) FROM system_log WHERE message LIKE ?", ("%" + secret + "%",)).fetchone()[0]
            self.assertEqual(n, 0)

    def test_no_dpapi_means_no_secret_is_saved_in_plain_text(self):
        sb._dpapi = self._real_dpapi            # on Linux this raises
        with self.assertRaises(DB_.DriveError):
            DB_.set_client(self.db, self.base, "cid", "secret")
        self.assertFalse(os.path.exists(DB_.cred_path(self.base)))

    def test_disconnect_forgets_the_login_and_turns_upload_off(self):
        self.ready()
        DB_.disconnect(self.db, self.base, http=self.g)
        self.assertFalse(DB_.is_connected(self.base))
        self.assertFalse(DB_.is_enabled(self.db))
        self.assertTrue(any(DB_.REVOKE_URL in u for _m, u in self.g.requests))


class DriveOAuth(DriveBase):
    def _browser(self, tamper_state=False, deny=False):
        g = self.g

        def open_browser(url):
            q = urllib.parse.parse_qs(urllib.parse.urlparse(url).query)
            self.auth_q = {k: v[0] for k, v in q.items()}
            g.challenge = q["code_challenge"][0]
            g.codes["CODE1"] = 1
            ret = q["redirect_uri"][0]
            params = {"state": "wrong" if tamper_state else q["state"][0]}
            params.update({"error": "access_denied"} if deny else {"code": "CODE1"})
            threading.Thread(target=lambda: urllib.request.urlopen(
                ret + "/?" + urllib.parse.urlencode(params), timeout=10).read(), daemon=True).start()
        return open_browser

    def test_pkce_drive_file_scope_and_refresh_token_protected(self):
        DB_.set_client(self.db, self.base, "cid.apps.example", "client-SECRET-abc")
        ok = DB_.connect(self.db, self.base, open_browser=self._browser(), http=self.g, timeout=10)
        self.assertTrue(ok)
        q = self.auth_q
        self.assertEqual(q["scope"], "https://www.googleapis.com/auth/drive.file")
        self.assertEqual(q["code_challenge_method"], "S256")
        self.assertTrue(q["redirect_uri"].startswith("http://127.0.0.1:"))
        self.assertEqual(q["client_id"], "cid.apps.example")
        self.assertTrue(DB_.is_connected(self.base))
        raw = open(DB_.cred_path(self.base), "rb").read()
        self.assertNotIn(self.g.refresh_token.encode(), raw)

    def test_mismatched_state_or_denied_consent_does_not_connect(self):
        DB_.set_client(self.db, self.base, "cid", "sec")
        with self.assertRaises(DB_.DriveError):
            DB_.connect(self.db, self.base, open_browser=self._browser(tamper_state=True), http=self.g, timeout=10)
        self.assertFalse(DB_.is_connected(self.base))
        with self.assertRaises(DB_.DriveError):
            DB_.connect(self.db, self.base, open_browser=self._browser(deny=True), http=self.g, timeout=10)
        self.assertFalse(DB_.is_connected(self.base))

    def test_connect_needs_client_details_first(self):
        with self.assertRaises(DB_.DriveError):
            DB_.connect(self.db, self.base, open_browser=lambda u: None, http=self.g, timeout=1)


if __name__ == "__main__":
    unittest.main()

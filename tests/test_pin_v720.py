"""v7.20 — shared PIN off by default, PIN refused on plain HTTP only when
HTTPS is actually reachable, per-account login lockout, and a staff account
carrying its own name on a phone sale. Disposable DB only.

Run: python3 -m unittest tests.test_pin_v720 -v
"""
import json
import os
import tempfile
import threading
import unittest
import urllib.error
import urllib.request

from database import DB
from mobile_server import _make_handler, _ReuseServer, _HTTPS_ACTIVE

LAN_IP = "192.168.137.10"


class _Base(unittest.TestCase):
    fake_ip = None

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = os.path.join(self.tmp.name, "test.db")
        db = DB(self.path)
        self.pin = db.ensure_mobile_pin()
        self.did = db.add_drug(dict(
            trade_en="V720", trade_ar="", scientific="", company="", form="Tabs",
            strength="", category="", strips_per_box=1, tablets_per_strip=1,
            buy_price=1, sell_price=2, min_stock=0, barcode=""))
        db.conn.execute(
            "INSERT INTO batches (drug_id,batch_no,expiry,qty_units,buy_price_unit,created_at)"
            " VALUES (?,?,?,?,?,?)", (self.did, "t", "2030-01-01", 100, 1, "2026-12-02"))
        # The first-run password flag is about the admin's own factory
        # password; these tests start after he has changed it.
        db.set_setting("first_run_password_pending", "0")
        db.conn.commit()
        db.close()
        self._https_before = _HTTPS_ACTIVE.get("on")
        self.handler = _make_handler(self.path)
        if self.fake_ip:
            self.handler._client_ip = lambda _self: self.fake_ip
        self.server = _ReuseServer(("127.0.0.1", 0), self.handler)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.base = "http://127.0.0.1:%d" % self.server.server_port

    def tearDown(self):
        _HTTPS_ACTIVE["on"] = self._https_before
        self.server.shutdown()
        self.server.server_close()
        self.thread.join()
        self.tmp.cleanup()

    def call(self, method, path, data=None, token=None, pin=None):
        headers = {"Content-Type": "application/json"}
        if token:
            headers["Authorization"] = "Bearer " + token
        if pin:
            headers["X-Mobile-PIN"] = pin
        req = urllib.request.Request(
            self.base + path, headers=headers, method=method,
            data=json.dumps(data).encode() if data is not None else None)
        try:
            with urllib.request.urlopen(req, timeout=20) as r:
                return r.status, json.load(r)
        except urllib.error.HTTPError as e:
            return e.code, json.load(e)

    def enable_shared_pin(self, on=True):
        db = DB(self.path, init=False)
        try:
            db.set_setting("mobile_shared_pin_enabled", "1" if on else "0")
        finally:
            db.close()

    def make_user(self, name, password="staff-password-1", role="cashier"):
        db = DB(self.path, init=False)
        try:
            db.create_user(name, password, role, name)
        finally:
            db.close()
        return name, password

    def login(self, name, password):
        return self.call("POST", "/api/login", dict(username=name, password=password))


class DefaultOff(_Base):
    def test_shared_pin_is_off_by_default(self):
        status, body = self.call("GET", "/api/invoices", pin=self.pin)
        self.assertEqual(status, 401)
        self.assertIn("مغلق", body["error"])

    def test_old_install_with_pin_on_still_works_without_https(self):
        # A pharmacy that never touched the switch keeps its old "1" and its
        # phones keep working while HTTPS is not running: no phone stranded.
        self.enable_shared_pin(True)
        _HTTPS_ACTIVE["on"] = False
        status, body = self.call("GET", "/api/invoices", pin=self.pin)
        self.assertEqual(status, 200, body)


class PinOnPlainHttp(_Base):
    fake_ip = LAN_IP

    def test_pin_refused_on_http_when_https_is_up(self):
        self.enable_shared_pin(True)
        _HTTPS_ACTIVE["on"] = True
        status, body = self.call("GET", "/api/invoices", pin=self.pin)
        self.assertEqual(status, 403)
        self.assertIn("8443", body["error"])

    def test_http_is_not_refused_when_https_is_down(self):
        # Same phone, same plain HTTP — but with no HTTPS listener there is
        # no alternative, so the PIN is not blocked.
        self.enable_shared_pin(True)
        _HTTPS_ACTIVE["on"] = False
        status, body = self.call("GET", "/api/invoices", pin=self.pin)
        self.assertEqual(status, 200, body)


class StaffAccount(_Base):
    def test_account_login_sale_carries_the_name(self):
        name, pw = self.make_user("منى")
        status, body = self.login(name, pw)
        self.assertEqual(status, 200, body)
        self.assertEqual(body["username"], name)
        token = body["token"]

        status, queue = self.call("GET", "/api/invoices", token=token)
        self.assertEqual(status, 200, queue)

        status, sale = self.call("POST", "/api/invoices", dict(
            items=[dict(drug_id=self.did, unit="box", qty=1)],
            payment="cash", client_ref="v720-1"), token=token)
        self.assertEqual(status, 200, sale)
        sid = sale["sale_id"]

        db = DB(self.path, init=False)
        try:
            row = db.conn.execute(
                "SELECT cashier FROM sales WHERE id=?", (sid,)).fetchone()
        finally:
            db.close()
        self.assertEqual(row["cashier"], name)

    def test_six_wrong_passwords_lock_the_account_only(self):
        name, pw = self.make_user("منى")
        other, other_pw = self.make_user("سامي")
        codes = [self.login(name, "wrong-password")[0] for _ in range(5)]
        self.assertEqual(codes, [401, 401, 401, 401, 429])
        status, body = self.login(name, "wrong-password")
        self.assertEqual(status, 429, body)
        # Locked even with the right password, and it does not touch anyone else.
        self.assertEqual(self.login(name, pw)[0], 429)
        self.assertEqual(self.login(other, other_pw)[0], 200)

    def test_lock_survives_reopening_the_database(self):
        name, pw = self.make_user("منى")
        for _ in range(5):
            self.login(name, "wrong-password")
        db = DB(self.path, init=False)
        try:
            self.assertTrue(db.login_locked(name)[0])
        finally:
            db.close()

    def test_success_clears_the_counter(self):
        name, pw = self.make_user("منى")
        for _ in range(4):
            self.assertEqual(self.login(name, "wrong-password")[0], 401)
        self.assertEqual(self.login(name, pw)[0], 200)
        db = DB(self.path, init=False)
        try:
            self.assertEqual(db.login_locked(name), (False, 0))
        finally:
            db.close()
        for _ in range(4):
            self.assertEqual(self.login(name, "wrong-password")[0], 401)


class LockoutTable(_Base):
    def test_table_is_additive_and_migration_is_idempotent(self):
        db = DB(self.path, init=False)
        try:
            cols = [r[1] for r in db.conn.execute("PRAGMA table_info(login_lockouts)")]
            self.assertEqual(cols, ["username", "fails", "locked_until", "updated_at"])
            db._migrate_v7_20()
            db._migrate_v7_20()
        finally:
            db.close()


if __name__ == "__main__":
    unittest.main()

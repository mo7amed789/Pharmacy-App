"""v7.23 — branch scoping proved end to end: a phone sale carries the cashier's
branch and cannot land in another one; unassigned (NULL-branch) stock is
invisible to a scoped cashier; the first branch adopts unassigned rows.

Run: python3 -m unittest tests.test_branch_scope_v723 -v
"""
import json
import os
import tempfile
import threading
import unittest
import urllib.error
import urllib.request

from database import DB
from mobile_server import _make_handler, _ReuseServer


class BranchScope(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = os.path.join(self.tmp.name, "scope.db")
        db = DB(self.path)
        db.set_setting("first_run_password_pending", "0")
        self.b1 = db.add_branch("admin", "الفرع الرئيسي", "")
        self.b2 = db.add_branch("admin", "فرع تاني", "")
        db.create_user("منى", "staff-password-1", "cashier", "منى", self.b1)
        db.create_user("سامي", "staff-password-1", "cashier", "سامي", self.b2)
        self.d_legacy = self._drug(db, "LEGACY-NULL", None)
        self.d_one = self._drug(db, "BRANCH-ONE", self.b1)
        self.d_two = self._drug(db, "BRANCH-TWO", self.b2)
        db.close()
        self.handler = _make_handler(self.path)
        self.server = _ReuseServer(("127.0.0.1", 0), self.handler)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.base = "http://127.0.0.1:%d" % self.server.server_port
        self.token = self.login("سامي")["token"]

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join()
        self.tmp.cleanup()

    @staticmethod
    def _drug(db, name, branch_id):
        did = db.add_drug(dict(trade_en=name, trade_ar="", scientific="", company="", form="Tabs",
                               strength="", category="", strips_per_box=1, tablets_per_strip=1,
                               buy_price=1, sell_price=2, min_stock=0, barcode=""))
        db.conn.execute(
            "INSERT INTO batches (drug_id,batch_no,expiry,qty_units,buy_price_unit,created_at,branch_id)"
            " VALUES (?,?,?,?,?,?,?)", (did, "t", "2030-01-01", 50, 1, "2026-12-02", branch_id))
        db.conn.commit()
        return did

    def call(self, method, path, data=None, token=None):
        headers = {"Content-Type": "application/json"}
        if token:
            headers["Authorization"] = "Bearer " + token
        req = urllib.request.Request(
            self.base + path, headers=headers, method=method,
            data=json.dumps(data).encode() if data is not None else None)
        try:
            with urllib.request.urlopen(req, timeout=20) as r:
                return r.status, json.load(r)
        except urllib.error.HTTPError as e:
            return e.code, json.load(e)

    def login(self, name, password="staff-password-1"):
        status, body = self.call("POST", "/api/login", dict(username=name, password=password))
        self.assertEqual(status, 200, body)
        return body

    def sale(self, drug_id, ref, token=None):
        return self.call("POST", "/api/invoices", dict(
            items=[dict(drug_id=drug_id, unit="box", qty=1)],
            payment="cash", client_ref=ref), token=token or self.token)

    def test_phone_sale_carries_the_cashier_and_their_branch(self):
        status, body = self.sale(self.d_two, "scope-1")
        self.assertEqual(status, 200, body)
        db = DB(self.path, init=False)
        try:
            row = db.conn.execute("SELECT cashier, branch_id FROM sales WHERE id=?",
                                  (body["sale_id"],)).fetchone()
        finally:
            db.close()
        self.assertEqual(row["cashier"], "سامي")
        self.assertEqual(row["branch_id"], self.b2)

    def test_a_cashier_cannot_sell_another_branch_stock(self):
        status, body = self.sale(self.d_one, "scope-2")
        self.assertEqual(status, 400, body)
        self.assertIn("المخزون", body["error"])

    def test_unassigned_stock_is_invisible_to_a_scoped_cashier(self):
        db = DB(self.path, init=False)
        try:
            db.set_scope(self.b1, "منى")
            self.assertEqual(db.available_stock(self.d_legacy), 0)
            self.assertEqual(db.available_stock(self.d_one), 50)
            db.set_scope(None, "admin")
            self.assertEqual(db.available_stock(self.d_legacy), 50)
        finally:
            db.close()

    def test_a_scoped_cashier_cannot_sell_unassigned_stock(self):
        status, body = self.sale(self.d_legacy, "scope-3")
        self.assertEqual(status, 400, body)

    def test_the_first_branch_adopts_unassigned_rows(self):
        tmp = tempfile.TemporaryDirectory()
        path = os.path.join(tmp.name, "fresh.db")
        db = DB(path)
        try:
            did = self._drug(db, "PRE-BRANCH", None)
            self.assertEqual(db.available_stock(did), 50)
            bid = db.add_branch("admin", "الفرع الرئيسي", "")
            row = db.conn.execute("SELECT branch_id FROM batches WHERE drug_id=?", (did,)).fetchone()
            self.assertEqual(row["branch_id"], bid)
        finally:
            db.close()
            tmp.cleanup()


if __name__ == "__main__":
    unittest.main()

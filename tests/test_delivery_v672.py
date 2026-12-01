# -*- coding: utf-8 -*-
"""v6.72 — صفحة السواق على السيرفر المحلي (الدفعة د).

الاختبار بيشغّل السيرفر المحلي فعلاً على بورت فاضي، وبيضرب
/api/delivery/pickup بالـ HTTP زي ما موبايل السواق بيعمل بالظبط.
"""
import json
import os
import socket
import sys
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import database
import delivery


def free_port():
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    p = s.getsockname()[1]
    s.close()
    return p


class TestDriverPage(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp(prefix="dlv672_")
        cls.db_path = os.path.join(cls.tmp, "t.db")
        db = database.DB(path=cls.db_path)
        cls.driver_id, cls.driver_code = delivery.add_driver_with_code(
                                            db, "محمد سيد", alias="أبو سيد",
                                            phone="01001234567", code="123456",
                                            user="admin")
        items = [{"drug_id": None, "qty_units": 10, "qty_display": 1,
                  "unit_price": 50, "line_total": 50}]
        cls.order_id = delivery.create_order(db, items, customer_name="أم خالد",
                                             phone="01098765432", area="المنصورة",
                                             entered_by="هبة", delivery_fee=0,
                                             when="2026-12-01")
        cls.order_no = delivery.get_order(db, cls.order_id)["order_no"]
        delivery.mark_prepared(db, cls.order_id, "نورهان")
        db.close()

        import mobile_server
        cls.port = free_port()
        cls.srv = mobile_server.MobileServer(db_path=cls.db_path, port=cls.port,
                                             https_port=free_port())
        cls.srv.start()
        time.sleep(0.4)

    @classmethod
    def tearDownClass(cls):
        try:
            cls.srv.stop()
        except Exception:
            pass

    def _post(self, payload):
        url = "http://127.0.0.1:%d/api/delivery/pickup" % self.port
        data = json.dumps(payload).encode("utf-8")
        req = urllib.request.Request(url, data=data,
                                     headers={"Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=5) as r:
                return r.status, json.loads(r.read().decode("utf-8"))
        except urllib.error.HTTPError as e:
            return e.code, json.loads(e.read().decode("utf-8"))

    def test_driver_page_is_served(self):
        url = "http://127.0.0.1:%d/driver" % self.port
        with urllib.request.urlopen(url, timeout=5) as r:
            body = r.read().decode("utf-8")
        self.assertEqual(r.status, 200)
        self.assertIn("/api/delivery/pickup", body)
        self.assertIn("رقم الطلبية", body)

    def test_wrong_code_is_refused_and_logged(self):
        code, body = self._post({"order_no": self.order_no, "code": "9999"})
        self.assertEqual(code, 401)
        self.assertIn("الكود", body["error"])
        db = database.DB(path=self.db_path, init=False)
        try:
            n = db.conn.execute(
                "SELECT COUNT(*) c FROM delivery_pickup_log WHERE ok=0").fetchone()["c"]
            self.assertGreaterEqual(n, 1)
        finally:
            db.close()

    def test_unknown_order_refused(self):
        code, body = self._post({"order_no": "DLV-19000101-9999", "code": self.driver_code})
        self.assertEqual(code, 404)

    def test_missing_fields_refused(self):
        code, body = self._post({"order_no": "", "code": ""})
        self.assertEqual(code, 400)

    def test_correct_code_records_pickup(self):
        code, body = self._post({"order_no": self.order_no, "code": self.driver_code})
        self.assertEqual(code, 200, body)
        self.assertTrue(body["ok"])
        self.assertEqual(body["driver"], "أبو سيد")
        self.assertAlmostEqual(body["total"], 50.0)
        db = database.DB(path=self.db_path, init=False)
        try:
            o = db.conn.execute("SELECT * FROM delivery_orders WHERE id=?",
                                (self.order_id,)).fetchone()
            self.assertEqual(o["driver_id"], self.driver_id)
            self.assertTrue(o["picked_at"])
            self.assertEqual(o["status"], "out")
            self.assertEqual(o["prepared_by"], "نورهان")
        finally:
            db.close()

    def test_second_pickup_refused(self):
        code, body = self._post({"order_no": self.order_no, "code": self.driver_code})
        self.assertEqual(code, 409)   # الطلبية خرجت خلاص


if __name__ == "__main__":
    unittest.main(verbosity=2)

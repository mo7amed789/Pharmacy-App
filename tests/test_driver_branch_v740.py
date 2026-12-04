# -*- coding: utf-8 -*-
"""v7.40 — الطلبيه بتروح لسواق فرعها اللي في شيفت بس.

اللي بيتأكد هنا على قاعدة بيانات حقيقية وسيرفر حقيقي:
  * فرعين وسواقين: سواق فرع تاني ما بيشوفش الطلبيه وما بيقدرش يقبلها
    (ولا من الموبايل، حتى لو رقم الطلبيه وصله)؛
  * سواق فرعه صح بس مش في شيفت: ما بيشوفش حاجة، وبعد ما يبدأ شيفته
    الطلبيه بتوصل له؛
  * السباق على القبول زي ما هو: اتنين على نفس الفرع ونفس اللحظة، واحد بس
    بيكسب والتاني بياخد «خدها فلان قبلك»؛
  * الفلوس ما اتغيرتش: القبول مش بيع — فاتورة واحدة وكاش مرة واحدة وقت
    التسليم بس؛
  * صيدلية على فرع واحد (أو من غير فروع) بتفضل شغالة زي ما هي: سواق من
    غير فرع بياخد طلبيات الفرع الوحيد.

Stdlib unittest only. Run:  python3 tests/test_driver_branch_v740.py
Exit 0 only if ALL tests pass.
"""
import json
import os
import shutil
import sys
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import delivery
from database import DB


class _Base(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="dlv740_")
        self.addCleanup(shutil.rmtree, self.dir, True)
        self.path = os.path.join(self.dir, "pharmacy.db")
        self.db = DB(path=self.path)
        self.addCleanup(self.db.close)
        self.db.set_actor("admin")
        self.did = self.db.add_drug({"trade_en": "Panadol", "strength": "500mg",
                                     "form": "tab", "strips_per_box": 2,
                                     "tablets_per_strip": 10, "buy_price": 10,
                                     "sell_price": 40, "min_stock": 0})
        self.db.conn.execute("INSERT INTO batches(drug_id,expiry,qty_units)"
                             " VALUES(?,?,?)", (self.did, "2030-12-31", 400))
        self.db.conn.commit()

    def _order(self, branch_id=None, entered_by="admin", fee=0.0):
        return delivery.create_order(
            self.db, [{"drug_id": self.did, "qty_units": 20, "qty_display": 1,
                       "unit_price": 40, "line_total": 40}],
            customer_name="عميل", phone="01012345678", address="شارع 5",
            area="سيدي بشر", entered_by=entered_by, delivery_fee=fee,
            payment_mode="cod", when="2026-12-04", branch_id=branch_id)

    def _ids(self, rows):
        return [o["id"] for o in rows]


class BranchAndShiftV740(_Base):
    def setUp(self):
        _Base.setUp(self)
        self.b1 = self.db.add_branch("admin", "فرع سموحة", "")
        self.b2 = self.db.add_branch("admin", "فرع سيدي بشر", "")
        self.dA = delivery.add_driver(self.db, "أحمد", alias="أحمد دليفري",
                                      code="111111", user="admin", branch_id=self.b1)
        self.dA2 = delivery.add_driver(self.db, "سيد", alias="سيد دليفري",
                                       code="222222", user="admin", branch_id=self.b1)
        self.dB = delivery.add_driver(self.db, "محمود", alias="محمود دليفري",
                                      code="333333", user="admin", branch_id=self.b2)
        # أحمد ومحمود في شيفت، سيد لسه ما بدأش
        delivery.start_driver_shift(self.db, self.dA, user="admin")
        delivery.start_driver_shift(self.db, self.dB, user="admin")

    # ---------------- الفرع ----------------
    def test_offer_reaches_only_the_order_branch(self):
        oid = self._order(branch_id=self.b1)
        self.assertIn(oid, self._ids(delivery.pending_offers(self.db, self.dA)))
        self.assertEqual(self._ids(delivery.pending_offers(self.db, self.dB)), [])

    def test_other_branch_driver_cannot_accept(self):
        oid = self._order(branch_id=self.b1)
        with self.assertRaises(ValueError) as ctx:
            delivery.accept_order(self.db, oid, self.dB)
        self.assertIn("فرع", str(ctx.exception))
        self.assertIsNone(delivery.get_order(self.db, oid)["driver_id"])

    def test_order_carries_the_branch_of_who_entered_it(self):
        self.db.create_user("منى", "staff-password-1", "cashier", "منى", self.b2)
        oid = self._order(entered_by="منى")
        self.assertEqual(int(delivery.get_order(self.db, oid)["branch_id"]), int(self.b2))
        self.assertIn(oid, self._ids(delivery.pending_offers(self.db, self.dB)))
        self.assertNotIn(oid, self._ids(delivery.pending_offers(self.db, self.dA)))

    # ---------------- الشيفت ----------------
    def test_off_shift_driver_sees_nothing(self):
        oid = self._order(branch_id=self.b1)
        self.assertFalse(delivery.on_shift(self.db, self.dA2))
        self.assertNotIn(oid, self._ids(delivery.pending_offers(self.db, self.dA2)))

    def test_off_shift_driver_cannot_accept(self):
        oid = self._order(branch_id=self.b1)
        with self.assertRaises(ValueError) as ctx:
            delivery.accept_order(self.db, oid, self.dA2)
        self.assertIn("شيفت", str(ctx.exception))
        self.assertIsNone(delivery.get_order(self.db, oid)["driver_id"])

    def test_starting_the_shift_brings_the_offer(self):
        oid = self._order(branch_id=self.b1)
        delivery.start_driver_shift(self.db, self.dA2, user="admin")
        self.assertTrue(delivery.on_shift(self.db, self.dA2))
        self.assertIn(oid, self._ids(delivery.pending_offers(self.db, self.dA2)))
        fresh = delivery.accept_order(self.db, oid, self.dA2)
        self.assertEqual(int(fresh["driver_id"]), int(self.dA2))

    def test_ending_the_shift_takes_the_offers_away(self):
        oid = self._order(branch_id=self.b1)
        self.assertIn(oid, self._ids(delivery.pending_offers(self.db, self.dA)))
        delivery.end_driver_shift(self.db, self.dA, user="admin")
        self.assertFalse(delivery.on_shift(self.db, self.dA))
        self.assertNotIn(oid, self._ids(delivery.pending_offers(self.db, self.dA)))
        with self.assertRaises(ValueError):
            delivery.accept_order(self.db, oid, self.dA)

    def test_shift_is_recorded_once_and_audited(self):
        delivery.start_driver_shift(self.db, self.dA, user="admin")   # بدأ قبل كده
        rows = self.db.conn.execute(
            "SELECT COUNT(*) FROM delivery_driver_shifts WHERE driver_id=?",
            (self.dA,)).fetchone()[0]
        self.assertEqual(int(rows), 1)
        actions = [r["action"] for r in self.db.conn.execute(
            "SELECT action FROM audit_log").fetchall()]
        self.assertIn("delivery_driver_shift_start", actions)

    # ---------------- السباق زي ما هو ----------------
    def test_race_on_the_same_branch_still_has_one_winner(self):
        oid = self._order(branch_id=self.b1)
        delivery.start_driver_shift(self.db, self.dA2, user="admin")
        results = []
        lock = threading.Lock()

        def grab(driver_id):
            db2 = DB(path=self.path, init=False)
            try:
                delivery.accept_order(db2, oid, driver_id)
                with lock:
                    results.append(("ok", driver_id))
            except ValueError as e:
                with lock:
                    results.append(("refused", str(e)))
            finally:
                db2.close()

        threads = [threading.Thread(target=grab, args=(self.dA,)),
                   threading.Thread(target=grab, args=(self.dA2,))]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        ok = [r for r in results if r[0] == "ok"]
        refused = [r for r in results if r[0] == "refused"]
        self.assertEqual(len(ok), 1, results)
        self.assertEqual(len(refused), 1, results)
        self.assertIn("خدها", refused[0][1])
        self.assertEqual(int(delivery.get_order(self.db, oid)["driver_id"]), int(ok[0][1]))

    # ---------------- الفلوس ----------------
    def test_accepting_moves_no_money(self):
        oid = self._order(branch_id=self.b1, fee=15.0)
        delivery.accept_order(self.db, oid, self.dA)
        sales = self.db.conn.execute("SELECT COUNT(*) FROM sales").fetchone()[0]
        self.assertEqual(int(sales), 0)
        self.assertEqual(delivery.cash_due_for_driver(self.db, self.dA)["cash"], 0.0)

    def test_delivering_after_accept_is_one_invoice_one_cash_row(self):
        oid = self._order(branch_id=self.b1, fee=15.0)
        delivery.accept_order(self.db, oid, self.dA)
        delivery.mark_prepared(self.db, oid, "admin")
        delivery.mark_picked(self.db, oid, self.dA)
        # الفاتورة بتتسجل على فرع الكاشير اللي بيسلّم (زي ما البرنامج بيعمل)
        self.db.set_scope(self.b1)
        delivery.deliver_order(self.db, oid, "admin")
        sales = self.db.conn.execute("SELECT COUNT(*) FROM sales").fetchone()[0]
        self.assertEqual(int(sales), 1)          # فاتورة واحدة
        due = delivery.cash_due_for_driver(self.db, self.dA)
        self.assertEqual(due["orders"], 1)       # حركة كاش واحدة
        self.assertAlmostEqual(due["cash"], float(delivery.get_order(self.db, oid)["total"]),
                               places=2)
        self.assertEqual(int(delivery.get_order(self.db, oid)["driver_id"]), int(self.dA))


class SingleBranchStillWorksV740(_Base):
    """الصيدلية اللي على فرع واحد أو من غير فروع: مفيش أي تغيير في السلوك."""

    def test_one_branch_driver_without_branch_takes_the_order(self):
        b1 = self.db.add_branch("admin", "الفرع الرئيسي", "")
        d = delivery.add_driver(self.db, "أحمد", code="111111", user="admin")
        delivery.start_driver_shift(self.db, d, user="admin")
        oid = self._order()
        self.assertIn(oid, self._ids(delivery.pending_offers(self.db, d)))
        fresh = delivery.accept_order(self.db, oid, d)
        self.assertEqual(int(fresh["driver_id"]), int(d))

    def test_no_branches_at_all_driver_takes_the_order(self):
        d = delivery.add_driver(self.db, "أحمد", code="111111", user="admin")
        delivery.start_driver_shift(self.db, d, user="admin")
        oid = self._order()
        self.assertIn(oid, self._ids(delivery.pending_offers(self.db, d)))

    def test_multi_branch_unassigned_driver_gets_nothing(self):
        self.db.add_branch("admin", "فرع أ", "")
        self.db.add_branch("admin", "فرع ب", "")
        d = delivery.add_driver(self.db, "أحمد", code="111111", user="admin")
        delivery.start_driver_shift(self.db, d, user="admin")
        oid = self._order()
        self.assertNotIn(oid, self._ids(delivery.pending_offers(self.db, d)))
        # الشاشة بتقول «غير معيّن» — مفيش فرع مخترع بيتحسب له
        self.assertIsNone(delivery.effective_branch(self.db, None))
        self.assertIsNone(delivery.get_driver(self.db, d)["branch_id"])


class DriverApiV740(_Base):
    """نفس القواعد من الموبايل: البورد والقبول والشيفت على السيرفر الحقيقي."""

    def setUp(self):
        _Base.setUp(self)
        self.b1 = self.db.add_branch("admin", "فرع سموحة", "")
        self.b2 = self.db.add_branch("admin", "فرع سيدي بشر", "")
        self.dA = delivery.add_driver(self.db, "أحمد", alias="أحمد دليفري",
                                      code="111111", user="admin", branch_id=self.b1)
        self.dB = delivery.add_driver(self.db, "محمود", alias="محمود دليفري",
                                      code="333333", user="admin", branch_id=self.b2)
        delivery.start_driver_shift(self.db, self.dA, user="admin")
        delivery.start_driver_shift(self.db, self.dB, user="admin")
        self.oid = self._order(branch_id=self.b1)
        self.db.close()
        self.db = DB(path=self.path, init=False)
        self.addCleanup(self.db.close)

        from mobile_server import MobileServer
        self.server = MobileServer(db_path=self.path, port=8098, https_port=8096)
        self.server.start()
        self.addCleanup(self.server.stop)
        time.sleep(1.5)
        self.base = "http://127.0.0.1:8098"

    def _get(self, path, code=None):
        req = urllib.request.Request(self.base + path)
        if code:
            req.add_header("X-Driver-Code", code)
        try:
            r = urllib.request.urlopen(req, timeout=15)
            return r.status, json.loads(r.read().decode())
        except urllib.error.HTTPError as e:
            return e.code, json.loads(e.read().decode())

    def _post(self, path, payload):
        req = urllib.request.Request(
            self.base + path, data=json.dumps(payload).encode(),
            headers={"Content-Type": "application/json"})
        try:
            r = urllib.request.urlopen(req, timeout=15)
            return r.status, json.loads(r.read().decode())
        except urllib.error.HTTPError as e:
            return e.code, json.loads(e.read().decode())

    def test_other_branch_driver_board_is_empty_and_accept_is_refused(self):
        st, body = self._get("/api/driver/board", "333333")
        self.assertEqual(st, 200)
        self.assertEqual([o["id"] for o in body["offers"]], [])
        self.assertEqual(body["branch"], "فرع سيدي بشر")
        st, body = self._post("/api/driver/accept", {"order_id": self.oid, "code": "333333"})
        self.assertEqual(st, 409)
        self.assertIn("فرع", body["error"])

    def test_same_branch_driver_sees_it_and_accepts(self):
        st, body = self._get("/api/driver/board", "111111")
        self.assertEqual(st, 200)
        self.assertEqual([o["id"] for o in body["offers"]], [self.oid])
        self.assertTrue(body["on_shift"])
        # العميل وتليفونه والأصناف موجودين في الكارت قبل القبول
        card = body["offers"][0]
        self.assertEqual(card["customer"], "عميل")
        self.assertEqual(card["phone"], "01012345678")
        self.assertTrue(card["items_detail"])
        st, body = self._post("/api/driver/accept", {"order_id": self.oid, "code": "111111"})
        self.assertEqual(st, 200)
        self.assertTrue(body["accepted"])

    def test_shift_endpoint_controls_the_offers(self):
        st, body = self._post("/api/driver/shift", {"action": "end", "code": "111111"})
        self.assertEqual(st, 200)
        self.assertFalse(body["on_shift"])
        self.assertEqual([o["id"] for o in body["offers"]], [])
        st, body = self._post("/api/driver/shift", {"action": "start", "code": "111111"})
        self.assertEqual(st, 200)
        self.assertTrue(body["on_shift"])
        self.assertEqual([o["id"] for o in body["offers"]], [self.oid])


if __name__ == "__main__":
    unittest.main(verbosity=2)

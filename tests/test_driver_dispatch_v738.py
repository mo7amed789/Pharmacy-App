# -*- coding: utf-8 -*-
"""v7.38 — السواق بيشوف الطلبية الجديدة ويقبلها من موبايله.

اللي بيتأكد هنا على قاعدة بيانات حقيقية ومعاملات حقيقية:
  * الطلبية اللي الصيدلي دخلها بتظهر لكل السواقين الشغالين (الوضع الافتراضي)؛
  * سواقين ضغطوا «قبول» في نفس اللحظة: واحد بس بيتسجل، والتاني بياخد
    جملة مفهومة — مش طلبية مكررة ولا رسالة فاضية؛
  * القبول بيسجل السواق ووقته على الطلبية، وبيبان في delivery_offers
    وفي سجل النشاط بالاسم؛
  * الطلبية المقبولة بتتشال من قايمة باقي السواقين؛
  * اللي رفضها بيشيلها من قايمته لوحده، وباقي السواقين لسه بيشوفوها؛
  * الفلوس زي ما هي: القبول مش بيع ومش تسليم — كاش السواق صفر لحد ما
    الطلبية تتسلم فعلاً؛
  * وضع «إسناد لسواق واحد»: السواق التاني مش بيشوف الطلبية خالص.

Stdlib unittest only. Run:  python3 tests/test_driver_dispatch_v738.py
Exit 0 only if ALL tests pass.
"""
import os
import shutil
import sys
import tempfile
import threading
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import delivery
from database import DB


class DriverAcceptV738(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="dlv738_")
        self.addCleanup(shutil.rmtree, self.dir, True)
        self.db = DB(path=os.path.join(self.dir, "pharmacy.db"))
        self.addCleanup(self.db.close)
        self.db.set_actor("admin")
        self.did = self.db.add_drug({"trade_en": "Panadol", "strength": "500mg",
                                     "form": "tab", "strips_per_box": 2,
                                     "tablets_per_strip": 10, "buy_price": 10,
                                     "sell_price": 40, "min_stock": 0})
        self.db.conn.execute("INSERT INTO batches(drug_id,expiry,qty_units)"
                             " VALUES(?,?,?)", (self.did, "2030-12-31", 400))
        self.db.conn.commit()
        self.d1 = delivery.add_driver(self.db, "أحمد", alias="أحمد دليفري",
                                      code="111111", user="admin")
        self.d2 = delivery.add_driver(self.db, "محمود", alias="محمود دليفري",
                                      code="222222", user="admin")
        # v7.40: مفيش طلبات بتوصل لسواق من غير شيفت مفتوح — الشيفت هنا جزء
        # من تجهيز الاختبار، وقواعد السباق نفسها ما اتغيرتش.
        delivery.start_driver_shift(self.db, self.d1, user="admin")
        delivery.start_driver_shift(self.db, self.d2, user="admin")

    # ---------------- helpers ----------------
    def _order(self, fee=0.0):
        oid = delivery.create_order(
            self.db, [{"drug_id": self.did, "qty_units": 20, "qty_display": 1,
                       "unit_price": 40, "line_total": 40}],
            customer_name="عميل", phone="01012345678", address="شارع 5",
            area="سيدي بشر", entered_by="admin", delivery_fee=fee,
            payment_mode="cod", when="2026-12-04")
        return oid

    def _fresh(self, oid):
        return delivery.get_order(self.db, oid)

    def _audit_actions(self):
        return [r["action"] for r in self.db.conn.execute(
            "SELECT action FROM audit_log ORDER BY id").fetchall()]

    # ---------------- broadcast ----------------
    def test_new_order_reaches_every_active_driver(self):
        oid = self._order()
        self.assertIn(oid, [o["id"] for o in delivery.pending_offers(self.db, self.d1)])
        self.assertIn(oid, [o["id"] for o in delivery.pending_offers(self.db, self.d2)])
        self.assertEqual(delivery.unaccepted_count(self.db), 1)

    def test_accept_records_driver_and_time(self):
        oid = self._order()
        fresh = delivery.accept_order(self.db, oid, self.d1, user="أحمد دليفري")
        self.assertEqual(int(fresh["driver_id"]), int(self.d1))
        self.assertTrue(str(fresh["accepted_at"] or "").strip())
        self.assertEqual(fresh["status"], "new")   # الحالة زي ما هي
        self.assertIn("delivery_order_accepted", self._audit_actions())
        self.assertIn("أحمد", delivery.accepted_label(self.db, fresh))

    def test_accepted_order_leaves_the_other_drivers_queue(self):
        oid = self._order()
        delivery.accept_order(self.db, oid, self.d1)
        self.assertNotIn(oid, [o["id"] for o in delivery.pending_offers(self.db, self.d2)])
        self.assertIn(oid, [o["id"] for o in delivery.my_open_orders(self.db, self.d1)])
        self.assertEqual(delivery.unaccepted_count(self.db), 0)

    def test_two_drivers_accept_at_the_same_moment_only_one_wins(self):
        oid = self._order()
        results = []
        lock = threading.Lock()

        def grab(driver_id):
            db2 = DB(path=self.db.path, init=False)
            try:
                delivery.accept_order(db2, oid, driver_id)
                with lock:
                    results.append(("ok", driver_id))
            except ValueError as e:
                with lock:
                    results.append(("refused", str(e)))
            finally:
                db2.close()

        threads = [threading.Thread(target=grab, args=(self.d1,)),
                   threading.Thread(target=grab, args=(self.d2,))]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        ok = [r for r in results if r[0] == "ok"]
        refused = [r for r in results if r[0] == "refused"]
        self.assertEqual(len(ok), 1, results)
        self.assertEqual(len(refused), 1, results)
        self.assertIn("خدها", refused[0][1])
        self.assertEqual(int(self._fresh(oid)["driver_id"]), int(ok[0][1]))

    def test_money_is_unchanged_by_accepting(self):
        oid = self._order(fee=15.0)
        before = delivery.cash_due_for_driver(self.db, self.d1)
        delivery.accept_order(self.db, oid, self.d1)
        after = delivery.cash_due_for_driver(self.db, self.d1)
        self.assertEqual(before["cash"], 0.0)
        self.assertEqual(after["cash"], 0.0)      # لسه ما تسلمتش
        self.assertEqual(after["orders"], 0)
        # ومفيش فاتورة ولا حركة مخزون من القبول
        sales = self.db.conn.execute("SELECT COUNT(*) FROM sales").fetchone()[0]
        self.assertEqual(int(sales), 0)

    def test_decline_hides_it_only_for_that_driver(self):
        oid = self._order()
        delivery.decline_order(self.db, oid, self.d1, user="أحمد دليفري")
        self.assertNotIn(oid, [o["id"] for o in delivery.pending_offers(self.db, self.d1)])
        self.assertIn(oid, [o["id"] for o in delivery.pending_offers(self.db, self.d2)])
        self.assertIn("delivery_order_declined", self._audit_actions())

    def test_declined_order_can_still_be_accepted_by_someone_else(self):
        oid = self._order()
        delivery.decline_order(self.db, oid, self.d1)
        fresh = delivery.accept_order(self.db, oid, self.d2)
        self.assertEqual(int(fresh["driver_id"]), int(self.d2))

    def test_closed_order_is_not_offered(self):
        oid = self._order()
        delivery.set_status(self.db, oid, "cancelled", "admin")
        self.assertNotIn(oid, [o["id"] for o in delivery.pending_offers(self.db, self.d1)])
        with self.assertRaises(ValueError):
            delivery.accept_order(self.db, oid, self.d1)

    # ---------------- assign mode ----------------
    def test_assign_mode_only_shows_the_assigned_driver(self):
        delivery.set_dispatch_mode(self.db, delivery.DISPATCH_ASSIGN, user="admin")
        oid = self._order()
        # الصيدلي بيسندها لمحمود (قبول باسم الصيدلية)
        delivery.accept_order(self.db, oid, self.d2, user="admin (إسناد)")
        self.assertNotIn(oid, [o["id"] for o in delivery.pending_offers(self.db, self.d1)])
        self.assertIn(oid, [o["id"] for o in delivery.my_open_orders(self.db, self.d2)])

    def test_assign_mode_new_order_is_invisible_until_assigned(self):
        delivery.set_dispatch_mode(self.db, delivery.DISPATCH_ASSIGN, user="admin")
        oid = self._order()
        self.assertNotIn(oid, [o["id"] for o in delivery.pending_offers(self.db, self.d1)])
        self.assertNotIn(oid, [o["id"] for o in delivery.pending_offers(self.db, self.d2)])

    def test_dispatch_mode_round_trip_and_audit(self):
        self.assertEqual(delivery.dispatch_mode(self.db), delivery.DISPATCH_BROADCAST)
        delivery.set_dispatch_mode(self.db, delivery.DISPATCH_ASSIGN, user="admin")
        self.assertEqual(delivery.dispatch_mode(self.db), delivery.DISPATCH_ASSIGN)
        self.assertIn("delivery_dispatch_mode", self._audit_actions())
        with self.assertRaises(ValueError):
            delivery.set_dispatch_mode(self.db, "nonsense")

    # ---------------- pickup still owns the money ----------------
    def test_pickup_after_accept_keeps_working_and_attribution_follows_pickup(self):
        oid = self._order(fee=10.0)
        delivery.accept_order(self.db, oid, self.d1)
        delivery.mark_prepared(self.db, oid, "admin")
        # سواق تاني استلمها بالكود في الصيدلية — الكاش بيتبع الاستلام زي الأول
        delivery.mark_picked(self.db, oid, self.d2)
        fresh = self._fresh(oid)
        self.assertEqual(fresh["status"], "out")
        self.assertEqual(int(fresh["driver_id"]), int(self.d2))
        delivery.deliver_order(self.db, oid, "admin")
        due2 = delivery.cash_due_for_driver(self.db, self.d2)
        self.assertAlmostEqual(due2["cash"], float(self._fresh(oid)["total"]), places=2)
        self.assertEqual(delivery.cash_due_for_driver(self.db, self.d1)["cash"], 0.0)


if __name__ == "__main__":
    unittest.main(verbosity=2)

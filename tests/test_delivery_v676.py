# -*- coding: utf-8 -*-
"""v6.76 — رقم التوفر اللي بيتعرض للعميل بيخصم الحجز.

القرار: الرقم يبقى «المتاح» (على الرف − محجوز دليفري)، ومفيش تغيير
لما ميكونش فيه أي حجز. الكود بس — مفيش أي نشر ولا اتصال بأي خدمة.
"""
import os
import sys
import tempfile
import unittest
from uuid import uuid4

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import delivery
from database import DB
from availability_bridge import mapping_candidates, inventory_preview


class AvailabilityReservationTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.db = DB(path=os.path.join(self.temp.name, "test.db"))
        self.addCleanup(self.db.conn.close)
        self.did = self.db.add_drug({
            "trade_en": "Synthetic test product", "trade_ar": "",
            "scientific": "Test", "company": "Test", "form": "Tablet",
            "strength": "10mg", "category": "Test", "strips_per_box": 2,
            "tablets_per_strip": 10, "buy_price": 10, "sell_price": 40,
            "min_stock": 0, "barcode": "4006381333931"})
        self.mid = str(uuid4())
        self.medicines = [{"id": self.mid, "isActive": True,
                           "barcodes": [{"barcode": "04006381333931"}]}]
        self.db.conn.execute(
            "INSERT INTO batches(drug_id,expiry,qty_units) VALUES(?,?,?)",
            (self.did, "", 45))
        self.db.conn.commit()

    def binding(self):
        c = mapping_candidates(self.db, self.medicines)[0]
        return {"externalProductId": str(self.did), "medicineId": self.mid,
                "status": "verified", "identityFingerprint": c["identityFingerprint"]}

    def qty(self):
        return inventory_preview(self.db, [self.binding()])["items"][0]["availableQuantity"]

    def reserve(self, units):
        oid = delivery.create_order(
            self.db, [{"drug_id": self.did, "qty_units": units, "qty_display": units / 20.0,
                       "unit_price": 40, "line_total": 40 * units}],
            entered_by="admin", delivery_fee=0, payment_mode="cod", when="2026-12-01")
        delivery.mark_prepared(self.db, oid, "نورهان")
        delivery.mark_picked(self.db, oid, delivery.add_driver(
            self.db, "سواق", code="123456", user="admin"))
        return oid

    # مفيش حجز = نفس الرقم اللي بيتعرض النهارده بالظبط
    def test_no_reservation_keeps_todays_number(self):
        self.assertEqual(self.db.available_stock(self.did), self.db.sellable_stock(self.did))
        self.assertEqual(self.qty(), 2)          # 45 وحدة → علبتين كاملين

    # فيه حجز = الرقم بيقل بالمحجوز
    def test_reservation_lowers_the_customer_number(self):
        self.reserve(30)                          # 45 − 30 = 15 وحدة → صفر علب كاملة
        self.assertEqual(self.db.available_stock(self.did), 15)
        self.assertEqual(self.qty(), 0)
        self.assertNotEqual(self.qty(), 2)        # اتغير فعلاً

    # الحجز لما يتفك، الرقم بيرجع زي ما كان
    def test_release_restores_the_number(self):
        oid = self.reserve(30)
        self.assertEqual(self.qty(), 0)
        delivery.release_order_reservations(self.db, oid, "refused", "admin")
        self.assertEqual(self.db.available_stock(self.did), 45)
        self.assertEqual(self.qty(), 2)

    # البيع عند التسليم بينزل المخزون مرة واحدة، والرقم بيعكس اللي على الرف
    def test_after_delivery_the_number_follows_real_stock(self):
        oid = self.reserve(40)
        delivery.deliver_order(self.db, oid, "admin")
        self.assertEqual(delivery.reserved_units(self.db, self.did), 0)
        self.assertEqual(self.db.sellable_stock(self.did), 5)
        self.assertEqual(self.qty(), 0)          # 5 وحدات = مش علبة كاملة

    # الحجز عمره ما بينزل للعميل رقم أعلى من اللي على الرف
    def test_never_above_on_hand(self):
        self.reserve(30)
        self.assertLessEqual(self.db.available_stock(self.did),
                             self.db.sellable_stock(self.did))
        self.assertGreaterEqual(self.db.available_stock(self.did), 0)


if __name__ == "__main__":
    unittest.main(verbosity=2)

# -*- coding: utf-8 -*-
"""v6.75 — حجز الكمية لحظة خروجها مع السواق.

الحجز مش حركة مخزون ومش بيع: البضاعة على الرف لحد الفاتورة، لكنها
بتخرج من «المتاح» للكاشير. أهم حاجة: مفيش حساب مرتين في أي اتجاه.
"""
import datetime
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import database
import delivery


def setup_db(stock_units=100):
    d = tempfile.mkdtemp(prefix="dlv675_")
    db = database.DB(path=os.path.join(d, "t.db"))
    db.conn.execute(
        "INSERT INTO drugs (trade_ar, trade_en, sell_price, strips_per_box,"
        " tablets_per_strip, min_stock) VALUES ('بانادول','Panadol',35,2,10,0)")
    db.conn.commit()
    drug_id = db.conn.execute("SELECT id FROM drugs WHERE trade_en='Panadol'").fetchone()["id"]
    db.conn.execute(
        "INSERT INTO batches (drug_id, batch_no, expiry, qty_units, buy_price_unit)"
        " VALUES (?,?,?,?,?)", (drug_id, "B1", "2027-12-31", stock_units, 20))
    db.conn.commit()
    return db, drug_id


def driver_of(db):
    existing = [d for d in delivery.list_drivers(db, active_only=False)
                if (d.get("code_hash") or "")]
    if existing:
        return existing[0]["id"]
    return delivery.add_driver(db, "محمد سيد", alias="أبو سيد", code="123456",
                               cash_float=200, user="admin")


def make_order(db, drug_id, boxes=1):
    oid = delivery.create_order(
        db, [{"drug_id": drug_id, "qty_units": boxes * 20, "qty_display": boxes,
              "unit_price": 35, "line_total": 35 * boxes}],
        customer_name="أم خالد", phone="01098765432", entered_by="هبة",
        delivery_fee=0, payment_mode="cod", when="2026-12-01")
    delivery.mark_prepared(db, oid, "نورهان")
    return oid


def stock_of(db, drug_id):
    return db.conn.execute(
        "SELECT COALESCE(SUM(qty_units),0) s FROM batches WHERE drug_id=?",
        (drug_id,)).fetchone()["s"]


def movements(db, kind=None):
    q = "SELECT COUNT(*) c FROM stock_movements"
    args = ()
    if kind:
        q += " WHERE kind=?"
        args = (kind,)
    return db.conn.execute(q, args).fetchone()["c"]


class TestReservation(unittest.TestCase):
    # 1 — الحجز مش حركة مخزون، والفاتورة بتحرك المخزون مرة واحدة
    def test_reservation_is_not_a_stock_movement(self):
        db, drug_id = setup_db()
        before = stock_of(db, drug_id)
        oid = make_order(db, drug_id, boxes=2)
        delivery.mark_picked(db, oid, driver_of(db))
        self.assertEqual(stock_of(db, drug_id), before)      # لسه على الرف
        self.assertEqual(movements(db), 0)                   # مفيش أي حركة مخزون
        self.assertEqual(delivery.reserved_units(db, drug_id), 40)
        delivery.deliver_order(db, oid, "هبة")
        self.assertEqual(stock_of(db, drug_id), before - 40)  # نزلت مرة واحدة
        self.assertEqual(movements(db, "sale"), 1)
        self.assertEqual(delivery.reserved_units(db, drug_id), 0)  # الحجز اتاكل مش اتضاف

    # 2 — المتاح = على الرف − محجوز، في كل مكان الكاشير بيشوف فيه المخزون
    def test_available_is_on_hand_minus_reserved(self):
        db, drug_id = setup_db(stock_units=100)
        oid = make_order(db, drug_id, boxes=2)
        delivery.mark_picked(db, oid, driver_of(db))
        d = db.get_drug(drug_id)
        self.assertEqual(d["stock_units_on_hand"], 100)
        self.assertEqual(d["reserved_units"], 40)
        self.assertEqual(d["stock_units"], 60)
        found = [x for x in db.search_drugs("Panadol", limit=10) if x["id"] == drug_id][0]
        self.assertEqual(found["stock_units"], 60)
        self.assertEqual(found["stock_units_on_hand"], 100)

    # 2ب — مؤشر نقص المخزون بيحسب المتاح مش اللي على الرف
    def test_low_stock_uses_available(self):
        db, drug_id = setup_db(stock_units=100)
        db.conn.execute("UPDATE drugs SET min_stock=1 WHERE id=?", (drug_id,))
        db.conn.commit()
        self.assertEqual([x["id"] for x in db.low_stock()], [])   # 100 وحدة > 20
        oid = make_order(db, drug_id, boxes=4)                    # 80 محجوزة
        delivery.mark_picked(db, oid, driver_of(db))
        self.assertIn(drug_id, [x["id"] for x in db.low_stock()])  # المتاح 20

    # 3 — البيع عند التسليم ميفشلش بسبب حجز الطلبية نفسها
    def test_delivery_sale_succeeds_though_reserved(self):
        db, drug_id = setup_db(stock_units=40)     # علبتين بس
        oid = make_order(db, drug_id, boxes=2)
        delivery.mark_picked(db, oid, driver_of(db))
        self.assertEqual(db.get_drug(drug_id)["stock_units"], 0)   # المتاح صفر
        res = delivery.deliver_order(db, oid, "هبة")              # ومع كده بيتم
        self.assertGreater(res["sale_id"], 0)
        self.assertEqual(stock_of(db, drug_id), 0)
        self.assertEqual(delivery.reserved_units(db, drug_id), 0)

    # 4 — المرتجع والإلغاء بيفكوا الحجز
    def test_refuse_and_cancel_release(self):
        db, drug_id = setup_db()
        oid = make_order(db, drug_id, boxes=2)
        delivery.mark_picked(db, oid, driver_of(db))
        self.assertEqual(delivery.reserved_units(db, drug_id), 40)
        delivery.refuse_order(db, oid, "هبة", reason="العميل رفض")
        self.assertEqual(delivery.reserved_units(db, drug_id), 0)

        oid2 = make_order(db, drug_id, boxes=1)
        delivery.mark_picked(db, oid2, driver_of(db))
        self.assertEqual(delivery.reserved_units(db, drug_id), 20)
        delivery.set_status(db, oid2, "cancelled", "هبة")
        self.assertEqual(delivery.reserved_units(db, drug_id), 0)
        self.assertEqual(db.get_drug(drug_id)["stock_units"], 100)

    # 5 — تحرير تلقائي بعد المدة المحددة + سطر في اللوج
    def test_auto_release_after_hours(self):
        db, drug_id = setup_db()
        db.set_setting("delivery_reserve_hours", "24")
        oid = make_order(db, drug_id, boxes=2)
        delivery.mark_picked(db, oid, driver_of(db))
        old = (datetime.datetime.now() - datetime.timedelta(hours=30)
               ).strftime("%Y-%m-%d %H:%M:%S")
        db.conn.execute("UPDATE delivery_reservations SET created_at=?", (old,))
        db.conn.commit()
        freed = delivery.auto_release_stale(db)
        self.assertEqual(freed, 1)
        self.assertEqual(delivery.reserved_units(db, drug_id), 0)
        row = db.conn.execute(
            "SELECT * FROM delivery_reservations WHERE order_id=?", (oid,)).fetchone()
        self.assertEqual(row["release_reason"], "auto")
        log = db.conn.execute(
            "SELECT COUNT(*) c FROM audit_log WHERE action='delivery_reserve_auto_release'"
        ).fetchone()["c"]
        self.assertEqual(log, 1)

    # 6 — الكاشير يقدر يبيع محجوز بقراره، والحجز بيتقصّر مش يفضل معلق
    def test_cashier_can_override_reserved_stock(self):
        db, drug_id = setup_db(stock_units=40)
        oid = make_order(db, drug_id, boxes=2)
        delivery.mark_picked(db, oid, driver_of(db))
        res = delivery.reservation_orders(db, drug_id)
        self.assertEqual(len(res), 1)
        self.assertTrue(res[0]["order_no"])
        sale_id, inv, total, change = db.create_sale_from_items(
            "هبة", [{"drug_id": drug_id, "unit": "box", "qty": 2}],
            payment_method="cash", source="pc")
        self.assertGreater(sale_id, 0)                      # البيع حصل
        self.assertEqual(stock_of(db, drug_id), 0)
        freed = delivery.reconcile_reservations(db, drug_id, "هبة")
        self.assertEqual(freed, 40)                         # الحجز اتقصّر على المتاح
        self.assertEqual(delivery.reserved_units(db, drug_id), 0)

    # 7 — استلامين على آخر علبة: التاني يفشل برسالة عادية
    def test_concurrent_pickup_of_last_box(self):
        db, drug_id = setup_db(stock_units=20)     # علبة واحدة
        o1 = make_order(db, drug_id, boxes=1)
        o2 = make_order(db, drug_id, boxes=1)
        did = driver_of(db)
        delivery.mark_picked(db, o1, did)
        with self.assertRaises(ValueError) as ctx:
            delivery.mark_picked(db, o2, did)
        self.assertIn("مش كفاية", str(ctx.exception))
        self.assertEqual(delivery.get_order(db, o2)["status"], "ready")  # مفيش استلام
        self.assertEqual(delivery.reserved_units(db, drug_id), 20)       # حجز واحد بس
        self.assertEqual(len(delivery._order_reservations(db, o2)), 0)


if __name__ == "__main__":
    unittest.main(verbosity=2)

# -*- coding: utf-8 -*-
"""v6.74 — الدليفري: ضمان إن الفلوس والمخزون مش بيتحسبوا مرتين.

كل اختبار هنا بيحرس حاجة واحدة بس: إن دوسة تانية على نفس الزرار
مبتعملش فلوس أو مخزون زيادة. ده أهم من أي فيتشر جديد.
"""
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import database
import delivery


def setup_db(stock_units=100):
    d = tempfile.mkdtemp(prefix="dlv674_")
    db = database.DB(path=os.path.join(d, "t.db"))
    db.conn.execute(
        "INSERT INTO drugs (trade_ar, trade_en, sell_price, strips_per_box,"
        " tablets_per_strip) VALUES ('بانادول','Panadol',35,2,10)")
    db.conn.commit()
    drug_id = db.conn.execute("SELECT id FROM drugs WHERE trade_en='Panadol'").fetchone()["id"]
    db.conn.execute(
        "INSERT INTO batches (drug_id, batch_no, expiry, qty_units, buy_price_unit)"
        " VALUES (?,?,?,?,?)", (drug_id, "B1", "2027-12-31", stock_units, 20))
    db.conn.commit()
    return db, drug_id


def driver_of(db, name="محمد سيد", alias="أبو سيد", code="123456", cash_float=200):
    existing = [d for d in delivery.list_drivers(db, active_only=False)
                if (d.get("code_hash") or "")]
    if existing:
        return existing[0]["id"]
    return delivery.add_driver(db, name, alias=alias, code=code,
                               cash_float=cash_float, user="admin")


def make_order(db, drug_id, qty=1, pay="cod", when="2026-12-01", prepare=True, pick=True):
    oid = delivery.create_order(
        db, [{"drug_id": drug_id, "qty_units": qty * 20, "qty_display": qty,
              "unit_price": 35, "line_total": 35 * qty}],
        customer_name="أم خالد", phone="01098765432", entered_by="هبة",
        delivery_fee=0, payment_mode=pay, when=when)
    if prepare:
        delivery.mark_prepared(db, oid, "نورهان")
    did = driver_of(db)
    if pick:
        delivery.mark_picked(db, oid, did)
    return oid, did


def stock_of(db, drug_id):
    return db.conn.execute(
        "SELECT COALESCE(SUM(qty_units),0) s FROM batches WHERE drug_id=?",
        (drug_id,)).fetchone()["s"]


def count(db, table, where="1=1", args=()):
    return db.conn.execute("SELECT COUNT(*) c FROM %s WHERE %s" % (table, where),
                           args).fetchone()["c"]


class TestNoDoubleCounting(unittest.TestCase):
    # 1 — دوسة "تم التسليم" مرتين = فاتورة واحدة ومخزون مرة واحدة
    def test_deliver_twice_makes_one_sale(self):
        db, drug_id = setup_db()
        oid, _d = make_order(db, drug_id, qty=2)
        before = stock_of(db, drug_id)
        first = delivery.deliver_order(db, oid, "هبة")
        self.assertGreater(first["sale_id"], 0)
        # v7.10: النداء التاني بيرجّع نفس الفاتورة (idempotent) بدل ما يرفع
        # استثناء — ده طلب صاحب البرنامج عشان جهازين مايعملوش فاتورتين.
        second = delivery.deliver_order(db, oid, "هبة")
        self.assertEqual(first["sale_id"], second["sale_id"])
        self.assertTrue(second.get("already"))
        self.assertEqual(count(db, "sales"), 1)
        self.assertEqual(count(db, "sale_items"), 1)
        self.assertEqual(stock_of(db, drug_id), before - 40)  # 2 علبة × 20 = 40 مرة واحدة

    # 2 — دوسة "تم التحضير" مرتين متأذيش ومبتغيرش أول واحد حضّر
    def test_prepare_twice_keeps_first_preparer(self):
        db, drug_id = setup_db()
        oid, _d = make_order(db, drug_id, prepare=False, pick=False)
        delivery.mark_prepared(db, oid, "نورهان")
        first = delivery.get_order(db, oid)
        second = delivery.mark_prepared(db, oid, "هبة")
        after = delivery.get_order(db, oid)
        self.assertEqual(after["prepared_by"], "نورهان")
        self.assertEqual(after["prepared_at"], first["prepared_at"])
        self.assertEqual(after["status"], "ready")
        self.assertTrue(second.get("already"))
        self.assertEqual(count(db, "delivery_orders", "prepared_by='هبة'"), 0)

    # 2ب — التحضير بعد الاستلام ميرجعش الطلبية لـ"جاهزة"
    def test_pickup_of_an_unprepared_order_is_refused(self):
        # v6.82: الاستلام لطلبية «جاهزة» بس. قبل كده كان بيقبل «جديد» و
        # «بيتحضّر» كمان، يعني السواق ياخد طلبية لسه بتتحضّر. دلوقتي
        # المحاولة بترجع خطأ والطلبية تفضل زي ما هي.
        db, drug_id = setup_db()
        oid, did = make_order(db, drug_id, prepare=False, pick=False)
        self.assertEqual(delivery.get_order(db, oid)["status"], "new")
        with self.assertRaises(ValueError):
            delivery.mark_picked(db, oid, did)
        o = delivery.get_order(db, oid)
        self.assertEqual(o["status"], "new")
        self.assertFalse(o["picked_at"])
        # وبعد التحضير بقت مسموحة
        delivery.mark_prepared(db, oid, "هبة")
        delivery.mark_picked(db, oid, did)
        self.assertEqual(delivery.get_order(db, oid)["status"], "out")

    # 3 — مرتجع بعد التسليم مرة واحدة بس
    def test_refuse_after_delivery_once(self):
        db, drug_id = setup_db()
        oid, _d = make_order(db, drug_id, qty=2)
        before = stock_of(db, drug_id)
        res = delivery.deliver_order(db, oid, "هبة")
        self.assertEqual(stock_of(db, drug_id), before - 40)
        delivery.refuse_order(db, oid, "هبة", reason="مرتجع")
        self.assertEqual(stock_of(db, drug_id), before)        # رجعت مرة واحدة
        self.assertEqual(count(db, "sale_returns"), 1)
        with self.assertRaises(ValueError):
            delivery.refuse_order(db, oid, "هبة", reason="تاني")
        self.assertEqual(count(db, "sale_returns"), 1)
        self.assertEqual(stock_of(db, drug_id), before)
        self.assertEqual(res["sale_id"], delivery.get_order(db, oid)["sale_id"])

    # 4 — الاستلام لوحده: مفيش فاتورة ولا فلوس ولا مخزون، بس السواق والوقت
    def test_pickup_alone_moves_no_money_and_no_stock(self):
        db, drug_id = setup_db()
        before = stock_of(db, drug_id)
        oid, did = make_order(db, drug_id, qty=2)
        o = delivery.get_order(db, oid)
        self.assertEqual(o["status"], "out")
        self.assertEqual(o["driver_id"], did)
        self.assertTrue(o["picked_at"])
        self.assertFalse(o["sale_id"])
        self.assertEqual(count(db, "sales"), 0)
        self.assertEqual(count(db, "sale_items"), 0)
        self.assertEqual(count(db, "delivery_cash"), 0)
        self.assertEqual(stock_of(db, drug_id), before)   # المخزون بينزل مع الفاتورة، مش مع الاستلام
        self.assertEqual(count(db, "delivery_pickup_log", "ok=1"), 1)
        self.assertEqual(delivery.cash_due_for_driver_shift(db, did, 1)["cash"], 0.0)

    # 5 — طلبية اتسلمت في وردية اتقفلت لازم تتسوى بعدين، مش تضيع
    def test_delivery_in_closed_shift_is_still_settled_later(self):
        db, drug_id = setup_db()
        a = db.open_shift("هبة", 0)
        sid_a = a["id"] if isinstance(a, dict) else a
        oid, did = make_order(db, drug_id, qty=2)
        delivery.deliver_order(db, oid, "هبة", shift_id=sid_a)
        db.close_shift(sid_a, counted_cash=70, actor="هبة")
        b = db.open_shift("هبة", 0)
        sid_b = b["id"] if isinstance(b, dict) else b
        self.assertNotEqual(sid_a, sid_b)
        res = delivery.settle_driver(db, did, sid_b, 270, "admin")   # 70 + عهدة 200
        self.assertAlmostEqual(res["due"], 70.0)                     # مش صفر
        self.assertAlmostEqual(res["expected"], 270.0)
        self.assertAlmostEqual(res["difference"], 0.0)
        # والطلبية بقت مسوّاة، فمش هتتحسب تاني في تسوية تانية
        self.assertEqual(delivery.get_order(db, oid)["settled_cash_id"], res["id"])
        nxt = db.open_shift("نورهان", 0) if not db.open_shift_for("نورهان") else None
        self.assertAlmostEqual(delivery.cash_due_for_driver_shift(db, did, sid_b)["cash"], 70.0)

    # 6 — حفظ نفس التسوية مرتين ميزودش المفروض ولا يكرر الصف
    def test_settle_twice_does_not_double_count(self):
        db, drug_id = setup_db()
        s = db.open_shift("هبة", 0)
        sid = s["id"] if isinstance(s, dict) else s
        oid, did = make_order(db, drug_id, qty=2)
        delivery.deliver_order(db, oid, "هبة", shift_id=sid)
        first = delivery.settle_driver(db, did, sid, 250, "admin")   # المفروض 270
        second = delivery.settle_driver(db, did, sid, 270, "admin")
        self.assertEqual(first["id"], second["id"])                  # صف واحد
        self.assertEqual(count(db, "delivery_cash"), 1)
        self.assertAlmostEqual(second["due"], 70.0)                  # مش 140
        self.assertAlmostEqual(second["expected"], 270.0)
        self.assertAlmostEqual(second["difference"], 0.0)
        row = db.conn.execute("SELECT * FROM delivery_cash").fetchone()
        self.assertAlmostEqual(row["collected_cash"], 70.0)
        self.assertAlmostEqual(row["difference"], 0.0)


if __name__ == "__main__":
    unittest.main(verbosity=2)

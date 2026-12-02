# -*- coding: utf-8 -*-
"""v6.73 — الدليفري (الدفعة هـ): الفاتورة عند التسليم، المرتجع، وتسوية السواق.

أهم حاجة هنا: البيع والمرتجع بيمشوا من نفس دوال الكاشير القديمة،
والفرق في التسوية بيتسجل مش بيتشطب.
"""
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import database
import delivery


def setup_db(stock_units=100):
    d = tempfile.mkdtemp(prefix="dlv673_")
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


def make_order(db, drug_id, qty=1, pay="cod", when="2026-12-01"):
    oid = delivery.create_order(
        db, [{"drug_id": drug_id, "qty_units": qty, "qty_display": qty,
              "unit_price": 35, "line_total": 35 * qty}],
        customer_name="أم خالد", phone="01098765432", entered_by="هبة",
        delivery_fee=0, payment_mode=pay, when=when)
    delivery.mark_prepared(db, oid, "نورهان")
    existing = [d for d in delivery.list_drivers(db, active_only=False)
                if (d.get("code_hash") or "")]
    did = existing[0]["id"] if existing else delivery.add_driver(
        db, "محمد سيد", alias="أبو سيد", code="123456",
        cash_float=200, user="admin")
    delivery.mark_picked(db, oid, did)
    return oid, did


def stock_of(db, drug_id):
    return db.conn.execute(
        "SELECT COALESCE(SUM(qty_units),0) s FROM batches WHERE drug_id=?",
        (drug_id,)).fetchone()["s"]


class TestDeliver(unittest.TestCase):
    def test_deliver_creates_a_real_sale(self):
        db, drug_id = setup_db()
        oid, _d = make_order(db, drug_id, qty=2)
        before = stock_of(db, drug_id)
        res = delivery.deliver_order(db, oid, "هبة", shift_id=None)
        self.assertGreater(res["sale_id"], 0)
        self.assertTrue(res["invoice_no"])
        self.assertAlmostEqual(res["total"], 70.0)
        # المخزون نقص من نفس مسار البيع القديم
        self.assertEqual(stock_of(db, drug_id), before - 40)  # 2 علبة × 20 قرص
        o = delivery.get_order(db, oid)
        self.assertEqual(o["status"], "delivered")
        self.assertEqual(o["sale_id"], res["sale_id"])
        self.assertTrue(o["delivered_at"])
        sale = db.conn.execute("SELECT * FROM sales WHERE id=?", (res["sale_id"],)).fetchone()
        self.assertEqual(sale["source"], "delivery")
        self.assertEqual(sale["cashier"], "هبة")

    def test_deliver_refused_if_not_out(self):
        db, drug_id = setup_db()
        oid = delivery.create_order(db, [{"drug_id": drug_id, "qty_units": 10,
                                          "qty_display": 1, "unit_price": 35,
                                          "line_total": 35}], entered_by="هبة")
        with self.assertRaises(ValueError):
            delivery.deliver_order(db, oid, "هبة")

    def test_deliver_twice_refused(self):
        """v7.10: النداء التاني مبقاش يرفع استثناء — بيرجّع نفس الفاتورة
        (idempotent) عشان جهازين مايعملوش فاتورتين. المضمون اللي الاختبار
        ده موجود عشانه (فاتورة واحدة) لسه متأكد منه هنا وفي v7.10."""
        db, drug_id = setup_db()
        oid, _d = make_order(db, drug_id)
        first = delivery.deliver_order(db, oid, "هبة")
        second = delivery.deliver_order(db, oid, "هبة")
        self.assertEqual(first["sale_id"], second["sale_id"])
        self.assertEqual(db.conn.execute(
            "SELECT COUNT(*) c FROM sales WHERE source='delivery'").fetchone()["c"], 1)

    def test_order_without_drug_cannot_be_sold(self):
        db, drug_id = setup_db()
        oid = delivery.create_order(db, [{"drug_id": None, "free_text": "حاجة",
                                          "qty_units": 1, "line_total": 10}],
                                    entered_by="هبة")
        delivery.mark_prepared(db, oid, "نورهان")
        did = delivery.add_driver(db, "سواق", code="123456")
        delivery.mark_picked(db, oid, did)
        with self.assertRaises(ValueError):
            delivery.deliver_order(db, oid, "هبة")


class TestRefuse(unittest.TestCase):
    def test_refuse_before_delivery_touches_no_stock(self):
        db, drug_id = setup_db()
        oid, _d = make_order(db, drug_id, qty=3)
        before = stock_of(db, drug_id)
        res = delivery.refuse_order(db, oid, "هبة", reason="العميل رفض")
        self.assertEqual(stock_of(db, drug_id), before)   # مفيش فاتورة = مفيش حركة
        self.assertEqual(delivery.get_order(db, oid)["status"], "refused")
        self.assertIn("مفيش فاتورة", res["note"])

    def test_refuse_after_delivery_returns_through_sale_return(self):
        db, drug_id = setup_db()
        oid, _d = make_order(db, drug_id, qty=2)
        before = stock_of(db, drug_id)
        res = delivery.deliver_order(db, oid, "هبة")
        after_sale = stock_of(db, drug_id)
        self.assertEqual(after_sale, before - 40)
        out = delivery.refuse_order(db, oid, "هبة", reason="مرتجع")
        self.assertEqual(stock_of(db, drug_id), before)     # البضاعة رجعت
        rows = db.conn.execute("SELECT * FROM sale_returns").fetchall()
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["sale_id"], res["sale_id"])
        self.assertAlmostEqual(rows[0]["total_refunded"], 70.0)
        self.assertEqual(delivery.get_order(db, oid)["status"], "refused")

    def test_refuse_twice_refused(self):
        db, drug_id = setup_db()
        oid, _d = make_order(db, drug_id)
        delivery.refuse_order(db, oid, "هبة")
        with self.assertRaises(ValueError):
            delivery.refuse_order(db, oid, "هبة")


class TestSettlement(unittest.TestCase):
    def test_difference_is_recorded_not_written_off(self):
        db, drug_id = setup_db()
        shift = db.open_shift("هبة", 0)
        sid = shift["id"] if isinstance(shift, dict) else shift
        oid, did = make_order(db, drug_id, qty=2)
        delivery.deliver_order(db, oid, "هبة", shift_id=sid)
        res = delivery.settle_driver(db, did, sid, 250, "admin")  # المفروض 270
        self.assertAlmostEqual(res["due"], 70.0)
        self.assertAlmostEqual(res["float"], 200.0)
        self.assertAlmostEqual(res["expected"], 270.0)
        self.assertAlmostEqual(res["difference"], -20.0)   # ناقص 20
        row = db.conn.execute("SELECT * FROM delivery_cash").fetchone()
        self.assertAlmostEqual(row["difference"], -20.0)
        # مفيش أي حركة فلوس اتعدلت لوحدها: الفاتورة زي ما هي
        sale = db.conn.execute("SELECT total FROM sales").fetchone()
        self.assertAlmostEqual(sale["total"], 70.0)

    def test_no_shift_refused(self):
        db, drug_id = setup_db()
        _oid, did = make_order(db, drug_id)
        with self.assertRaises(ValueError):
            delivery.settle_driver(db, did, None, 100, "admin")

    def test_settlement_counts_only_delivered_cod(self):
        db, drug_id = setup_db()
        shift = db.open_shift("هبة", 0)
        sid = shift["id"] if isinstance(shift, dict) else shift
        o1, did = make_order(db, drug_id, qty=1)
        o2, _ = make_order(db, drug_id, qty=1)
        delivery.deliver_order(db, o1, "هبة", shift_id=sid)
        # o2 لسه مع السواق → مش محسوبة
        res = delivery.settle_driver(db, did, sid, 235, "admin")
        self.assertAlmostEqual(res["due"], 35.0)
        self.assertEqual(res["orders"], 1)
        self.assertAlmostEqual(res["expected"], 235.0)
        self.assertAlmostEqual(res["difference"], 0.0)


if __name__ == "__main__":
    unittest.main(verbosity=2)

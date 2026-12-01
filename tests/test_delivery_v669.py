# -*- coding: utf-8 -*-
"""v6.69 — الدليفري: الجداول والسواقين والطلبات (الدفعة أ).

الاختبارات دي بتتأكد من حاجتين مهمين:
  1) الجداول الجديدة بتتعمل على قاعدة جديدة وعلى قاعدة قديمة فيها داتا،
     والداتا القديمة مبتتلمسش.
  2) كود السواق فريد، ولما يتغير القديم بيقف على طول.
"""
import os
import sqlite3
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import database
import delivery


def fresh_db():
    d = tempfile.mkdtemp(prefix="dlv_")
    return database.DB(path=os.path.join(d, "t.db"))


class TestTables(unittest.TestCase):
    def test_tables_exist(self):
        db = fresh_db()
        names = {r[0] for r in db.conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table'").fetchall()}
        for t in ("delivery_drivers", "delivery_orders", "delivery_order_items",
                  "delivery_cash", "delivery_pickup_log"):
            self.assertIn(t, names)

    def test_old_data_survives(self):
        d = tempfile.mkdtemp(prefix="dlv_old_")
        path = os.path.join(d, "t.db")
        db = database.DB(path=path)
        db.conn.execute("INSERT INTO drugs (trade_ar, trade_en, sell_price) VALUES ('باراسيتامول','Paracetamol',5)")
        db.conn.commit()
        did = db.conn.execute("SELECT id FROM drugs WHERE trade_en='Paracetamol'").fetchone()["id"]
        before = db.conn.execute("SELECT COUNT(*) c FROM drugs").fetchone()["c"]
        db.close()
        db2 = database.DB(path=path)   # إعادة فتح = نفس الميجريشن بتشتغل تاني
        after = db2.conn.execute("SELECT COUNT(*) c FROM drugs").fetchone()["c"]
        self.assertEqual(before, after)
        row = db2.conn.execute("SELECT trade_ar FROM drugs WHERE id=?", (did,)).fetchone()
        self.assertEqual(row["trade_ar"], "باراسيتامول")
        self.assertIn("delivery_orders", {r[0] for r in db2.conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table'")})


class TestDrivers(unittest.TestCase):
    def test_add_and_code_unique(self):
        db = fresh_db()
        a = delivery.add_driver(db, "محمد سيد", alias="أبو سيد", phone="0100",
                                cash_float=200, code="123456", user="admin")
        self.assertTrue(a)
        with self.assertRaises(ValueError):
            delivery.add_driver(db, "تاني", code="123456")
        d = delivery.get_driver(db, a)
        self.assertEqual(d["alias"], "أبو سيد")
        self.assertEqual(delivery.display_name(d), "أبو سيد")

    def test_display_falls_back_to_full_name(self):
        db = fresh_db()
        i = delivery.add_driver(db, "حسن علي", code="222222")
        self.assertEqual(delivery.display_name(delivery.get_driver(db, i)), "حسن علي")

    def test_change_code_old_stops(self):
        db = fresh_db()
        i = delivery.add_driver(db, "سامي", code="111111", user="admin")
        self.assertIsNotNone(delivery.driver_by_code(db, "111111"))
        delivery.set_driver_code(db, i, "999999", user="admin")
        self.assertIsNone(delivery.driver_by_code(db, "111111"))
        self.assertIsNotNone(delivery.driver_by_code(db, "999999"))

    def test_generated_code_is_free(self):
        db = fresh_db()
        seen = set()
        for n in range(5):
            i, c = delivery.add_driver_with_code(db, "سواق %d" % n)
            self.assertTrue(c.isdigit())
            self.assertEqual(len(c), 6)
            self.assertNotIn(c, seen)
            seen.add(c)

    def test_inactive_driver_cannot_pickup(self):
        db = fresh_db()
        i = delivery.add_driver(db, "سواق", code="555555", user="admin")
        delivery.set_driver_active(db, i, False, user="admin")
        self.assertIsNone(delivery.driver_by_code(db, "555555"))


class TestOrders(unittest.TestCase):
    def test_order_number_sequence(self):
        db = fresh_db()
        items = [{"drug_id": 1, "qty_units": 10, "unit_price": 5, "line_total": 50}]
        a = delivery.create_order(db, items, customer_name="عميل", delivery_fee=10,
                                  entered_by="admin", when="2026-12-01")
        b = delivery.create_order(db, items, customer_name="عميل 2", delivery_fee=10,
                                  entered_by="admin", when="2026-12-01")
        oa, ob = delivery.get_order(db, a), delivery.get_order(db, b)
        self.assertTrue(oa["order_no"].startswith("DLV-20261201-"))
        self.assertEqual(oa["order_no"].rsplit("-", 1)[1], "0001")
        self.assertEqual(ob["order_no"].rsplit("-", 1)[1], "0002")
        self.assertAlmostEqual(oa["total"], 60.0)   # 50 + رسوم 10
        self.assertEqual(oa["status"], "new")

    def test_order_does_not_touch_stock(self):
        db = fresh_db()
        db.conn.execute("INSERT INTO drugs (trade_ar, trade_en, sell_price, strips_per_box,"
                        " tablets_per_strip) VALUES ('دوا','Drug',5,2,10)")
        db.conn.commit()
        did = db.conn.execute("SELECT id FROM drugs WHERE trade_en='Drug'").fetchone()["id"]
        delivery.create_order(db, [{"drug_id": did, "qty_units": 10,
                                    "unit_price": 5, "line_total": 50}],
                              entered_by="admin")
        batches = db.conn.execute("SELECT COUNT(*) c FROM batches WHERE drug_id=?",
                                  (did,)).fetchone()["c"]
        self.assertEqual(batches, 0)   # مفيش دفعة اتفتحت: المخزون بيتحرك وقت الاستلام بس
        moves = db.conn.execute("SELECT COUNT(*) c FROM stock_movements").fetchone()["c"]
        self.assertEqual(moves, 0)

    def test_zero_fee_adds_nothing_anywhere(self):
        db = fresh_db()
        o = delivery.create_order(db, [{"drug_id": 1, "line_total": 40}],
                                  entered_by="admin", delivery_fee=0)
        oo = delivery.get_order(db, o)
        self.assertEqual(oo["delivery_fee"], 0)
        self.assertAlmostEqual(oo["total"], 40.0)          # السعر بس
        self.assertEqual(delivery.fee_line(oo), 0)         # مفيش سطر رسوم
        self.assertAlmostEqual(delivery.cash_due_for_driver(db, 0)["cash"], 0.0)

    def test_default_fee_setting_is_zero(self):
        db = fresh_db()
        self.assertEqual(delivery.default_fee(db), 0.0)

    def test_prepared_requires_user(self):
        db = fresh_db()
        o = delivery.create_order(db, [{"drug_id": 1, "line_total": 5}], entered_by="admin")
        with self.assertRaises(ValueError):
            delivery.mark_prepared(db, o, "")
        delivery.mark_prepared(db, o, "نورهان")
        oo = delivery.get_order(db, o)
        self.assertEqual(oo["prepared_by"], "نورهان")
        self.assertTrue(oo["prepared_at"])
        self.assertEqual(oo["status"], "ready")

    def test_pickup_records_driver_and_time(self):
        db = fresh_db()
        i = delivery.add_driver(db, "سواق", alias="أبو حمزة", code="444444")
        o = delivery.create_order(db, [{"drug_id": 1, "line_total": 5}], entered_by="admin")
        delivery.mark_prepared(db, o, "نورهان")
        delivery.mark_picked(db, o, i, ip="192.168.137.5")
        oo = delivery.get_order(db, o)
        self.assertEqual(oo["driver_id"], i)
        self.assertTrue(oo["picked_at"])
        self.assertEqual(oo["status"], "out")
        log = db.conn.execute("SELECT * FROM delivery_pickup_log").fetchall()
        self.assertEqual(len(log), 1)
        self.assertEqual(log[0]["ok"], 1)

    def test_cash_due_counts_cod_delivered_only(self):
        db = fresh_db()
        i = delivery.add_driver(db, "سواق", code="777777")
        o1 = delivery.create_order(db, [{"drug_id": 1, "line_total": 100}],
                                   delivery_fee=10, entered_by="admin")
        db.conn.execute("UPDATE delivery_orders SET status='delivered', driver_id=?"
                        " WHERE id=?", (i, o1))
        o2 = delivery.create_order(db, [{"drug_id": 1, "line_total": 50}],
                                   delivery_fee=10, entered_by="admin")
        db.conn.execute("UPDATE delivery_orders SET status='out', driver_id=? WHERE id=?",
                        (i, o2))
        db.conn.commit()
        due = delivery.cash_due_for_driver(db, i)
        self.assertAlmostEqual(due["cash"], 110.0)
        self.assertEqual(due["orders"], 1)


if __name__ == "__main__":
    unittest.main(verbosity=2)

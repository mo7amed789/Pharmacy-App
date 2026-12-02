# -*- coding: utf-8 -*-
"""v7.01 — الدليفري: «مدفوع مقدماً» مش كاش، ورسوم التوصيل بند مسجّل.

حالتين كانوا بيوجعوا الدرج:
  1) طلبية «مدفوعة مقدماً» كانت بتتسجل فاتورة كاش، فالدرج يطلع ناقص
     بقيمة الطلبية كلها في التقفيلة.
  2) رسوم التوصيل كانت بتتحصّل من العميل وبتظهر على الإيصال، بس مش
     بتوصل للفاتورة ولا للتقارير، فالدرج يطلع زيادة بقيمة الرسوم.

القاعدة اللي بيتأكد منها الملف: التقفيلة لازم تطابق اللي السواق حصّله،
وإجمالي العميل مايتغيّرش بالقرش، والرسوم سطر لوحدها مش مدغدغة في سعر صنف.

Run: python3 tests/test_delivery_v701.py
"""
import os
import shutil
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import delivery
from database import DB

SRC = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FEE = 15.0


class DeliveryMoneyTests(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="dlv701_")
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
        self.driver = delivery.add_driver(self.db, "سواق", code="123456", user="admin")
        self.shift = self.db.open_shift("admin", 0)
        self.shift_id = self.shift["id"] if isinstance(self.shift, dict) else self.shift

    # ---------------- helpers ----------------
    def _order(self, fee=FEE, mode="cod", qty=1.0):
        oid = delivery.create_order(
            self.db, [{"drug_id": self.did, "qty_units": int(qty * 20),
                       "qty_display": qty, "unit_price": 40,
                       "line_total": 40 * qty}],
            customer_name="عميل", phone="0100", address="شارع",
            entered_by="admin", delivery_fee=fee, payment_mode=mode,
            when="2026-12-01")
        delivery.mark_prepared(self.db, oid, "admin")
        delivery.mark_picked(self.db, oid, self.driver)
        return oid

    def _deliver(self, oid):
        return delivery.deliver_order(self.db, oid, "admin", shift_id=self.shift_id)

    def _sale(self, sale_id):
        return self.db.get_sale(sale_id)

    # ---------------- 1) cash on delivery with a fee ----------------
    def test_cash_delivery_with_fee_agrees_with_the_drawer(self):
        oid = self._order(fee=FEE, mode="cod")
        order = delivery.get_order(self.db, oid)
        self.assertEqual(55.0, float(order["total"]))          # 40 + 15
        res = self._deliver(oid)
        sale = self._sale(res["sale_id"])
        self.assertEqual(55.0, float(sale["total"]))           # الفاتورة = اللي اتدفع
        self.assertEqual("cash", sale["payment_method"])
        self.assertEqual(15.0, float(sale["delivery_fee"]))    # بند باسمه
        self.assertEqual(40.0, float(sale["subtotal"]))        # مش مدغدغ في الأصناف
        summ = self.db.shift_summary(self.shift_id)
        due = delivery.cash_due_for_driver_shift(self.db, self.driver, self.shift_id)
        self.assertEqual(55.0, due["cash"])                    # اللي السواق حصّله
        self.assertEqual(55.0, summ["expected_cash"])          # اللي الدرج لازم يكون فيه
        closed = self.db.close_shift(self.shift_id, counted_cash=55.0, actor="admin")
        self.assertEqual(0.0, closed["difference"])            # تقفيلة نضيفة

    # ---------------- 2) prepaid with a fee ----------------
    def test_prepaid_delivery_never_touches_the_drawer(self):
        oid = self._order(fee=FEE, mode="prepaid")
        res = self._deliver(oid)
        sale = self._sale(res["sale_id"])
        self.assertEqual(55.0, float(sale["total"]))
        self.assertEqual("prepaid", sale["payment_method"])     # مش كاش
        self.assertEqual(15.0, float(sale["delivery_fee"]))
        summ = self.db.shift_summary(self.shift_id)
        due = delivery.cash_due_for_driver_shift(self.db, self.driver, self.shift_id)
        self.assertEqual(0.0, due["cash"])                      # السواق بيحصّل صفر
        # v7.03: الفلوس بقت تتسجل وقت ما تتقبض (وقت الطلبية) كإيصال،
        # فالمتوقع 55 مش صفر — والتسليم نفسه مش بيزوّدها تاني.
        self.assertEqual(55.0, summ["expected_cash"])
        self.assertEqual(55.0, summ["prepaid_total"])           # ظاهرة لوحدها
        closed = self.db.close_shift(self.shift_id, counted_cash=55.0, actor="admin")
        self.assertEqual(0.0, closed["difference"])
        row = self.db.conn.execute(
            "SELECT prepaid_total FROM shifts WHERE id=?", (self.shift_id,)).fetchone()
        self.assertEqual(55.0, float(row["prepaid_total"]))     # محفوظة على التقفيلة

    # ---------------- 3) a zero-fee cash delivery is unchanged ----------------
    def test_zero_fee_cash_delivery_is_unchanged(self):
        oid = self._order(fee=0.0, mode="cod")
        res = self._deliver(oid)
        sale = self._sale(res["sale_id"])
        self.assertEqual(40.0, float(sale["total"]))
        self.assertEqual(0.0, float(sale["delivery_fee"]))
        self.assertEqual("cash", sale["payment_method"])
        summ = self.db.shift_summary(self.shift_id)
        due = delivery.cash_due_for_driver_shift(self.db, self.driver, self.shift_id)
        self.assertEqual(40.0, due["cash"])
        self.assertEqual(40.0, summ["expected_cash"])

    # ---------------- 4) the customer's total never moves ----------------
    def test_the_quoted_total_is_the_charged_total(self):
        for mode in ("cod", "prepaid"):
            oid = self._order(fee=FEE, mode=mode)
            quoted = float(delivery.get_order(self.db, oid)["total"])
            res = self._deliver(oid)
            self.assertEqual(quoted, float(self._sale(res["sale_id"])["total"]),
                             "العميل اتدفع غير اللي اتقاله في الطلبية (%s)" % mode)

    # ---------------- 5) prepaid + fee is one transaction ----------------
    def test_a_failed_delivery_writes_nothing(self):
        oid = self._order(fee=FEE, mode="prepaid")
        before = self.db.conn.execute("SELECT COUNT(*) c FROM sales").fetchone()["c"]
        # صفّر المخزون: البيع هيفشل قبل ما يتكتب أي حاجة
        self.db.conn.execute("UPDATE batches SET qty_units=0 WHERE drug_id=?", (self.did,))
        self.db.conn.commit()
        with self.assertRaises(ValueError):
            self._deliver(oid)
        after = self.db.conn.execute("SELECT COUNT(*) c FROM sales").fetchone()["c"]
        self.assertEqual(before, after)                       # مفيش فاتورة ناقصة
        self.assertEqual("out", delivery.get_order(self.db, oid)["status"])  # لسه مع السواق
        summ = self.db.shift_summary(self.shift_id)
        # الإيصال اللي اتقبض وقت الطلبية لسه في الدرج (مفيش فاتورة اتعملت)
        self.assertEqual(55.0, summ["expected_cash"])
        self.assertEqual(0.0, summ["prepaid_total"])

    # ---------------- 6) an edit keeps the fee ----------------
    def test_editing_a_delivery_invoice_keeps_the_fee(self):
        oid = self._order(fee=FEE, mode="cod")
        res = self._deliver(oid)
        sale = self._sale(res["sale_id"])
        items = [{"drug": self.db.get_drug(self.did), "pack_level": "box",
                  "qty_display": 1.0, "unit_price": 40}]
        out = self.db.edit_sale(sale["id"], "admin", items, discount=0.0,
                                payment_method="cash", paid=55.0)
        self.assertEqual(55.0, out["new_total"])
        self.assertEqual(15.0, float(self._sale(sale["id"])["delivery_fee"]))

    # ---------------- 7) the day report names both ----------------
    def test_daily_report_shows_prepaid_and_the_fees(self):
        self._deliver(self._order(fee=FEE, mode="prepaid"))
        rep = self.db.report_daily()
        self.assertEqual(55.0, float(rep["prepaid"]))
        self.assertEqual(15.0, float(rep["delivery_fees"]))
        self.assertEqual(55.0, float(rep["total"]))            # الإجمالي شامل الرسوم
        self.assertEqual(0.0, float(rep["cash"]))              # ولا قرش كاش


if __name__ == "__main__":
    unittest.main(verbosity=2)

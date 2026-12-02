# -*- coding: utf-8 -*-
"""v7.03 — الفلوس اللي بتدخل الدرج من غير فاتورة بيع.

حالتين كانوا بيخلّوا التقفيلة تختلف عن اللي في الدرج الحقيقي:
  1) عميل بيدفع على حسابه (كاش) — الفلوس بتدخل الدرج، والوردية مكانتش
     بتشوفها، فالتقفيلة تطلع ناقصة بقيمة الدفعة.
  2) طلبية دليفري «مدفوعة مقدماً» — الفلوس بتتقبض وقت الطلب، وكانت
     بتتسجل بس وقت التسليم كـ«prepaid» من غير أي أثر على الدرج، فوردية
     القبض تطلع ناقصة، ووردية التسليم تطلع صح بالغلط.

القاعدة اللي الملف بيتأكد منها (كل حالة: العميل دفع كام، الدرج المفروض
فيه كام، التقفيلة قالت كام، والفرق 0.00):
  كاش بيع / بيع آجل + دفعة كاش / بيع آجل + دفعة كارت /
  طلبية مقدمة ثم تسليم / طلبية مقدمة ثم إلغاء / دليفري كاش برسوم صفر (الضابط).

Run: python3 tests/test_shift_money_v703.py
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


class ShiftMoneyTests(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="sm703_")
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
        self.shift_id = self._open_shift()
        self.cust_id = self.db.add_customer("عميل آجل", "0100", 0)

    # ---------------- helpers ----------------
    def _open_shift(self, who="admin"):
        sh = self.db.open_shift(who, 0)
        return sh["id"] if isinstance(sh, dict) else sh

    def _balance(self):
        return float(self.db.conn.execute(
            "SELECT balance FROM customers WHERE id=?", (self.cust_id,)).fetchone()["balance"])

    def _close(self, shift_id, counted):
        return self.db.close_shift(shift_id, counted_cash=counted, actor="admin")

    def _cash_sale(self, total=40.0, shift_id=None):
        sid, inv, tot, change = self.db.create_sale(
            "admin",
            [{"drug": self.db.get_drug(self.did), "pack_level": "box",
              "qty_display": 1.0, "unit_price": 40}],
            payment_method="cash", paid=total,
            shift_id=shift_id or self.shift_id)
        return sid

    def _credit_sale(self, total=100.0, shift_id=None):
        sid, inv, tot, change = self.db.create_sale(
            "admin",
            [{"drug": self.db.get_drug(self.did), "pack_level": "box",
              "qty_display": 3.0, "unit_price": 40}],
            payment_method="credit", customer_id=self.cust_id, paid=0,
            shift_id=shift_id or self.shift_id)
        return sid

    def _prepaid_order(self, fee=0.0, shift_id=None):
        oid = delivery.create_order(
            self.db, [{"drug_id": self.did, "qty_units": 20,
                       "qty_display": 1.0, "unit_price": 40,
                       "line_total": 40}],
            customer_name="عميل", phone="0100", address="شارع",
            entered_by="admin", delivery_fee=fee, payment_mode="prepaid",
            when="2026-12-01", shift_id=shift_id if shift_id is not None else self.shift_id)
        delivery.mark_prepared(self.db, oid, "admin")
        delivery.mark_picked(self.db, oid, self.driver)
        return oid

    def _cod_order(self, fee=0.0, shift_id=None):
        oid = delivery.create_order(
            self.db, [{"drug_id": self.did, "qty_units": 20,
                       "qty_display": 1.0, "unit_price": 40,
                       "line_total": 40}],
            customer_name="عميل", phone="0100", address="شارع",
            entered_by="admin", delivery_fee=fee, payment_mode="cod",
            when="2026-12-01", shift_id=shift_id if shift_id is not None else self.shift_id)
        delivery.mark_prepared(self.db, oid, "admin")
        delivery.mark_picked(self.db, oid, self.driver)
        return oid

    def _diff_zero(self, shift_id, counted, what):
        """التقفيلة لازم تقول نفس اللي عدّدناه — الفرق صفر بالقرش."""
        closed = self._close(shift_id, counted)
        self.assertEqual(0.0, float(closed["difference"]),
                         "%s: التقفيلة قالت متوقع %.2f والعدّ %.2f"
                         % (what, float(closed["expected_cash"]), counted))
        self.assertEqual(round(counted, 2), round(float(closed["expected_cash"]), 2),
                         "%s: المتوقع مش اللي المفروض في الدرج" % what)
        return closed

    # ---------------- 1) كاش بيع ----------------
    def test_1_cash_sale(self):
        self._cash_sale(40.0)
        summ = self.db.shift_summary(self.shift_id)
        self.assertEqual(40.0, summ["expected_cash"])
        self._diff_zero(self.shift_id, 40.0, "كاش بيع")

    # ---------------- 2) بيع آجل ثم دفعة كاش ----------------
    def test_2_credit_sale_then_cash_payment(self):
        self._credit_sale(120.0)
        self.assertEqual(0.0, self.db.shift_summary(self.shift_id)["expected_cash"])
        self.db.customer_pay(self.cust_id, 120.0, "admin",
                             shift_id=self.shift_id, method="cash")
        summ = self.db.shift_summary(self.shift_id)
        self.assertEqual(120.0, summ["payments_cash"])
        self.assertEqual(0.0, summ["payments_other"])
        self.assertEqual(120.0, summ["expected_cash"])   # الفلوس في الدرج
        self.assertEqual(0.0, self._balance())
        self._diff_zero(self.shift_id, 120.0, "بيع آجل + دفعة كاش")

    # ---------------- 3) بيع آجل ثم دفعة كارت ----------------
    def test_3_credit_sale_then_card_payment(self):
        self._credit_sale(120.0)
        self.db.customer_pay(self.cust_id, 120.0, "admin",
                             shift_id=self.shift_id, method="card")
        summ = self.db.shift_summary(self.shift_id)
        self.assertEqual(0.0, summ["payments_cash"])
        self.assertEqual(120.0, summ["payments_other"])
        self.assertEqual(0.0, summ["expected_cash"])     # الدرج مايتغيّرش
        self.assertEqual(0.0, self._balance())
        self._diff_zero(self.shift_id, 0.0, "بيع آجل + دفعة كارت")

    # ---------------- 4) طلبية مقدمة ثم تسليم ----------------
    def test_4_prepaid_order_then_delivery(self):
        oid = self._prepaid_order()
        summ = self.db.shift_summary(self.shift_id)
        self.assertEqual(40.0, summ["prepaid_in"])       # الفلوس اتقبضت هنا
        self.assertEqual(40.0, summ["expected_cash"])
        res = delivery.deliver_order(self.db, oid, "admin", shift_id=self.shift_id)
        summ = self.db.shift_summary(self.shift_id)
        self.assertEqual(40.0, summ["prepaid_in"])       # الإيصال مرة واحدة
        self.assertEqual(40.0, summ["expected_cash"])    # مش مضاعفة
        self.assertEqual(40.0, summ["prepaid_total"])    # الإيراد مرة واحدة
        self._diff_zero(self.shift_id, 40.0, "طلبية مقدمة + تسليم")

    # ---------------- 5) طلبية مقدمة ثم إلغاء ----------------
    def test_5_prepaid_order_then_cancel(self):
        oid = self._prepaid_order()
        delivery.refuse_order(self.db, oid, "admin", shift_id=self.shift_id,
                              reason="العميل لغى")
        summ = self.db.shift_summary(self.shift_id)
        self.assertEqual(40.0, summ["prepaid_in"])
        self.assertEqual(40.0, summ["prepaid_refund"])
        self.assertEqual(0.0, summ["expected_cash"])     # رجعت الفلوس، الدرج زي ما كان
        self._diff_zero(self.shift_id, 0.0, "طلبية مقدمة + إلغاء")

    def test_5b_the_refund_lands_in_the_cancelling_shift(self):
        oid = self._prepaid_order()                      # الفلوس في الوردية الأولى
        self.db.close_shift(self.shift_id, counted_cash=40.0, actor="admin")
        second = self._open_shift()
        self._cash_sale(40.0, shift_id=second)           # فيه كاش في الوردية التانية
        self._cash_sale(40.0, shift_id=second)
        delivery.refuse_order(self.db, oid, "admin", shift_id=second, reason="لغى")
        self.assertEqual(40.0, self.db.shift_summary(self.shift_id)["expected_cash"])
        s2 = self.db.shift_summary(second)
        self.assertEqual(40.0, s2["prepaid_refund"])
        self.assertEqual(40.0, s2["expected_cash"])      # 80 داخل - 40 استرداد
        self._diff_zero(second, 40.0, "الإلغاء في وردية تانية")

    # ---------------- 6) الضابط: دليفري كاش برسوم صفر ----------------
    def test_6_zero_fee_cash_delivery_is_unchanged(self):
        oid = self._cod_order(fee=0.0)
        res = delivery.deliver_order(self.db, oid, "admin", shift_id=self.shift_id)
        sale = self.db.get_sale(res["sale_id"])
        self.assertEqual("cash", sale["payment_method"])
        self.assertEqual(0.0, float(sale["delivery_fee"]))
        summ = self.db.shift_summary(self.shift_id)
        self.assertEqual(0.0, summ["prepaid_in"])
        self.assertEqual(0.0, summ["payments_cash"])
        self.assertEqual(40.0, summ["expected_cash"])
        self._diff_zero(self.shift_id, 40.0, "دليفري كاش برسوم صفر")

    # ---------------- تفاصيل تخص السجل ----------------
    def test_old_payment_rows_with_no_method_count_as_cash(self):
        """صفوف قديمة (قبل v7.03) من غير طريقة دفع = كاش، زي ما كانت."""
        self.db.conn.execute(
            "INSERT INTO customer_payments (customer_id, amount, user, created_at,"
            " branch_id, shift_id) VALUES (?,?,?,?,?,?)",
            (self.cust_id, 70.0, "admin", "2026-12-01 10:00:00", None, self.shift_id))
        self.db.conn.commit()
        summ = self.db.shift_summary(self.shift_id)
        self.assertEqual(70.0, summ["payments_cash"])
        self.assertEqual(70.0, summ["expected_cash"])

    def test_an_old_prepaid_order_delivered_after_the_upgrade_is_unchanged(self):
        """طلبية مقدمة اتكتبت قبل التحديث (مفيش إيصال) — التسليم بيسجل
        الفاتورة «مدفوع مقدماً» من غير أي أثر على الدرج، زي v7.01."""
        oid = self._prepaid_order()
        self.db.conn.execute("DELETE FROM prepaid_receipts WHERE order_id=?", (oid,))
        self.db.conn.commit()
        delivery.deliver_order(self.db, oid, "admin", shift_id=self.shift_id)
        summ = self.db.shift_summary(self.shift_id)
        self.assertEqual(0.0, summ["prepaid_in"])
        self.assertEqual(0.0, summ["expected_cash"])
        self.assertEqual(40.0, summ["prepaid_total"])

    def test_a_bad_method_is_refused_and_changes_nothing(self):
        self._credit_sale(120.0)
        with self.assertRaises(ValueError):
            self.db.customer_pay(self.cust_id, 120.0, "admin",
                                 shift_id=self.shift_id, method="bitcoin")
        self.assertEqual(120.0, self._balance())
        self.assertEqual(0.0, self.db.shift_summary(self.shift_id)["expected_cash"])

    def test_prepaid_money_stays_in_the_shift_that_took_it(self):
        """القبض في وردية والتسليم في وردية تانية: الدرج في الوردية
        اللي قبضت، والإيراد في اللي سلّمت — والاتنين ما بيتضاعفوش."""
        oid = self._prepaid_order()
        self.db.close_shift(self.shift_id, counted_cash=40.0, actor="admin")
        second = self._open_shift()
        delivery.deliver_order(self.db, oid, "admin", shift_id=second)
        self.assertEqual(40.0, self.db.shift_summary(self.shift_id)["expected_cash"])
        s2 = self.db.shift_summary(second)
        self.assertEqual(0.0, s2["expected_cash"])
        self.assertEqual(40.0, s2["prepaid_total"])
        self._diff_zero(second, 0.0, "القبض والتسليم في ورديتين")


if __name__ == "__main__":
    unittest.main(verbosity=2)

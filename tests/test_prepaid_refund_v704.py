# -*- coding: utf-8 -*-
"""v7.04 — استرداد «المدفوع مقدماً» بيرجع بنفس الطريقة اللي الفلوس جت بيها.

قبل كده أي استرداد كان بيتخصم من الكاش، حتى لو العميل دفع كارت. يعني:
  • طلبية كارت اتلغت: الدرج ينقص بفلوس عمرها ما دخلته.
  • طلبية كاش اتلغت في وردية تانية: العجز بيظهر من غير أي سطر يشرحه.

القاعدة اللي الملف بيتأكد منها:
  كارت/محفظة → الدرج ما بيتلمسش خالص، الفرق 0.00.
  كاش → بيخرج من درج وردية الإلغاء، مسجّل كسطر استرداد باسمه، ومش بيتشطب.
  لو الإيصال الأصلي مش موجود → كاش احتياطي، ومكتوب في الملاحظة إنه احتياطي.

Run: python3 tests/test_prepaid_refund_v704.py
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


class PrepaidRefundTests(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="pr704_")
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

    # ---------------- helpers ----------------
    def _open_shift(self, who="admin"):
        sh = self.db.open_shift(who, 0)
        return sh["id"] if isinstance(sh, dict) else sh

    def _order(self, method="cash", shift_id=None):
        oid = delivery.create_order(
            self.db, [{"drug_id": self.did, "qty_units": 20,
                       "qty_display": 1.0, "unit_price": 40,
                       "line_total": 40}],
            customer_name="عميل", phone="0100", address="شارع",
            entered_by="admin", delivery_fee=0.0, payment_mode="prepaid",
            prepaid_method=method, when="2026-12-01",
            shift_id=shift_id if shift_id is not None else self.shift_id)
        delivery.mark_prepared(self.db, oid, "admin")
        delivery.mark_picked(self.db, oid, self.driver)
        return oid

    def _refund_rows(self, oid):
        return [dict(r) for r in self.db.conn.execute(
            "SELECT * FROM prepaid_receipts WHERE order_id=? AND kind='refund'"
            " ORDER BY id", (oid,)).fetchall()]

    # ---------------- 1) كارت: الدرج ما بيتلمسش ----------------
    def test_1_card_prepaid_then_return_leaves_the_drawer_alone(self):
        oid = self._order(method="card")
        summ = self.db.shift_summary(self.shift_id)
        self.assertEqual(0.0, summ["expected_cash"])      # الكارت مش في الدرج
        delivery.refuse_order(self.db, oid, "admin", shift_id=self.shift_id,
                              reason="العميل لغى")
        rows = self._refund_rows(oid)
        self.assertEqual(1, len(rows))
        self.assertEqual("card", rows[0]["method"])       # رجعت كارت
        summ = self.db.shift_summary(self.shift_id)
        self.assertEqual(0.0, summ["expected_cash"])      # الدرج ما اتلمسش
        self.assertEqual(0.0, summ["prepaid_refund"])     # مفيش كاش خرج
        self.assertEqual(40.0, summ["prepaid_refund_other"])
        closed = self.db.close_shift(self.shift_id, counted_cash=0.0, actor="admin")
        self.assertEqual(0.0, float(closed["difference"]))

    # ---------------- 2) كاش، إلغاء في نفس الوردية ----------------
    def test_2_cash_prepaid_then_return_in_the_same_shift(self):
        oid = self._order(method="cash")
        self.assertEqual(40.0, self.db.shift_summary(self.shift_id)["expected_cash"])
        delivery.refuse_order(self.db, oid, "admin", shift_id=self.shift_id,
                              reason="العميل لغى")
        rows = self._refund_rows(oid)
        self.assertEqual("cash", rows[0]["method"])
        summ = self.db.shift_summary(self.shift_id)
        self.assertEqual(40.0, summ["prepaid_in"])
        self.assertEqual(40.0, summ["prepaid_refund"])
        self.assertEqual(0.0, summ["expected_cash"])
        closed = self.db.close_shift(self.shift_id, counted_cash=0.0, actor="admin")
        self.assertEqual(0.0, float(closed["difference"]))

    # ---------------- 3) كاش، إلغاء في وردية تانية ----------------
    def test_3_cash_prepaid_then_return_in_a_later_shift(self):
        oid = self._order(method="cash")
        self.db.close_shift(self.shift_id, counted_cash=40.0, actor="admin")
        second = self._open_shift()
        delivery.refuse_order(self.db, oid, "admin", shift_id=second,
                              reason="العميل لغى")
        rows = self._refund_rows(oid)
        self.assertEqual(1, len(rows))
        self.assertEqual("cash", rows[0]["method"])
        self.assertIn(str(self.shift_id), rows[0]["note"] or "")   # مكتوب: الإيصال في وردية كذا
        s2 = self.db.shift_summary(second)
        self.assertEqual(40.0, s2["prepaid_refund"])      # سطر استرداد باسمه
        self.assertEqual(-40.0, s2["expected_cash"])      # عجز حقيقي، مسجّل مش مشطوب
        # الوردية اللي قبضت ما اتغيّرتش
        self.assertEqual(40.0, self.db.shift_summary(self.shift_id)["expected_cash"])

    # ---------------- 4) مفيش إيصال أصلي: كاش احتياطي ----------------
    def test_4_a_missing_receipt_falls_back_to_cash_and_says_so(self):
        oid = self._order(method="cash")
        self.db.conn.execute("DELETE FROM prepaid_receipts WHERE order_id=?", (oid,))
        self.db.conn.commit()
        delivery.refuse_order(self.db, oid, "admin", shift_id=self.shift_id,
                              reason="العميل لغى")
        rows = self._refund_rows(oid)
        self.assertEqual(1, len(rows))
        self.assertEqual("cash", rows[0]["method"])
        self.assertIn("مفيش إيصال أصلي", rows[0]["note"] or "")
        self.assertEqual(40.0, self.db.shift_summary(self.shift_id)["prepaid_refund"])

    # ---------------- 5) طريقة غير معروفة على الطلبية = كاش ----------------
    def test_5_an_unknown_method_on_the_order_is_recorded_as_cash(self):
        oid = self._order(method="bitcoin")
        row = self.db.conn.execute(
            "SELECT prepaid_method FROM delivery_orders WHERE id=?", (oid,)).fetchone()
        self.assertEqual("cash", row["prepaid_method"])
        rec = self.db.conn.execute(
            "SELECT method FROM prepaid_receipts WHERE order_id=? AND kind='in'",
            (oid,)).fetchone()
        self.assertEqual("cash", rec["method"])


if __name__ == "__main__":
    unittest.main(verbosity=2)

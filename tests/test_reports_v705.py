# -*- coding: utf-8 -*-
"""v7.05 — إجمالي التقرير لازم يساوي مجموع الفواتير اللي التقرير بيعرضها.

ده اختبار «مطابقة» مش إصلاح: بيثبت بالأرقام إن تقرير اليوم وتقرير الموظفين
وتقرير العملاء بيساووا مجموع الفواتير المعروضة، بما فيها:
  • فاتورة عليها نسبة خصم
  • فاتورة عليها خصم إضافي
  • فاتورة عليها الاتنين مع بعض
  • فاتورة اتعدّلت بعد البيع (نسبة الخصم اتغيّرت)
  • فاتورة مرتجعة (متتحسبش في الإجمالي، بس تفضل ظاهرة في القايمة)
  • طلبية دليفري برسوم توصيل
ولو أي رقم اختلف، الاختبار بيفشل ويقول الفرق.

Run: python3 tests/test_reports_v705.py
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


class ReportTotalsTests(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="rep705_")
        self.addCleanup(shutil.rmtree, self.dir, True)
        self.db = DB(path=os.path.join(self.dir, "pharmacy.db"))
        self.addCleanup(self.db.close)
        self.db.set_actor("admin")
        self.did = self.db.add_drug({"trade_en": "Panadol", "strength": "500mg",
                                     "form": "tab", "strips_per_box": 2,
                                     "tablets_per_strip": 10, "buy_price": 10,
                                     "sell_price": 40, "min_stock": 0})
        self.db.conn.execute("INSERT INTO batches(drug_id,expiry,qty_units)"
                             " VALUES(?,?,?)", (self.did, "2030-12-31", 4000))
        self.db.conn.commit()
        self.drug = self.db.get_drug(self.did)
        self.cust = self.db.add_customer("عميل آجل", "0100", 0)
        self.driver = delivery.add_driver(self.db, "سواق", code="123456", user="admin")
        sh = self.db.open_shift("admin", 0)
        self.shift_id = sh["id"] if isinstance(sh, dict) else sh
        self.day = self._today()

    def _today(self):
        return self.db.conn.execute("SELECT date('now','localtime') d").fetchone()["d"]

    def _line(self, qty=1, price=40):
        return [{"drug": self.drug, "pack_level": "box", "qty_display": qty,
                 "unit_price": price}]

    def _sale(self, **kw):
        sid, inv, tot, change = self.db.create_sale(
            kw.pop("cashier", "admin"), self._line(kw.pop("qty", 1)),
            shift_id=self.shift_id, **kw)
        return sid

    def _completed(self, day=None):
        day = day or self.day
        return [s for s in self.db.sales_on(day) if s.get("status") == "completed"]

    def _listed_sum(self, day=None):
        return round(sum(float(s["total"] or 0) for s in self._completed(day)), 2)

    # ---------------- تقرير اليوم ----------------
    def test_the_daily_total_is_the_sum_of_the_invoices_it_lists(self):
        self._sale(payment_method="cash", paid=40)
        self._sale(qty=2, payment_method="cash", paid=72, discount_pct=10)
        self._sale(qty=3, payment_method="cash", paid=110, extra_discount=10)
        self._sale(qty=2, payment_method="wallet", paid=64,
                   discount_pct=10, extra_discount=8)
        self._sale(qty=1, payment_method="card", paid=40)
        self._sale(qty=1, payment_method="credit", customer_id=self.cust, paid=0)
        rep = self.db.report_daily(self.day)
        self.assertEqual(self._listed_sum(), rep["total"],
                         "إجمالي تقرير اليوم مش مجموع الفواتير")
        self.assertEqual(len(self._completed()), rep["count"])
        parts = round(rep["cash"] + rep["card"] + rep["wallet"]
                      + rep["credit"] + rep["prepaid"], 2)
        self.assertEqual(rep["total"], parts, "مجموع طرق الدفع مش الإجمالي")

    # ---------------- فاتورة اتعدّلت ----------------
    def test_an_edited_invoice_still_matches(self):
        sid = self._sale(qty=1, payment_method="cash", paid=40)
        self.db.edit_sale(sid, "admin",
                          [{"drug": self.drug, "pack_level": "box",
                            "qty_display": 2, "unit_price": 40}],
                          discount=0.0, payment_method="cash", paid=80,
                          discount_pct=15)
        rep = self.db.report_daily(self.day)
        self.assertEqual(self._listed_sum(), rep["total"],
                         "بعد التعديل: التقرير مش مجموع الفواتير")
        self.assertEqual(round(rep["cash"], 2), round(self._listed_sum(), 2))

    def test_an_invoice_with_percent_and_extra_together(self):
        self._sale(qty=3, payment_method="cash", paid=100,
                   discount_pct=10, extra_discount=8)
        sale = self._completed()[0]
        # 120 - 12 (نسبة) - 8 (إضافي) = 100
        self.assertEqual(100.0, float(sale["total"]))
        self.assertEqual(100.0, self.db.report_daily(self.day)["total"])

    # ---------------- مرتجع ----------------
    def test_a_returned_invoice_is_out_of_the_total_but_stays_listed(self):
        keep = self._sale(payment_method="cash", paid=40)
        gone = self._sale(payment_method="cash", paid=40)
        self.db.return_sale(gone, "admin", return_shift_id=self.shift_id,
                            refund_method="cash", reason="اختبار")
        rep = self.db.report_daily(self.day)
        self.assertEqual(40.0, rep["total"])
        self.assertEqual(1, rep["count"])
        self.assertEqual(self._listed_sum(), rep["total"])
        all_rows = self.db.sales_on(self.day)
        self.assertEqual(2, len(all_rows))                      # المرتجعة لسه في القايمة
        self.assertEqual("returned",
                         [s for s in all_rows if s["id"] == gone][0]["status"])

    # ---------------- طلبية دليفري برسوم ----------------
    def test_a_delivery_invoice_with_a_fee_matches(self):
        oid = delivery.create_order(
            self.db, [{"drug_id": self.did, "qty_units": 20, "qty_display": 1.0,
                       "unit_price": 40, "line_total": 40}],
            customer_name="عميل", phone="0100", address="شارع", entered_by="admin",
            delivery_fee=FEE, payment_mode="cod", when=self.day,
            shift_id=self.shift_id)
        delivery.mark_prepared(self.db, oid, "admin")
        delivery.mark_picked(self.db, oid, self.driver)
        res = delivery.deliver_order(self.db, oid, "admin", shift_id=self.shift_id)
        self.assertEqual(55.0, float(res["total"]))
        rep = self.db.report_daily(self.day)
        self.assertEqual(self._listed_sum(), rep["total"])
        self.assertEqual(55.0, rep["total"])                    # الرسوم جوّه الفاتورة
        self.assertEqual(FEE, rep["delivery_fees"])

    # ---------------- تقرير الموظفين ----------------
    def test_the_employee_report_matches_its_invoices(self):
        self.db.add_user("sara", "1234", "cashier") if hasattr(self.db, "add_user") else None
        self._sale(payment_method="cash", paid=40)
        self._sale(qty=2, payment_method="cash", paid=72, discount_pct=10)
        rows = self.db.report_employee_sales(self.day, self.day)
        for r in rows:
            mine = round(sum(float(s["total"] or 0) for s in self._completed()
                             if s["cashier"] == r["employee"]), 2)
            self.assertEqual(mine, float(r["completed_sales"]),
                             "تقرير الموظف %s مش مجموع فواتيره" % r["employee"])
        self.assertEqual(self._listed_sum(),
                         round(sum(float(r["completed_sales"] or 0) for r in rows), 2))

    # ---------------- تقرير العملاء ----------------
    def test_the_customer_report_matches_its_invoices(self):
        self._sale(payment_method="cash", paid=40)
        self._sale(qty=2, payment_method="credit", customer_id=self.cust, paid=0)
        self._sale(qty=1, payment_method="credit", customer_id=self.cust, paid=0,
                   discount_pct=10)
        rows = self.db.report_customer_sales(self.day, self.day)
        for r in rows:
            mine = round(sum(float(s["total"] or 0) for s in self._completed()
                             if (s.get("customer_id") or None) == r["customer_id"]), 2)
            self.assertEqual(mine, float(r["total"]),
                             "تقرير العميل %s مش مجموع فواتيره" % r["customer"])
        self.assertEqual(self._listed_sum(),
                         round(sum(float(r["total"] or 0) for r in rows), 2))

    # ---------------- الفواتير المعروضة في شاشة الفواتير ----------------
    def test_the_invoices_window_total_is_the_sum_of_the_rows_it_shows(self):
        for i in range(6):
            self._sale(payment_method="cash", paid=40)
        rows = self.db.get_all_sales(date_from=self.day, date_to=self.day)
        self.assertEqual(6, len(rows))
        self.assertEqual(round(sum(float(s["total"] or 0) for s in rows), 2),
                         self.db.report_daily(self.day)["total"])


if __name__ == "__main__":
    unittest.main(verbosity=2)

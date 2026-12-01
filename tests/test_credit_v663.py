# -*- coding: utf-8 -*-
"""v6.63 — كشف حساب العميل: كل حركة (بيع آجل، دفعة، مرتجع) برصيد جاري،
والسجل لازم يطابق الرصيد المخزّن. قراءة فقط: مفيش أي شطب أو تعديل تلقائي."""
import os
import shutil
import sys
import tempfile
import unittest
from datetime import date, timedelta

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
HERE = os.path.dirname(os.path.abspath(__file__))
APP = os.path.abspath(os.path.join(HERE, ".."))
sys.path.insert(0, APP)


def _drug(db, code, qty_units=100, sell=20.0):
    db.add_drug({
        "trade_en": "ledger drug %s" % code, "trade_ar": "دواء %s" % code,
        "scientific": "s", "form": "Tabs", "strength": "500mg",
        "strips_per_box": 1, "tablets_per_strip": 10,
        "buy_price": 10, "sell_price": sell,
    })
    row = db.conn.execute("SELECT id FROM drugs WHERE trade_en=?", ("ledger drug %s" % code,)).fetchone()
    exp = (date.today() + timedelta(days=400)).isoformat()
    db.conn.execute(
        "INSERT INTO batches (drug_id, batch_no, expiry, qty_units, buy_price_unit, created_at)"
        " VALUES (?,?,?,?,?,datetime('now'))",
        (row["id"], "L%s" % code, exp, qty_units, 10.0),
    )
    db.conn.commit()
    return row["id"]


class CreditLedgerV663(unittest.TestCase):
    def setUp(self):
        from database import DB
        self.work = tempfile.mkdtemp(prefix="v663_")
        self.db = DB(path=os.path.join(self.work, "t.db"))
        self.d1 = _drug(self.db, 1)
        self.cid = self.db.add_customer("عميل كشف الحساب", "0100", credit_limit=500)

    def tearDown(self):
        try:
            self.db.close()
        finally:
            shutil.rmtree(self.work, ignore_errors=True)

    def _sale(self, qty=1, paid=0.0):
        sid, inv, total, change = self.db.create_sale_from_items(
            "admin", [{"drug_id": self.d1, "unit": "box", "qty": qty}],
            payment_method="credit", customer_id=self.cid, paid=paid)
        return sid, total

    def test_credit_sale_payment_and_running_balance(self):
        sid, total = self._sale(qty=2)          # 2 × 20 = 40 آجل
        self.db.customer_pay(self.cid, 15, "admin")
        led = self.db.customer_ledger(self.cid)
        kinds = [r["kind"] for r in led["rows"]]
        self.assertIn("بيع آجل", kinds)
        self.assertIn("دفعة على الحساب", kinds)
        self.assertAlmostEqual(led["total_debit"], 40.0, places=2)
        self.assertAlmostEqual(led["total_credit"], 15.0, places=2)
        self.assertAlmostEqual(led["closing"], 25.0, places=2)
        # الرصيد الجاري بيتراكم في ترتيب الحركة
        self.assertAlmostEqual(led["rows"][0]["balance"], 40.0, places=2)
        self.assertAlmostEqual(led["rows"][-1]["balance"], 25.0, places=2)
        # والسجل مطابق لرصيد العميل المخزّن
        self.assertAlmostEqual(led["stored_balance"], 25.0, places=2)
        self.assertAlmostEqual(led["gap"], 0.0, places=2)

    def test_partial_paid_credit_sale_only_adds_the_unpaid_part(self):
        self._sale(qty=2, paid=10.0)            # 40 إجمالي، 30 غير مدفوع
        led = self.db.customer_ledger(self.cid)
        self.assertAlmostEqual(led["total_debit"], 30.0, places=2)
        self.assertAlmostEqual(led["stored_balance"], 30.0, places=2)

    def test_returned_credit_sale_nets_to_zero(self):
        sid, total = self._sale(qty=2)
        self.db.return_sale(sid, "admin", reason="تست")
        led = self.db.customer_ledger(self.cid)
        kinds = [r["kind"] for r in led["rows"]]
        self.assertIn("مرتجع بيع آجل", kinds)
        self.assertAlmostEqual(led["closing"], 0.0, places=2)
        self.assertAlmostEqual(led["stored_balance"], 0.0, places=2)

    def test_ledger_is_read_only(self):
        self._sale(qty=1)
        before = self.db.conn.execute(
            "SELECT balance FROM customers WHERE id=?", (self.cid,)).fetchone()["balance"]
        self.db.customer_ledger(self.cid)
        self.db.customer_ledger_check(self.cid)
        after = self.db.conn.execute(
            "SELECT balance FROM customers WHERE id=?", (self.cid,)).fetchone()["balance"]
        self.assertEqual(round(before, 2), round(after, 2))

    def test_gap_is_shown_not_written_off(self):
        # رصيد قديم مخزّن مالوش سجل (دفعة قبل v5.7 مثلاً) — لازم يظهر كفرق
        self.db.conn.execute("UPDATE customers SET balance=12.5 WHERE id=?", (self.cid,))
        self.db.conn.commit()
        led = self.db.customer_ledger(self.cid)
        self.assertAlmostEqual(led["gap"], 12.5, places=2)
        self.assertIn("فرق غير مسجل", [r["kind"] for r in led["rows"]])
        # الرصيد المخزّن ما اتغيرش من مجرد فتح الكشف
        self.assertAlmostEqual(led["stored_balance"], 12.5, places=2)

    def test_date_range_filters_the_statement(self):
        self._sale(qty=1)
        led = self.db.customer_ledger(self.cid, date_from="2000-01-01", date_to="2000-01-31")
        self.assertEqual(led["rows"], [])
        self.assertAlmostEqual(led["closing"], 0.0, places=2)

    def test_default_ceiling_and_warn_days_are_settings(self):
        self.assertEqual(self.db.get_setting("credit_default_limit", "0"), "0")
        self.assertEqual(self.db.get_setting("credit_warn_days", "30"), "30")
        self.db.set_setting("credit_default_limit", "750.00")
        self.db.set_setting("credit_warn_days", 45)
        self.assertEqual(self.db.get_setting("credit_default_limit"), "750.00")
        led = self.db.customer_ledger(self.cid)
        self.assertEqual(led["warn_days"], 45)

    def test_ceiling_still_refused_above_the_limit(self):
        with self.assertRaises(ValueError):
            self._sale(qty=30)                  # 600 > حد 500

    def test_ui_has_the_ledger_screen_and_the_settings_fields(self):
        core = open(os.path.join(APP, "ui_tabs_core.py"), encoding="utf-8").read()
        sys_src = open(os.path.join(APP, "ui_tabs_system.py"), encoding="utf-8").read()
        self.assertIn("def customer_ledger_dialog", core)
        self.assertIn("📊 كشف حساب", core)
        self.assertIn("self.db.customer_ledger(", core)
        self.assertIn("def _ledger_thermal", core)
        self.assertIn('self.db.get_setting("credit_default_limit", "0")', sys_src)
        self.assertIn('self.db.get_setting("credit_warn_days", "30")', sys_src)


if __name__ == "__main__":
    unittest.main()

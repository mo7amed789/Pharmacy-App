"""v6.44 — the five extra reports: customer sales, sales by manufacturer,
item movement over a period, per-item margin, and closing pending invoices.

    python3 -m unittest discover -s tests -p "test_reports_v644.py" -v
"""
import os
import sys
import tempfile
import unittest
from datetime import date, timedelta

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

HERE = os.path.dirname(os.path.abspath(__file__))
APP = os.path.abspath(os.path.join(HERE, ".."))
sys.path.insert(0, APP)

from database import DB  # noqa: E402

FUT = (date.today() + timedelta(days=365)).isoformat()
DAY = date.today().isoformat()


def fresh_db():
    d = tempfile.mkdtemp(prefix="pe_v644_")
    return DB(path=os.path.join(d, "pharmacy.db")), d


def mkdrug(db, name, sell=100.0, buy=40.0, company="GSK"):
    return db.get_drug(db.add_drug({
        "trade_en": name, "trade_ar": "دواء", "scientific": "Test", "company": company,
        "form": "Tabs", "strength": "500", "category": "T", "strips_per_box": 2,
        "tablets_per_strip": 10, "buy_price": buy, "sell_price": sell, "min_stock": 5}))


class ExtraReportsTest(unittest.TestCase):
    def setUp(self):
        self.db, self.dir = fresh_db()
        self.d1 = mkdrug(self.db, "Panadol", sell=100.0, buy=40.0, company="GSK")
        self.d2 = mkdrug(self.db, "Concor", sell=50.0, buy=20.0, company="Merck")
        for d in (self.d1, self.d2):
            self.db.conn.execute(
                "INSERT INTO batches (drug_id, batch_no, expiry, qty_units, buy_price_unit, created_at)"
                " VALUES (?,?,?,?,?,?)", (d["id"], "B1", FUT, 200, 4.0, "2026-01-01T00:00:00"))
        self.db.conn.commit()
        self.db.set_actor("admin", "test")
        self.db.open_shift("admin", 0.0)
        self.cust = self.db.add_customer("أحمد")

    def tearDown(self):
        self.db.close()

    def _sale(self, items, **kw):
        return self.db.create_sale_from_items("admin", items, **kw)

    def test_customer_sales_groups_by_customer(self):
        self._sale([{"drug_id": self.d1["id"], "unit": "box", "qty": 1}], customer_id=self.cust)
        self._sale([{"drug_id": self.d2["id"], "unit": "box", "qty": 2}])  # walk-in
        rows = self.db.report_customer_sales(DAY, DAY)
        by_name = {r["customer"]: r for r in rows}
        self.assertIn("أحمد", by_name)
        self.assertIn("بدون عميل", by_name)
        self.assertEqual(by_name["أحمد"]["invoices"], 1)
        self.assertAlmostEqual(float(by_name["أحمد"]["total"]), 100.0, places=2)
        self.assertAlmostEqual(float(by_name["بدون عميل"]["total"]), 100.0, places=2)

    def test_sales_by_manufacturer(self):
        self._sale([{"drug_id": self.d1["id"], "unit": "box", "qty": 2},
                    {"drug_id": self.d2["id"], "unit": "box", "qty": 1}])
        rows = {r["company"]: r for r in self.db.report_sales_by_manufacturer(DAY, DAY)}
        self.assertAlmostEqual(float(rows["GSK"]["total"]), 200.0, places=2)
        self.assertAlmostEqual(float(rows["Merck"]["total"]), 50.0, places=2)
        # 200 - (40 units * 4.0) = 40 profit on Panadol
        self.assertAlmostEqual(float(rows["GSK"]["profit"]), 40.0, places=2)

    def test_item_movement_reconciles(self):
        self._sale([{"drug_id": self.d1["id"], "unit": "box", "qty": 2}])
        info = self.db.report_item_movement(self.d1["id"], DAY, DAY)
        self.assertEqual(info["closing"], 160)          # 200 - 40
        self.assertEqual(info["net"], -40)
        self.assertEqual(info["opening"], 200)
        kinds = {m["kind"]: m for m in info["movements"]}
        self.assertEqual(int(kinds["sale"]["qty"]), -40)   # stored signed: out is negative
        self.assertEqual(info["opening"] + info["net"], info["closing"])

    def test_item_margin_percent(self):
        self._sale([{"drug_id": self.d1["id"], "unit": "box", "qty": 1}])
        rows = self.db.report_item_margin(DAY, DAY)
        row = [r for r in rows if r["trade_en"] == "Panadol"][0]
        self.assertAlmostEqual(float(row["revenue"]), 100.0, places=2)
        self.assertAlmostEqual(float(row["cost"]), 80.0, places=2)   # 20 units * 4
        self.assertAlmostEqual(float(row["profit"]), 20.0, places=2)
        self.assertAlmostEqual(float(row["margin_pct"]), 20.0, places=2)

    def test_pending_invoices_and_closing(self):
        sid, inv, total, change = self._sale(
            [{"drug_id": self.d1["id"], "unit": "box", "qty": 1}], source="mobile")
        pending, sum_total = self.db.report_pending_invoices()
        self.assertEqual(len(pending), 1)
        self.assertAlmostEqual(sum_total, 100.0, places=2)
        closed = self.db.close_pending_invoices([sid], user="admin")
        self.assertEqual(closed, 1)
        pending2, sum2 = self.db.report_pending_invoices()
        self.assertEqual(len(pending2), 0)
        self.assertAlmostEqual(sum2, 0.0, places=2)
        # the sale itself is untouched
        sale = self.db.get_sale(sid)
        self.assertEqual(sale["status"], "completed")
        self.assertAlmostEqual(float(sale["total"]), 100.0, places=2)

    def test_bad_dates_are_refused(self):
        with self.assertRaises(ValueError):
            self.db.report_customer_sales(DAY, "2020-01-01")
        with self.assertRaises(ValueError):
            self.db.report_item_movement(999999, DAY, DAY)


class ExtraReportsUiTest(unittest.TestCase):
    """The dialog's report builder returns usable headers and rows for all
    five reports inside the real window (off-screen)."""

    @classmethod
    def setUpClass(cls):
        from PySide6.QtWidgets import QApplication
        cls.qapp = QApplication.instance() or QApplication(sys.argv[:1])
        import ui_dialogs
        import automation
        import remote_monitor
        automation.Automation.start = lambda self: None
        remote_monitor.Monitor.start = lambda self: None
        ui_dialogs.showinfo = lambda *a, **k: None
        ui_dialogs.showwarning = lambda *a, **k: None
        ui_dialogs.showerror = lambda *a, **k: None
        ui_dialogs.askyesno = lambda *a, **k: False
        import main as M

        cls.dir = tempfile.mkdtemp(prefix="pe_v644_ui_")
        cls.db = DB(path=os.path.join(cls.dir, "pharmacy.db"))
        cls.drug = mkdrug(cls.db, "Panadol")
        cls.db.conn.execute(
            "INSERT INTO batches (drug_id, batch_no, expiry, qty_units, buy_price_unit, created_at)"
            " VALUES (?,?,?,?,?,?)", (cls.drug["id"], "B1", FUT, 100, 4.0, "2026-01-01T00:00:00"))
        cls.db.conn.commit()
        cls.db.set_actor("admin", "test")
        cls.db.open_shift("admin", 0.0)
        cls.db.create_sale_from_items("admin", [
            {"drug_id": cls.drug["id"], "unit": "box", "qty": 1}])
        cls.user = dict(cls.db.conn.execute(
            "SELECT * FROM users WHERE username='admin'").fetchone())
        cls.win = M.App(cls.db, cls.user)
        try:
            cls.win._live_timer.stop()
        except Exception:
            pass

    @classmethod
    def tearDownClass(cls):
        try:
            cls.win.close()
        except Exception:
            pass
        try:
            cls.db.close()
        except Exception:
            pass

    def test_all_five_reports_build(self):
        for name in self.win.EXTRA_REPORTS:
            title, header, rows, totals, subtitle = self.win._run_extra_report(
                name, DAY, DAY, self.drug["id"])
            self.assertTrue(title)
            self.assertTrue(header)
            self.assertIsInstance(rows, list)
            self.assertTrue(totals)

    def test_movement_report_needs_a_drug(self):
        with self.assertRaises(ValueError):
            self.win._run_extra_report("حركة صنف خلال فترة", DAY, DAY, None)


if __name__ == "__main__":
    unittest.main()

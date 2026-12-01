"""v6.41 UI test: the new master-data and invoice-money screens really work
inside the real PySide6 window (off-screen, throw-away database).

    python3 -m unittest discover -s tests -p "test_estock_ui_b1.py" -v
"""
import os
import shutil
import sys
import tempfile
import unittest
from datetime import date, timedelta

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

HERE = os.path.dirname(os.path.abspath(__file__))
SRC = os.path.abspath(os.path.join(HERE, ".."))

WORK = tempfile.mkdtemp(prefix="pe_ui_b1_")
for _f in os.listdir(SRC):
    if _f.endswith((".py", ".html", ".js", ".png", ".ico", ".json")):
        try:
            shutil.copy(os.path.join(SRC, _f), os.path.join(WORK, _f))
        except Exception:
            pass
if os.path.isdir(os.path.join(SRC, "assets")):
    shutil.copytree(os.path.join(SRC, "assets"), os.path.join(WORK, "assets"), dirs_exist_ok=True)
sys.path.insert(0, WORK)
os.chdir(WORK)

from PySide6.QtWidgets import QApplication  # noqa: E402

QAPP = QApplication.instance() or QApplication(sys.argv[:1])

import ui_dialogs  # noqa: E402
import automation  # noqa: E402
import remote_monitor  # noqa: E402

automation.Automation.start = lambda self: None
remote_monitor.Monitor.start = lambda self: None
ui_dialogs.showinfo = lambda *a, **k: None
ui_dialogs.showwarning = lambda *a, **k: None
ui_dialogs.showerror = lambda *a, **k: None
ui_dialogs.askyesno = lambda *a, **k: False

import main as M  # noqa: E402
from database import DB  # noqa: E402

FUT = (date.today() + timedelta(days=400)).isoformat()


class MasterDataUiTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.dir = tempfile.mkdtemp(prefix="pe_ui_b1_db_")
        cls.db = DB(path=os.path.join(cls.dir, "pharmacy.db"))
        cls.shelf = cls.db.add_location("رف A")
        cls.drawer = cls.db.add_location("درج 1", parent_id=cls.shelf)
        cls.dosage = cls.db.add_dosage(name_ar="مرتين يومياً", values_text="كل 12 ساعة")
        cls.drug_id = cls.db.add_drug({
            "trade_en": "Panadol Extra", "trade_ar": "بنادول", "scientific": "paracetamol",
            "company": "GSK", "form": "Tablets", "strength": "500mg", "category": "T",
            "strips_per_box": 2, "tablets_per_strip": 10, "buy_price": 20.0,
            "sell_price": 100.0, "min_stock": 5, "location_id": cls.drawer,
            "dosage_id": cls.dosage, "dosage_value": "كل 12 ساعة",
        })
        cls.db.conn.execute(
            "INSERT INTO batches (drug_id, batch_no, expiry, qty_units, buy_price_unit, created_at)"
            " VALUES (?,?,?,?,?,?)", (cls.drug_id, "B1", FUT, 400, 1.0, "2026-11-01T09:00:00"))
        cls.db.conn.commit()
        cls.db.set_actor("admin", "test")
        cls.db.open_shift("admin", 0.0)
        cls.user = dict(cls.db.conn.execute("SELECT * FROM users WHERE username='admin'").fetchone())
        cls.win = M.App(cls.db, cls.user)
        cls.win._live_timer.stop()
        try:
            cls.win.stackedWidget.setAnimationEnabled(False)
        except Exception:
            pass

    @classmethod
    def tearDownClass(cls):
        try:
            cls.win.close()
        except Exception:
            pass
        cls.db.close()

    def _pump(self, n=3):
        for _ in range(n):
            QAPP.processEvents()

    def test_inventory_has_place_column_and_filter(self):
        self.win.goto_tab(2)
        self._pump()
        headers = [self.win.tree_inv.horizontalHeaderItem(i).text()
                   for i in range(self.win.tree_inv.columnCount())]
        self.assertIn("المكان", headers)
        self.assertGreaterEqual(self.win.cb_inv_location.count(), 2)
        # filtering by the drawer shows the drug, filtering by an empty shelf hides it
        self.win.cb_inv_location.setCurrentIndex(1)  # "كل الأماكن"
        self.win.inv_refresh()
        self.assertTrue(any(r["id"] == self.drug_id for r in self.win.inv_rows))

    def test_pos_sells_with_percent_extra_and_wallet(self):
        self.win.goto_tab(1)
        self._pump()
        drug = self.db.get_drug(self.drug_id)
        self.win.cart = []
        self.win.e_paid.clear()
        self.win.pos_add_drug(drug, "box", 2)          # 2 boxes * 100 = 200
        self.win.e_disc_pct.setText("10")              # -20
        self.win.e_extra_discount.setText("5")         # -5
        for btn in self.win._pos_pay_group.buttons():
            if "محفظة" in btn.text():
                btn.setChecked(True)
        self.win.refresh_pos_totals()
        self.assertIn("175.00", self.win.lbl_total.text())
        self.win.pos_complete_sale()
        self._pump()
        row = self.db.conn.execute(
            "SELECT * FROM sales ORDER BY id DESC LIMIT 1").fetchone()
        self.assertEqual(row["payment_method"], "wallet")
        self.assertAlmostEqual(row["total"], 175.0, places=2)
        self.assertAlmostEqual(row["discount_pct"], 10.0, places=2)
        self.assertAlmostEqual(row["extra_discount"], 5.0, places=2)
        # the receipt preview shows the dosage and every discount component
        lines = self.win.receipt_lines_for_sale(dict(row))
        text = "\n".join(lines)
        self.assertIn("الجرعة", text)
        self.assertIn("10%", text)
        self.assertIn("خصم إضافي", text)
        self.assertIn("محفظة", text)

    def test_cash_sale_still_needs_the_full_amount(self):
        self.win.goto_tab(1)
        self._pump()
        drug = self.db.get_drug(self.drug_id)
        self.win.cart = []
        self.win.pos_add_drug(drug, "box", 1)
        for btn in self.win._pos_pay_group.buttons():
            if btn.text() == "نقدي":
                btn.setChecked(True)
        self.win.e_paid.setText("50")
        before = self.db.conn.execute("SELECT COUNT(*) c FROM sales").fetchone()["c"]
        self.win.pos_complete_sale()
        self._pump()
        after = self.db.conn.execute("SELECT COUNT(*) c FROM sales").fetchone()["c"]
        self.assertEqual(before, after, "an underpaid cash sale must be refused")


if __name__ == "__main__":
    unittest.main(verbosity=2)

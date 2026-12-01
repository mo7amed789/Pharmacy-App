"""v6.42 — sale units with their own conversion factor and their own sell
price (large / middle / small), next to the legacy box/strip/pill split,
which must keep working unchanged.

    python3 -m unittest discover -s tests -p "test_units_v642.py" -v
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

WORK = tempfile.mkdtemp(prefix="pe_v642_ui_")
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

from database import (  # noqa: E402
    DB,
    allowed_units,
    unit_label,
    unit_price,
    units_for_qty,
)

FUT = (date.today() + timedelta(days=365)).isoformat()


def fresh_db():
    d = tempfile.mkdtemp(prefix="pe_v642_")
    return DB(path=os.path.join(d, "pharmacy.db")), d


def mkdrug(db, name="TestDrug", sell=100.0, buy=50.0, strips=2, tabs=10, **extra):
    fields = {"trade_en": name, "trade_ar": "دواء", "scientific": "Test",
              "company": "TestCo", "form": "Tabs", "strength": "500",
              "category": "T", "strips_per_box": strips, "tablets_per_strip": tabs,
              "buy_price": buy, "sell_price": sell, "min_stock": 5}
    fields.update(extra)
    return db.get_drug(db.add_drug(fields))


def add_batch(db, drug_id, qty, buy_unit=1.0, batch_no="B1"):
    db.conn.execute(
        "INSERT INTO batches (drug_id, batch_no, expiry, qty_units, buy_price_unit, created_at)"
        " VALUES (?,?,?,?,?,?)", (drug_id, batch_no, FUT, qty, buy_unit, "2026-01-01T00:00:00"))
    db.conn.commit()


class UnitsCrudTest(unittest.TestCase):
    def setUp(self):
        self.db, self.dir = fresh_db()
        self.drug = mkdrug(self.db)          # 2 strips x 10 tabs = 20 per box

    def tearDown(self):
        self.db.close()

    def test_legacy_drug_is_untouched(self):
        d = self.db.get_drug(self.drug["id"])
        self.assertEqual(allowed_units(d), ["box", "strip", "pill"])
        self.assertEqual(unit_price(d, "box"), 100.0)
        self.assertEqual(unit_price(d, "strip"), 50.0)
        self.assertEqual(unit_price(d, "pill"), 5.0)
        self.assertEqual(units_for_qty(d, "box", 1), 20)
        self.assertEqual(d["units"], [])

    def test_add_unit_and_own_price(self):
        uid = self.db.add_drug_unit(self.drug["id"], "كرتونة", 40, 180.0)
        d = self.db.get_drug(self.drug["id"])
        self.assertIn("u:%d" % uid, allowed_units(d))
        self.assertEqual(unit_price(d, "u:%d" % uid), 180.0)
        self.assertEqual(units_for_qty(d, "u:%d" % uid, 2), 80)
        self.assertEqual(unit_label(d, "u:%d" % uid), "كرتونة")

    def test_unit_without_price_derives_from_box_never_free(self):
        uid = self.db.add_drug_unit(self.drug["id"], "علبة كبيرة", 10, 0)
        d = self.db.get_drug(self.drug["id"])
        self.assertEqual(unit_price(d, "u:%d" % uid), 50.0)

    def test_update_and_delete_unit(self):
        uid = self.db.add_drug_unit(self.drug["id"], "شريط كبير", 10, 45.0)
        self.db.update_drug_unit(uid, name="شريط", factor=12, sell_price=60.0)
        d = self.db.get_drug(self.drug["id"])
        self.assertEqual(unit_label(d, "u:%d" % uid), "شريط")
        self.assertEqual(unit_price(d, "u:%d" % uid), 60.0)
        self.assertEqual(units_for_qty(d, "u:%d" % uid, 1), 12)
        self.db.delete_drug_unit(uid)
        self.assertEqual(self.db.get_drug(self.drug["id"])["units"], [])

    def test_validation(self):
        with self.assertRaises(ValueError):
            self.db.add_drug_unit(self.drug["id"], "", 10, 5)
        with self.assertRaises(ValueError):
            self.db.add_drug_unit(self.drug["id"], "وحدة", 0, 5)
        with self.assertRaises(ValueError):
            self.db.add_drug_unit(self.drug["id"], "وحدة", 10, -1)
        self.db.add_drug_unit(self.drug["id"], "وحدة", 10, 5)
        with self.assertRaises(ValueError):
            self.db.add_drug_unit(self.drug["id"], "وحدة", 20, 9)
        with self.assertRaises(ValueError):
            self.db.add_drug_unit(999999, "وحدة", 10, 5)

    def test_migration_is_idempotent(self):
        self.db.add_drug_unit(self.drug["id"], "كرتونة", 40, 180.0)
        self.db._migrate_v6_42()
        self.db._migrate_v6_42()
        self.assertEqual(len(self.db.drug_units(self.drug["id"])), 1)


class UnitsSaleTest(unittest.TestCase):
    def setUp(self):
        self.db, self.dir = fresh_db()
        self.drug = mkdrug(self.db)
        add_batch(self.db, self.drug["id"], 100)
        self.db.set_actor("admin", "test")
        self.db.open_shift("admin", 0.0)

    def tearDown(self):
        self.db.close()

    def test_sell_by_custom_unit_deducts_smallest_units(self):
        uid = self.db.add_drug_unit(self.drug["id"], "كرتونة", 40, 180.0)
        sid, inv, total, change = self.db.create_sale_from_items(
            "admin", [{"drug_id": self.drug["id"], "unit": "u:%d" % uid, "qty": 2}])
        self.assertAlmostEqual(total, 360.0, places=2)
        items = self.db.get_sale_items(sid)
        self.assertEqual(len(items), 1)
        self.assertEqual(int(items[0]["qty_units"]), 80)
        self.assertEqual(items[0]["unit_label"], "كرتونة")
        self.assertEqual(self.db.get_drug(self.drug["id"])["stock_units"], 20)

    def test_legacy_units_still_sell_the_same(self):
        sid, inv, total, change = self.db.create_sale_from_items(
            "admin", [{"drug_id": self.drug["id"], "unit": "box", "qty": 1}])
        self.assertAlmostEqual(total, 100.0, places=2)
        items = self.db.get_sale_items(sid)
        self.assertEqual(items[0]["unit_label"], "علبة")
        self.assertEqual(int(items[0]["qty_units"]), 20)

    def test_unknown_unit_is_refused(self):
        with self.assertRaises(ValueError):
            self.db.create_sale_from_items(
                "admin", [{"drug_id": self.drug["id"], "unit": "u:999999", "qty": 1}])
        with self.assertRaises(ValueError):
            self.db.create_sale_from_items(
                "admin", [{"drug_id": self.drug["id"], "unit": "crate", "qty": 1}])

    def test_insufficient_stock_by_custom_unit(self):
        uid = self.db.add_drug_unit(self.drug["id"], "كرتونة", 40, 180.0)
        with self.assertRaises(ValueError):
            self.db.create_sale_from_items(
                "admin", [{"drug_id": self.drug["id"], "unit": "u:%d" % uid, "qty": 3}])


class UnitsUiTest(unittest.TestCase):
    """Off-screen real Qt window: the POS unit list follows the picked drug
    and the custom unit's own price reaches the cart."""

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

        cls.dir = tempfile.mkdtemp(prefix="pe_v642_uidb_")
        cls.db = DB(path=os.path.join(cls.dir, "pharmacy.db"))
        cls.drug = mkdrug(cls.db, name="UnitDrug")
        add_batch(cls.db, cls.drug["id"], 200)
        cls.uid = cls.db.add_drug_unit(cls.drug["id"], "كرتونة", 20, 90.0)
        cls.legacy = mkdrug(cls.db, name="LegacyDrug")
        cls.db.set_actor("admin", "test")
        cls.db.open_shift("admin", 0.0)
        cls.user = dict(cls.db.conn.execute(
            "SELECT * FROM users WHERE username='admin'").fetchone())
        cls.win = M.App(cls.db, cls.user)
        try:
            cls.win._live_timer.stop()
        except Exception:
            pass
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
        try:
            cls.db.close()
        except Exception:
            pass

    def _ensure_pos(self):
        if hasattr(self.win, "cb_pos_unit"):
            return
        for i in range(8):
            try:
                self.win._ensure_tab(i)
            except Exception:
                pass
            if hasattr(self.win, "cb_pos_unit"):
                return

    def test_unit_list_follows_drug(self):
        self._ensure_pos()
        full = self.db.get_drug(self.drug["id"])
        self.win._fill_pos_units(full)
        self.assertEqual(self.win.cb_pos_unit.count(), 4)
        labels = [self.win.cb_pos_unit.itemText(i) for i in range(self.win.cb_pos_unit.count())]
        self.assertTrue(any("كرتونة" in t for t in labels), labels)
        idx = [i for i in range(self.win.cb_pos_unit.count())
               if self.win.cb_pos_unit.itemData(i) == "u:%d" % self.uid][0]
        self.win.cb_pos_unit.setCurrentIndex(idx)
        self.assertEqual(self.win._pos_unit, "u:%d" % self.uid)
        legacy = self.db.get_drug(self.legacy["id"])
        self.win._fill_pos_units(legacy)
        self.assertEqual(self.win.cb_pos_unit.count(), 3)
        self.assertEqual(self.win._pos_unit, "box")

    def test_cart_line_uses_custom_unit_price(self):
        self._ensure_pos()
        full = self.db.get_drug(self.drug["id"])
        self.win.cart = []
        self.win.pos_add_drug(full, "u:%d" % self.uid, 1)
        self.assertEqual(len(self.win.cart), 1)
        line = self.win.cart[0]
        self.assertEqual(line["pack_level"], "u:%d" % self.uid)
        self.assertEqual(unit_price(line["drug"], line["pack_level"]), 90.0)


if __name__ == "__main__":
    unittest.main()

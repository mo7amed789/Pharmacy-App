"""v6.41 — master data (item locations, dosages) and invoice money
(discount by percent, separate extra discount, e-wallet payment).

Run from the app root:

    python3 -m unittest discover -s tests -p "test_master_data_v641.py" -v

Stdlib unittest only. Every test builds its own empty database in a temp
folder, so nothing here can touch a real pharmacy.db.
"""
import os
import sys
import tempfile
import unittest
from datetime import date, timedelta

HERE = os.path.dirname(os.path.abspath(__file__))
APP = os.path.join(HERE, "..")
sys.path.insert(0, os.path.abspath(APP))

from database import DB  # noqa: E402

FUT = (date.today() + timedelta(days=365)).isoformat()


def fresh_db():
    d = tempfile.mkdtemp(prefix="pe_v641_")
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


class LocationsTest(unittest.TestCase):
    def setUp(self):
        self.db, self.dir = fresh_db()

    def tearDown(self):
        self.db.close()

    def test_tree_paths_and_depth(self):
        shelf = self.db.add_location("رف A")
        drawer = self.db.add_location("درج 2", parent_id=shelf)
        box = self.db.add_location("علبة 3", parent_id=drawer)
        rows = {r["id"]: r for r in self.db.locations()}
        self.assertEqual(rows[shelf]["path"], "رف A")
        self.assertEqual(rows[drawer]["path"], "رف A / درج 2")
        self.assertEqual(rows[box]["path"], "رف A / درج 2 / علبة 3")
        self.assertEqual(rows[box]["depth"], 2)

    def test_blank_name_rejected(self):
        with self.assertRaises(ValueError):
            self.db.add_location("   ")

    def test_unknown_parent_rejected(self):
        with self.assertRaises(ValueError):
            self.db.add_location("درج", parent_id=9999)

    def test_delete_refuses_children_and_drugs(self):
        shelf = self.db.add_location("رف A")
        self.db.add_location("درج 1", parent_id=shelf)
        with self.assertRaises(ValueError):
            self.db.delete_location(shelf)
        other = self.db.add_location("رف B")
        drug = mkdrug(self.db)
        self.db.update_drug(drug["id"], dict(drug, location_id=other))
        with self.assertRaises(ValueError):
            self.db.delete_location(other)
        self.db.update_drug(drug["id"], dict(drug, location_id=None))
        self.db.delete_location(other)
        self.assertEqual(sorted(r["name"] for r in self.db.locations()), sorted(["رف A", "درج 1"]))

    def test_usage_counts(self):
        shelf = self.db.add_location("رف A")
        d1 = mkdrug(self.db, name="A1")
        d2 = mkdrug(self.db, name="A2")
        self.db.update_drug(d1["id"], dict(d1, location_id=shelf))
        self.db.update_drug(d2["id"], dict(d2, location_id=shelf))
        self.assertEqual(self.db.location_usage()[shelf], 2)

    def test_audit_row_written(self):
        loc = self.db.add_location("رف Z")
        self.db.update_location(loc, name="رف Z2")
        actions = [r["action"] for r in self.db.conn.execute(
            "SELECT action FROM audit_log WHERE action LIKE '%location%'").fetchall()]
        self.assertIn("add_location", actions)
        self.assertIn("edit_location", actions)


class DosagesTest(unittest.TestCase):
    def setUp(self):
        self.db, self.dir = fresh_db()

    def tearDown(self):
        self.db.close()

    def test_add_and_values(self):
        did = self.db.add_dosage(code="D1", name_ar="مرتين يومياً", name_en="Twice daily",
                                 values_text="كل 12 ساعة\nكل 8 ساعات")
        self.assertEqual(self.db.dosage_values(did), ["كل 12 ساعة", "كل 8 ساعات"])
        self.assertEqual(self.db.dosages()[0]["name_en"], "Twice daily")

    def test_name_required(self):
        with self.assertRaises(ValueError):
            self.db.add_dosage(code="X", name_ar=" ", name_en=" ")

    def test_update_and_delete_guard(self):
        did = self.db.add_dosage(name_ar="مرة يومياً")
        self.db.update_dosage(did, values_text="مرة يومياً")
        drug = mkdrug(self.db, dosage_id=did, dosage_value="مرة يومياً")
        with self.assertRaises(ValueError):
            self.db.delete_dosage(did)
        self.db.update_drug(drug["id"], dict(drug, dosage_id=None, dosage_value=""))
        self.db.delete_dosage(did)
        self.assertEqual(self.db.dosages(), [])


class DrugMasterFieldsTest(unittest.TestCase):
    def setUp(self):
        self.db, self.dir = fresh_db()

    def tearDown(self):
        self.db.close()

    def test_drug_carries_path_and_dosage_label(self):
        shelf = self.db.add_location("رف A")
        drawer = self.db.add_location("درج 1", parent_id=shelf)
        did = self.db.add_dosage(name_ar="مرتين يومياً", values_text="كل 12 ساعة")
        drug = mkdrug(self.db, location_id=drawer, dosage_id=did, dosage_value="كل 12 ساعة")
        self.assertEqual(drug["location_path"], "رف A / درج 1")
        self.assertEqual(drug["dosage_label"], "مرتين يومياً")
        self.assertEqual(drug["dosage_value"], "كل 12 ساعة")
        found = self.db.search_drugs("TestDrug")[0]
        self.assertEqual(found["location_path"], "رف A / درج 1")

    def test_unknown_reference_rejected(self):
        with self.assertRaises(ValueError):
            mkdrug(self.db, location_id=4242)
        with self.assertRaises(ValueError):
            mkdrug(self.db, dosage_id=4242)


class InvoiceMoneyTest(unittest.TestCase):
    def setUp(self):
        self.db, self.dir = fresh_db()
        self.drug = mkdrug(self.db, sell=100.0, buy=50.0)
        add_batch(self.db, self.drug["id"], 200, buy_unit=2.0)

    def tearDown(self):
        self.db.close()

    def _sell(self, **kw):
        items = [{"drug": self.drug, "pack_level": "box", "qty_display": 2}]
        return self.db.create_sale("admin", items, **kw)

    def test_percent_discount(self):
        sale_id, inv, total, change = self._sell(discount_pct=10.0)
        row = self.db.conn.execute("SELECT * FROM sales WHERE id=?", (sale_id,)).fetchone()
        self.assertAlmostEqual(row["subtotal"], 200.0, places=2)
        self.assertAlmostEqual(row["discount_pct"], 10.0, places=2)
        self.assertAlmostEqual(row["total"], 180.0, places=2)
        self.assertAlmostEqual(self.db.sale_discount_total(row), 20.0, places=2)

    def test_percent_plus_amount_plus_extra(self):
        sale_id, inv, total, change = self._sell(discount=5.0, discount_pct=10.0, extra_discount=2.5)
        row = self.db.conn.execute("SELECT * FROM sales WHERE id=?", (sale_id,)).fetchone()
        # 200 - 20 - 5 - 2.5
        self.assertAlmostEqual(row["total"], 172.5, places=2)
        self.assertAlmostEqual(self.db.sale_discount_total(row), 27.5, places=2)

    def test_impossible_discounts_rejected(self):
        with self.assertRaises(ValueError):
            self._sell(discount_pct=101)
        with self.assertRaises(ValueError):
            self._sell(discount_pct=60, extra_discount=100)
        with self.assertRaises(ValueError):
            self._sell(discount=-1)

    def test_old_style_invoice_keeps_zero_pct(self):
        sale_id, inv, total, change = self._sell(discount=10.0)
        row = self.db.conn.execute("SELECT * FROM sales WHERE id=?", (sale_id,)).fetchone()
        self.assertAlmostEqual(row["discount_pct"], 0.0, places=2)
        self.assertAlmostEqual(row["extra_discount"], 0.0, places=2)
        self.assertAlmostEqual(row["total"], 190.0, places=2)

    def test_edit_keeps_percent_when_not_given(self):
        sale_id, inv, total, _ = self._sell(discount_pct=10.0)
        items = [{"drug": self.drug, "pack_level": "box", "qty_display": 3}]
        res = self.db.edit_sale(sale_id, "admin", items, discount=0.0)
        row = self.db.conn.execute("SELECT * FROM sales WHERE id=?", (sale_id,)).fetchone()
        self.assertAlmostEqual(row["discount_pct"], 10.0, places=2)
        self.assertAlmostEqual(row["total"], 270.0, places=2)
        self.assertAlmostEqual(res["new_total"], 270.0, places=2)

    def test_daily_report_counts_every_discount_in_profit(self):
        day = date.today().isoformat()
        self._sell(discount_pct=10.0, extra_discount=5.0)
        r = self.db.report_daily(day)
        # 2 boxes at 100 sold, cost 2 boxes * 20 units * 2.0 = 80 -> gross 120
        # minus 20 (percent) minus 5 (extra) = 95
        self.assertAlmostEqual(r["profit"], 95.0, places=2)


class WalletPaymentTest(unittest.TestCase):
    def setUp(self):
        self.db, self.dir = fresh_db()
        self.drug = mkdrug(self.db, sell=100.0, buy=50.0)
        add_batch(self.db, self.drug["id"], 200, buy_unit=2.0)
        self.shift_id = self.db.open_shift("admin", 0.0)

    def tearDown(self):
        self.db.close()

    def test_wallet_sale_reaches_shift_but_not_drawer(self):
        items = [{"drug": self.drug, "pack_level": "box", "qty_display": 1}]
        self.db.create_sale("admin", items, payment_method="wallet",
                            shift_id=self.shift_id)
        summ = self.db.shift_summary(self.shift_id)
        self.assertAlmostEqual(summ["wallet_total"], 100.0, places=2)
        self.assertAlmostEqual(summ["cash_collected"], 0.0, places=2)
        self.assertAlmostEqual(summ["card_total"], 0.0, places=2)
        self.assertAlmostEqual(summ["expected_cash"], 0.0, places=2)
        self.assertAlmostEqual(self.db.report_daily()["wallet"], 100.0, places=2)

    def test_wallet_cannot_be_overpaid_or_underpaid(self):
        items = [{"drug": self.drug, "pack_level": "box", "qty_display": 1}]
        with self.assertRaises(ValueError):
            self.db.create_sale("admin", items, payment_method="wallet", paid=150)
        with self.assertRaises(ValueError):
            self.db.create_sale("admin", items, payment_method="wallet", paid=50)

    def test_close_shift_stores_wallet_total(self):
        items = [{"drug": self.drug, "pack_level": "box", "qty_display": 1}]
        self.db.create_sale("admin", items, payment_method="wallet",
                            shift_id=self.shift_id)
        self.db.close_shift(self.shift_id, counted_cash=0.0, actor="admin")
        row = self.db.conn.execute("SELECT wallet_total FROM shifts WHERE id=?",
                                   (self.shift_id,)).fetchone()
        self.assertAlmostEqual(row["wallet_total"], 100.0, places=2)


if __name__ == "__main__":
    unittest.main(verbosity=2)

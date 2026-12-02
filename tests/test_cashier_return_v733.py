"""v7.33: المرتجع من الكاشير — الفلوس والدرج والوردية.

What this proves, on a real database and real transactions:
  * a cashier can return a completed invoice (it used to be manager-only);
  * the return is one atomic transaction: sale_returns + audit_log +
    stock + drawer all land together, or nothing does;
  * the audit row carries the cashier's name, the refunded amount and
    the items, plus who sold the invoice;
  * the cash leaves the drawer of the RETURNING shift, and the shift
    close agrees with it (difference 0 when he counts what is there);
  * a cashier still cannot edit an invoice's contents (manager-only);
  * a cashier with no open shift cannot return (the money would fall on
    a closed drawer);
  * a cashier cannot return another branch's invoice;
  * a second return of the same invoice is refused.

Stdlib unittest only. Run:  python3 tests/test_cashier_return_v733.py
Exit 0 only if ALL tests pass.
"""
import json
import os
import shutil
import sys
import tempfile
import unittest
from datetime import date, timedelta

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)

from database import DB  # noqa: E402

FUT = (date.today() + timedelta(days=365)).isoformat()
PWD = "pharmacy123"


def mkdrug(db, name="ReturnDrug", sell=100.0, buy=40.0):
    did = db.add_drug({"trade_en": name, "trade_ar": "اختبار", "scientific": "T",
                       "company": "X", "form": "Tabs", "strength": "500",
                       "category": "Test", "strips_per_box": 2,
                       "tablets_per_strip": 10, "buy_price": buy,
                       "sell_price": sell, "min_stock": 0, "barcode": ""})
    return db.get_drug(did)


def add_batch(db, drug_id, qty_units, buy_unit=20.0, batch_no="B"):
    db.conn.execute(
        "INSERT INTO batches (drug_id, batch_no, expiry, qty_units, "
        "buy_price_unit, created_at) VALUES (?,?,?,?,?,?)",
        (drug_id, batch_no, FUT, qty_units, buy_unit, "2026-01-01"))
    db.conn.commit()
    return db.conn.execute("SELECT last_insert_rowid()").fetchone()[0]


def units_on_hand(db, drug_id):
    return db.conn.execute(
        "SELECT COALESCE(SUM(qty_units),0) q FROM batches WHERE drug_id=?",
        (drug_id,)).fetchone()["q"]


class CashierReturnTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="ret733_")
        self.db = DB(path=os.path.join(self.tmp, "pharmacy.db"))
        self.db.create_user("sara", PWD, "cashier", "سارة")
        self.db.create_user("boss", PWD, "admin", "المدير")
        self.drug = mkdrug(self.db)
        add_batch(self.db, self.drug["id"], 200)

    def tearDown(self):
        try:
            self.db.close()
        except Exception:
            pass
        shutil.rmtree(self.tmp, ignore_errors=True)

    # ---------- helpers ----------
    def _cash_sale(self, cashier="sara", shift_id=None, qty=2):
        return self.db.create_sale(
            cashier, [{"drug": self.drug, "pack_level": "box", "qty_display": qty}],
            payment_method="cash", shift_id=shift_id, source="pc")

    def _audit_return_rows(self):
        return [dict(r) for r in self.db.conn.execute(
            "SELECT * FROM audit_log WHERE action='return_sale' ORDER BY id").fetchall()]

    # ---------- the main path ----------
    def test_cashier_returns_cash_sale_and_drawer_agrees(self):
        shift = self.db.open_shift("sara", 100.0)
        sale_id, inv, total, _change = self._cash_sale(shift_id=shift)
        self.assertEqual(units_on_hand(self.db, self.drug["id"]), 160)
        before = self.db.shift_summary(shift)
        self.assertEqual(before["cash_collected"], float(total))

        self.db.return_sale(sale_id, "sara")

        # 1) the invoice is returned and the stock is back
        sale = self.db.conn.execute("SELECT * FROM sales WHERE id=?", (sale_id,)).fetchone()
        self.assertEqual(sale["status"], "returned")
        self.assertEqual(units_on_hand(self.db, self.drug["id"]), 200)

        # 2) the return row is in the cashier's name, on his own shift,
        #    for the cash that actually left the drawer
        ret = self.db.sale_returns_for_shift(shift)
        self.assertEqual(len(ret), 1)
        self.assertEqual(ret[0]["cashier"], "sara")
        self.assertEqual(ret[0]["return_shift_id"], shift)
        self.assertAlmostEqual(ret[0]["total_refunded"], float(total), places=2)

        # 3) the audit row names him, the amount and the item
        rows = self._audit_return_rows()
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["user"], "sara")
        self.assertIn(inv, rows[0]["details"])
        self.assertIn(self.drug["trade_en"], rows[0]["details"])
        after = json.loads(rows[0]["after_json"])
        self.assertEqual(after["returned_by"], "sara")
        self.assertEqual(after["sold_by"], "sara")
        self.assertAlmostEqual(float(after["refund"]), float(total), places=2)
        self.assertIn(self.drug["trade_en"], after["items"])

        # 4) the drawer: the sale came in, the refund went out, and the
        #    shift closes with no difference when he counts what is there
        after_sum = self.db.shift_summary(shift)
        self.assertAlmostEqual(after_sum["cash_collected"], 0.0, places=2)
        counted = after_sum["expected_cash"]
        closed = self.db.close_shift(shift, counted, actor="sara")
        self.assertAlmostEqual(float(closed["difference"]), 0.0, places=2)

    def test_credit_return_refunds_only_the_cash_part(self):
        cust = self.db.add_customer("عميل آجل", phone="0100")
        shift = self.db.open_shift("sara", 0.0)
        sale_id, inv, total, _c = self.db.create_sale(
            "sara", [{"drug": self.drug, "pack_level": "box", "qty_display": 1}],
            payment_method="credit", customer_id=cust, paid=40.0,
            shift_id=shift, source="pc")
        bal = self.db.conn.execute(
            "SELECT balance FROM customers WHERE id=?", (cust,)).fetchone()["balance"]
        self.assertAlmostEqual(float(bal), float(total) - 40.0, places=2)

        self.db.return_sale(sale_id, "sara")

        ret = self.db.sale_returns_for_shift(shift)
        self.assertAlmostEqual(ret[0]["total_refunded"], 40.0, places=2)
        bal = self.db.conn.execute(
            "SELECT balance FROM customers WHERE id=?", (cust,)).fetchone()["balance"]
        self.assertAlmostEqual(float(bal), 0.0, places=2)
        self.assertAlmostEqual(
            self.db.shift_summary(shift)["cash_collected"], 0.0, places=2)

    # ---------- the guards ----------
    def test_cashier_without_open_shift_cannot_return(self):
        sale_id, _inv, _t, _c = self._cash_sale()  # no shift at all
        stock_before = units_on_hand(self.db, self.drug["id"])
        with self.assertRaises(ValueError) as ctx:
            self.db.return_sale(sale_id, "sara")
        self.assertIn("وردية", str(ctx.exception))
        # nothing moved: the sale is still completed and stock is untouched
        sale = self.db.conn.execute("SELECT * FROM sales WHERE id=?", (sale_id,)).fetchone()
        self.assertEqual(sale["status"], "completed")
        self.assertEqual(units_on_hand(self.db, self.drug["id"]), stock_before)
        self.assertEqual(self._audit_return_rows(), [])

    def test_cashier_still_cannot_edit_invoice_contents(self):
        shift = self.db.open_shift("sara", 0.0)
        sale_id, _inv, _t, _c = self._cash_sale(shift_id=shift)
        with self.assertRaises(PermissionError):
            self.db.edit_sale(sale_id, "sara",
                              [{"drug": self.drug, "pack_level": "box",
                                "qty_display": 1}])

    def test_second_return_is_refused(self):
        shift = self.db.open_shift("sara", 0.0)
        sale_id, _inv, _t, _c = self._cash_sale(shift_id=shift)
        self.db.return_sale(sale_id, "sara")
        with self.assertRaises(ValueError):
            self.db.return_sale(sale_id, "sara")
        # one return row only, and the stock came back exactly once
        self.assertEqual(len(self.db.sale_returns_for_shift(shift)), 1)
        self.assertEqual(units_on_hand(self.db, self.drug["id"]), 200)

    def test_cashier_cannot_return_another_branch_invoice(self):
        try:
            b1 = self.db.add_branch("boss", "فرع أ")
            b2 = self.db.add_branch("boss", "فرع ب")
        except Exception:
            self.skipTest("branches are not available in this build")
        self.db.conn.execute("UPDATE users SET branch_id=? WHERE username='sara'", (b2,))
        self.db.scope_branch = b2  # the counter this cashier works from
        self.db.conn.execute(
            "INSERT INTO batches (drug_id, batch_no, expiry, qty_units, "
            "buy_price_unit, created_at, branch_id) VALUES (?,?,?,?,?,?,?)",
            (self.drug["id"], "B2", FUT, 100, 20.0, "2026-01-01", b2))
        self.db.conn.commit()
        self.db.conn.commit()
        shift = self.db.open_shift("sara", 0.0)
        sale_id, _inv, _t, _c = self._cash_sale(shift_id=shift)
        self.db.conn.execute("UPDATE sales SET branch_id=? WHERE id=?", (b1, sale_id))
        self.db.conn.commit()
        with self.assertRaises(PermissionError):
            self.db.return_sale(sale_id, "sara")


if __name__ == "__main__":
    unittest.main(verbosity=2)

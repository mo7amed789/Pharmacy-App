# -*- coding: utf-8 -*-
"""v6.32: low_stock() must cover the WHOLE catalog.

Regression test for the old bug: low_stock() used search_drugs("", limit=10000),
so on a catalog bigger than 10,000 rows the shortage list silently ignored
everything after the first 10k drugs, and the dashboard count under-reported.
Run: py tests/test_low_stock_full.py
"""
import os
import shutil
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
APP = os.path.abspath(os.path.join(HERE, ".."))
sys.path.insert(0, APP)

from database import DB, units_per_box  # noqa: E402


def add_drug(db, name, min_stock=5, strips=1, tabs=1):
    return db.add_drug({"trade_en": name, "trade_ar": "x", "scientific": "T",
                        "company": "X", "form": "Tabs", "strength": "500",
                        "category": "T", "strips_per_box": strips,
                        "tablets_per_strip": tabs, "buy_price": 1.0,
                        "sell_price": 2.0, "min_stock": min_stock, "barcode": ""})


def add_batch(db, drug_id, qty):
    db.conn.execute(
        "INSERT INTO batches (drug_id, batch_no, expiry, qty_units, "
        "buy_price_unit, created_at) VALUES (?,?,?,?,?,?)",
        (drug_id, "B", "2030-01-01", qty, 1.0, "2026-01-01"))
    db.conn.commit()

class TestLowStockFullCatalog(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.work = tempfile.mkdtemp(prefix="pe_low_")
        cls.db = DB(path=os.path.join(cls.work, "pharmacy.db"))
        # 10,050 drugs, bulk-inserted (add_drug per row is ~10x slower), all
        # short on stock except every 1000th. With the old 10,000-drug window
        # the tail of the catalog was never looked at.
        rows = [("z%05d" % i, "x", "T", "X", "Tabs", "500", "T", 1, 1,
                 1.0, 2.0, 5) for i in range(10050)]
        cls.db.conn.executemany(
            "INSERT INTO drugs (trade_en, trade_ar, scientific, company, form,"
            " strength, category, strips_per_box, tablets_per_strip,"
            " buy_price, sell_price, min_stock) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
            rows)
        cls.db.conn.commit()
        ids = [r[0] for r in cls.db.conn.execute("SELECT id FROM drugs ORDER BY id")]
        cls.db.conn.executemany(
            "INSERT INTO batches (drug_id, batch_no, expiry, qty_units,"
            " buy_price_unit, created_at) VALUES (?,?,?,?,?,?)",
            [(did, "B", "2030-01-01", 5000, 1.0, "2026-01-01")
             for did in ids[::1000]])
        cls.db.conn.commit()

    @classmethod
    def tearDownClass(cls):
        try:
            cls.db.conn.close()
        finally:
            shutil.rmtree(cls.work, ignore_errors=True)

    def reference(self):
        """The original definition applied to EVERY active drug."""
        out = []
        for d in self.db.search_drugs("", limit=10 ** 6):
            if int(d["min_stock"]) > 0 and d["stock_units"] <= int(d["min_stock"]) * units_per_box(d):
                out.append(d["id"])
        return out

    def test_covers_every_drug_not_just_first_ten_thousand(self):
        expected = self.reference()
        self.assertGreater(len(expected), 10000)  # the old code could not reach this
        self.assertEqual([d["id"] for d in self.db.low_stock()], expected)

    def test_count_matches_the_list(self):
        self.assertEqual(self.db.low_stock_count(), len(self.db.low_stock()))

    def test_limit_returns_the_same_first_rows(self):
        full = [d["id"] for d in self.db.low_stock()]
        self.assertEqual([d["id"] for d in self.db.low_stock(limit=8)], full[:8])

    def test_sufficient_stock_is_not_reported(self):
        short = {d["id"] for d in self.db.low_stock()}
        for d in self.db.low_stock():
            self.assertLessEqual(d["stock_units"],
                                 int(d["min_stock"]) * units_per_box(d))
        stocked = [d for d in self.db.search_drugs("", limit=10 ** 6)
                   if d["stock_units"] > 100]
        self.assertTrue(stocked, "fixture should contain stocked drugs")
        for d in stocked:
            self.assertNotIn(d["id"], short)


if __name__ == "__main__":
    unittest.main(verbosity=2)

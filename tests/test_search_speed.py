# -*- coding: utf-8 -*-
"""v6.36: drug search must never freeze the UI thread.

Two regressions this locks down:
  * the search index used to be built inline, on the UI thread, over every
    active drug (~2.7s with a 55k catalog) — it is now built in the
    background and a search falls back to SQL until it is ready;
  * the last-ditch typo scan compared the query against all ~55k compact
    names (~1.7s for a query that matches nothing).

Run: py tests/test_search_speed.py
"""
import os
import shutil
import sys
import tempfile
import time
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
APP = os.path.abspath(os.path.join(HERE, ".."))
sys.path.insert(0, APP)

from database import DB  # noqa: E402


class TestSearchSpeed(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.work = tempfile.mkdtemp(prefix="pe_search_")
        cls.db = DB(path=os.path.join(cls.work, "pharmacy.db"))
        rows = [("drug %05d %s" % (i, "paracetamol" if i % 7 == 0 else "x"),
                 "دواء %05d" % i, "Sci", "Company")
                for i in range(12000)]
        cls.db.conn.executemany(
            "INSERT INTO drugs (trade_en, trade_ar, scientific, company, form,"
            " strength, category, strips_per_box, tablets_per_strip,"
            " buy_price, sell_price, min_stock)"
            " VALUES (?,?,?,?, 'Tabs','500','T',1,1,1.0,2.0,5)", rows)
        cls.db.conn.commit()

    @classmethod
    def tearDownClass(cls):
        try:
            cls.db.conn.close()
        finally:
            shutil.rmtree(cls.work, ignore_errors=True)

    def wait_index(self, timeout=60):
        t0 = time.perf_counter()
        while self.db._sidx is None and time.perf_counter() - t0 < timeout:
            time.sleep(0.05)
        self.assertIsNotNone(self.db._sidx, "search index never finished")
        return time.perf_counter() - t0

    def test_index_is_not_built_on_the_calling_thread(self):
        # first search must return promptly and leave the build to a worker
        t0 = time.perf_counter()
        self.db.search_drugs("paracetamol", limit=10)
        first = time.perf_counter() - t0
        self.assertLess(first, 1.0, "first search blocked for %.2fs" % first)
        took = self.wait_index()
        self.assertGreater(took, 0.0)

    def test_search_after_index_is_fast(self):
        self.wait_index()
        for query in ("paracetamol", "paracetmol", "zzzzz", "qqqqq"):
            t0 = time.perf_counter()
            self.db.search_drugs(query, limit=60)
            took = time.perf_counter() - t0
            self.assertLess(took, 0.6, "%s took %.2fs" % (query, took))

    def test_typo_tolerance_still_works(self):
        self.wait_index()
        rows = self.db.search_drugs("paracetmol", limit=10)
        self.assertTrue(rows, "misspelled query found nothing")
        self.assertIn("paracetamol", rows[0]["trade_en"])

    def test_no_match_returns_empty_quickly(self):
        self.wait_index()
        t0 = time.perf_counter()
        rows = self.db.search_drugs("zzxqwv", limit=10)
        took = time.perf_counter() - t0
        self.assertEqual(rows, [])
        self.assertLess(took, 0.6, "no-match query took %.2fs" % took)


if __name__ == "__main__":
    unittest.main(verbosity=2)

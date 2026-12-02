# -*- coding: utf-8 -*-
"""v7.12 — الحجم: البحث على ١٠٠ ألف صنف، ولوحة البداية.

اللي الاختبارات دي بتحرسه:

1. البحث العربي لازم يلاقي نفس الحاجة بالهمزة أو من غيرها، سواء الفهرس
   جاهز أو لسه بيتبنى. قبل كده مسار الـLIKE الاحتياطي (أول ثانيتين بعد
   الفتح، وبعد أي استيراد) كان بيرجّع صفر نتيجة لـ«اموكسيل» والصنف اسمه
   «أموكسيل» — يعني نتيجة البحث بتتغير حسب التوقيت.
2. لوحة البداية عايزة إجمالي واحد بس؛ من غير ما تبني صف لكل صنف في
   الكتالوج (١٠٠ ألف صف في كل تحديث).

Run: python3 tests/test_scale_v712.py
"""
import os
import re
import shutil
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from database import DB  # noqa: E402

APP = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


class _Base(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="scale712_")
        self.addCleanup(shutil.rmtree, self.dir, True)
        self.db = DB(path=os.path.join(self.dir, "pharmacy.db"))
        self.addCleanup(self.db.close)
        self.db.set_actor("admin")

    def _drug(self, en, ar, buy=10.0, sell=20.0, qty=100, strips=2, tabs=10):
        did = self.db.add_drug({"trade_en": en, "trade_ar": ar, "form": "tab",
                                "buy_price": buy, "sell_price": sell,
                                "strips_per_box": strips, "tablets_per_strip": tabs})
        self.db.conn.execute("INSERT INTO batches(drug_id,expiry,qty_units,buy_price_unit)"
                             " VALUES(?,?,?,?)", (did, "2030-01-01", qty, buy))
        self.db.conn.commit()
        return did


class ArabicVariantsInTheFallback(_Base):
    """الفهرس لوحده بيطبّع العربي — مسار LIKE كان لأ."""

    def _no_index(self):
        """اجعل الفهرس غير متاح: ده اللي بيحصل أول ثانيتين بعد الفتح."""
        self.db._sidx = None
        self.db.warm_search_index = lambda *a, **k: False

    def test_hamza_and_plain_alef_find_each_other(self):
        self._drug("Amoxil 500", "أموكسيل ٥٠٠")
        self._no_index()
        for q in ("أموكسيل", "اموكسيل", "إموكسيل"):
            rows = self.db.search_drugs(q, limit=10)
            self.assertEqual(len(rows), 1, "«%s» مرجّعتش الصنف" % q)

    def test_teh_marbuta_and_ha_find_each_other(self):
        self._drug("Vitamin C", "فيتامينه")
        self._no_index()
        for q in ("فيتامينه", "فيتامينة"):
            self.assertEqual(len(self.db.search_drugs(q, limit=10)), 1, q)

    def test_yeh_and_alef_maksura_find_each_other(self):
        self._drug("Zyrtec", "زيرتك على")
        self._no_index()
        self.assertEqual(len(self.db.search_drugs("زيرتك علي", limit=10)), 1)

    def test_the_index_gives_the_same_answer(self):
        self._drug("Amoxil 500", "أموكسيل ٥٠٠")
        # فهرس متزامن
        self.db.warm_search_index()
        import time as _t
        t0 = _t.time()
        while self.db._sidx is None and _t.time() - t0 < 20:
            _t.sleep(0.02)
        self.assertIsNotNone(self.db._sidx)
        self.assertEqual(len(self.db.search_drugs("اموكسيل", limit=10)), 1)

    def test_glob_special_characters_do_not_break_the_search(self):
        self._drug("Amoxil 500", "أموكسيل ٥٠٠")
        self._no_index()
        for q in ("[", "]", "*", "?", "اموكسيل ["):
            self.db.search_drugs(q, limit=5)   # ممنوع يرفع استثناء

    def test_a_barcode_still_works_through_its_own_path(self):
        did = self._drug("Panadol", "بنادول")
        self.db.link_barcode("6221000000017", did)
        drug, pack = self.db.lookup_barcode("6221000000017")
        self.assertIsNotNone(drug)
        self.assertEqual(int(drug["id"]), int(did))


class InventoryTotals(_Base):
    """رقم اللوحة لازم يطابق التقرير الكامل، من غير صف لكل صنف."""

    def test_totals_match_the_full_report(self):
        self._drug("Panadol", "بنادول", buy=10, sell=40, qty=100)
        self._drug("Augmentin", "أوجمنتين", buy=30, sell=90, qty=50)
        rows, tc, ts = self.db.report_inventory_value()
        totals = self.db.inventory_totals()
        self.assertEqual(totals["items"], len(rows))
        self.assertAlmostEqual(totals["cost_total"], tc, places=2)
        self.assertAlmostEqual(totals["sell_total"], ts, places=2)

    def test_an_empty_pharmacy_returns_zeros_not_an_error(self):
        totals = self.db.inventory_totals()
        self.assertEqual(totals["items"], 0)
        self.assertEqual(totals["cost_total"], 0)
        self.assertEqual(totals["sell_total"], 0)

    def test_the_dashboard_uses_the_cheap_query(self):
        src = open(os.path.join(APP, "ui_tabs_core.py"), encoding="utf-8").read()
        self.assertIn("inventory_totals()", src)
        start = src.index("def refresh_dashboard")
        body = src[start:start + 4000]
        self.assertNotIn("report_inventory_value()", body,
                         "لوحة البداية لسه بتبني صف لكل صنف في الكتالوج")

    def test_the_covering_index_exists(self):
        src = open(os.path.join(APP, "database.py"), encoding="utf-8").read()
        self.assertIn("idx_batches_drug_qty_cost", src)
        names = [r[0] for r in self.db.conn.execute(
            "SELECT name FROM sqlite_master WHERE type='index'").fetchall()]
        self.assertIn("idx_batches_drug_qty_cost", names)


class Version(_Base):
    def test_version_is_at_least_this_batch(self):
        src = open(os.path.join(APP, "main.py"), encoding="utf-8").read()
        m = re.search(r"صيدلية المؤسسة v(\d+)\.(\d+)", src)
        self.assertIsNotNone(m)
        self.assertGreaterEqual((int(m.group(1)), int(m.group(2))), (7, 12))


if __name__ == "__main__":
    unittest.main(verbosity=2)

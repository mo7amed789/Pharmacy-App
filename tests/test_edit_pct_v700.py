# -*- coding: utf-8 -*-
"""v7.00 — شاشة تعديل الفاتورة بتحسب نفس رقم الاعتماد.

الحالة اللي كانت بتوجع: فاتورة عليها نسبة خصم 10% (المجموع 1000،
الإجمالي 900). المدير يفتح التعديل ويضيف صنف بـ50 — الشاشة كانت تقول
«الإجمالي الجديد 1050، الفرق 150 يُحصَّل من العميل»، والاعتماد بيحفظ
950 (لأنه بيحتفظ بالنسبة)، فالفرق الحقيقي 50. الكاشير يحصّل 100 زيادة
من العميل، والفاتورة تطلع برقم تالت.

Run: python3 tests/test_edit_pct_v700.py
"""
import os
import shutil
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from database import DB

SRC = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


class EditPreviewTests(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="edpct700_")
        self.addCleanup(shutil.rmtree, self.dir, True)
        self.db = DB(path=os.path.join(self.dir, "pharmacy.db"))
        self.addCleanup(self.db.close)
        self.db.set_actor("admin")
        self.did = self.db.add_drug({"trade_en": "Panadol", "strength": "500mg",
                                     "form": "tab", "strips_per_box": 2,
                                     "tablets_per_strip": 10, "buy_price": 60,
                                     "sell_price": 100, "min_stock": 0})
        self.did2 = self.db.add_drug({"trade_en": "Augmentin", "strength": "1g",
                                      "form": "tab", "strips_per_box": 2,
                                      "tablets_per_strip": 10, "buy_price": 40,
                                      "sell_price": 50, "min_stock": 0})
        for d in (self.did, self.did2):
            self.db.conn.execute("INSERT INTO batches(drug_id,expiry,qty_units)"
                                 " VALUES(?,?,?)", (d, "2030-12-31", 400))
        self.db.conn.commit()

    def _line(self, drug_id, qty=1.0, discount=None):
        it = {"drug": self.db.get_drug(drug_id), "pack_level": "box",
              "qty_display": qty}
        if discount is not None:
            it["discount"] = discount
        return it

    def _sale(self, qty=10.0, pct=0.0, extra=0.0, discount=0.0):
        sid, inv, total, change = self.db.create_sale(
            "admin", [self._line(self.did, qty)], discount=discount,
            payment_method="cash", discount_pct=pct, extra_discount=extra)
        return self.db.get_sale(sid)

    # ---------- the phantom difference ----------
    def test_preview_of_an_untouched_invoice_shows_no_difference(self):
        sale = self._sale(qty=10, pct=10, extra=5)      # 1000 - 100 - 5 = 895
        self.assertEqual(895.0, float(sale["total"]))
        prev = self.db.preview_edit_totals(sale, [self._line(self.did, 10)])
        self.assertEqual(895.0, prev["total"])
        self.assertEqual(0.0, prev["difference"])
        self.assertEqual(100.0, prev["pct_amount"])
        self.assertEqual(5.0, prev["extra_discount"])

    # ---------- the invariant: what he approves is what gets saved ----------
    def test_preview_matches_the_saved_total_after_adding_an_item(self):
        sale = self._sale(qty=10, pct=10, extra=5)      # 895
        items = [self._line(self.did, 10), self._line(self.did2, 1)]   # +50
        prev = self.db.preview_edit_totals(sale, items)
        # 1050 - 105 (10%) - 5 = 940
        self.assertEqual(940.0, prev["total"])
        self.assertEqual(45.0, prev["difference"])
        res = self.db.edit_sale(sale["id"], "admin", items, discount=0.0,
                                payment_method="cash",
                                discount_pct=prev["discount_pct"],
                                extra_discount=prev["extra_discount"])
        self.assertEqual(prev["total"], res["new_total"])
        self.assertEqual(prev["difference"], res["difference"])
        saved = self.db.get_sale(sale["id"])
        self.assertEqual(940.0, float(saved["total"]))
        self.assertEqual(10.0, float(saved["discount_pct"]))
        self.assertEqual(5.0, float(saved["extra_discount"]))

    def test_the_old_screen_number_would_have_overcharged_the_customer(self):
        """الرقم القديم (المجموع − الخصم الثابت فقط) لازم يكون مختلف —
        لو بقى مساوياً يبقى الإصلاح مالوش لازمة أو الفاتورة مش عليها نسبة."""
        sale = self._sale(qty=10, pct=10, extra=5)
        items = [self._line(self.did, 10), self._line(self.did2, 1)]
        old_screen_total = max(0.0, 1000.0 + 50.0 - 0.0)
        prev = self.db.preview_edit_totals(sale, items)
        self.assertEqual(1050.0, old_screen_total)
        self.assertNotEqual(old_screen_total, prev["total"])
        self.assertEqual(940.0, prev["total"])

    # ---------- no regression for a plain invoice ----------
    def test_plain_invoice_preview_is_unchanged(self):
        sale = self._sale(qty=10)                       # 1000, no discounts
        prev = self.db.preview_edit_totals(sale, [self._line(self.did, 10)])
        self.assertEqual(1000.0, prev["total"])
        self.assertEqual(0.0, prev["difference"])
        items = [self._line(self.did, 10), self._line(self.did2, 2)]   # +100
        prev = self.db.preview_edit_totals(sale, items)
        self.assertEqual(1100.0, prev["total"])
        self.assertEqual(100.0, prev["difference"])
        res = self.db.edit_sale(sale["id"], "admin", items, discount=0.0,
                                payment_method="cash",
                                discount_pct=prev["discount_pct"],
                                extra_discount=prev["extra_discount"])
        self.assertEqual(1100.0, res["new_total"])
        self.assertEqual(1100.0, float(self.db.get_sale(sale["id"])["total"]))

    # ---------- a fixed discount still works, and is refused when too big ----------
    def test_fixed_discount_preview_and_refusal(self):
        sale = self._sale(qty=10, pct=10)               # 900
        prev = self.db.preview_edit_totals(sale, [self._line(self.did, 10)], 50.0)
        self.assertEqual(850.0, prev["total"])
        with self.assertRaises(ValueError):
            self.db.preview_edit_totals(sale, [self._line(self.did, 10)], 99999.0)

    def test_missing_sale_is_refused(self):
        with self.assertRaises(ValueError):
            self.db.preview_edit_totals(None, [self._line(self.did, 1)])


if __name__ == "__main__":
    unittest.main(verbosity=2)

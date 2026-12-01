# -*- coding: utf-8 -*-
"""v6.52 - أعمدة الفاتورة: الكمية وسعر الوحدة والإجمالي لازم يفضلوا ظاهرين."""
import os
import shutil
import sys
import tempfile
import time
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
HERE = os.path.dirname(os.path.abspath(__file__))
APP = os.path.abspath(os.path.join(HERE, ".."))
sys.path.insert(0, APP)

from PySide6.QtWidgets import QApplication  # noqa: E402

QAPP = QApplication.instance() or QApplication([])
NEEDED = ("الدواء", "الكمية", "سعر الوحدة (ج.م)", "الإجمالي (ج.م)")


def pump(seconds=0.3):
    end = time.time() + seconds
    while time.time() < end:
        QAPP.processEvents()
        time.sleep(0.01)


class CartFitV652(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from database import DB
        import main as M

        cls.work = tempfile.mkdtemp(prefix="v652_")
        cls.db = DB(path=os.path.join(cls.work, "t.db"))
        cls.db.add_drug({
            "trade_en": "panadol extra 24 tablets", "trade_ar": "بادول اكسترا",
            "scientific": "paracetamol", "form": "Tabs", "strength": "500mg",
            "strips_per_box": 2, "tablets_per_strip": 12,
            "buy_price": 18, "sell_price": 36, "barcode": "6220000000017",
        })
        cls.win = M.App(cls.db, {"username": "admin", "role": "admin"})
        cls.win.show()
        pump(0.2)
        cls.win._ensure_tab(1)
        cls.win.stackedWidget.setCurrentIndex(1)
        pump(0.4)

    @classmethod
    def tearDownClass(cls):
        try:
            cls.win.close()
            cls.db.close()
        finally:
            shutil.rmtree(cls.work, ignore_errors=True)

    def _fit_at(self, w, h):
        win = self.win
        win.resize(w, h)
        pump(0.6)
        return win.tree_cart

    def _visible(self, table):
        return [table.horizontalHeaderItem(c).text()
                for c in range(table.columnCount()) if not table.isColumnHidden(c)]

    def test_numbers_stay_visible_at_1200(self):
        t = self._fit_at(1200, 800)
        vis = self._visible(t)
        for head in NEEDED:
            self.assertIn(head, vis, "العمود %r مش ظاهر عند 1200: %r" % (head, vis))
        total = sum(t.columnWidth(c) for c in range(t.columnCount()) if not t.isColumnHidden(c))
        self.assertLessEqual(total, t.viewport().width(),
                             "أعمدة الفاتورة أوسع من الكارت فالسعر بيتقص")

    def test_numbers_stay_visible_at_1366(self):
        t = self._fit_at(1366, 768)
        vis = self._visible(t)
        for head in NEEDED:
            self.assertIn(head, vis, "العمود %r مش ظاهر عند 1366: %r" % (head, vis))
        total = sum(t.columnWidth(c) for c in range(t.columnCount()) if not t.isColumnHidden(c))
        self.assertLessEqual(total, t.viewport().width())

    def test_least_important_columns_are_the_ones_dropped(self):
        t = self._fit_at(1200, 800)
        vis = self._visible(t)
        self.assertNotIn("عربي", vis, "عربي لازم يكون أول عمود يتشال عند الضيق")
        self.assertIn("الكمية", vis)

    def test_all_columns_come_back_on_a_wide_window(self):
        t = self._fit_at(1900, 1000)
        vis = self._visible(t)
        self.assertIn("عربي", vis, "عربي المفروض يرجع لما المساحة تكفي: %r" % (vis,))


if __name__ == "__main__":
    unittest.main()

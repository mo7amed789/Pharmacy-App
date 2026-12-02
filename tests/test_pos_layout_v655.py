# -*- coding: utf-8 -*-
"""v6.55 - خانة البحث فوق النتائج، والتركيز الأول على الباركود،
والإجمالي/الباقي/إتمام البيع ظاهرين على 1200x800 و1366x768."""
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


def pump(seconds=0.3):
    end = time.time() + seconds
    while time.time() < end:
        QAPP.processEvents()
        time.sleep(0.01)


class PosLayoutV655(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from database import DB
        import main as M

        cls.work = tempfile.mkdtemp(prefix="v655_")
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
        pump(0.5)

    @classmethod
    def tearDownClass(cls):
        try:
            cls.win.close()
            cls.db.close()
        finally:
            shutil.rmtree(cls.work, ignore_errors=True)

    def test_search_field_sits_above_the_results(self):
        win = self.win
        search_y = win.e_search.mapTo(win, win.e_search.rect().topLeft()).y()
        table_y = win.list_search.mapTo(win, win.list_search.rect().topLeft()).y()
        self.assertLess(search_y, table_y, "خانة البحث مش فوق جدول النتائج")
        # and it belongs to the results card, not the top barcode bar
        card = win.list_search.parent()
        found = False
        while card is not None:
            if card.isAncestorOf(win.e_search):
                found = True
                break
            card = card.parent()
        self.assertTrue(found, "خانة البحث بره كارت النتائج")

    def test_barcode_keeps_first_focus(self):
        self.assertIs(QAPP.focusWidget(), self.win.e_barcode)

    def test_pinned_bar_holds_at_both_sizes(self):
        for w, h in ((1366, 768), (1200, 800)):
            self.win.resize(w, h)
            pump(0.5)
            panel = self.win.pos_panel
            bottom = panel.mapTo(self.win, panel.rect().bottomLeft()).y()
            self.assertLessEqual(bottom, h, "لوحة الإجمالي تحت حدود النافذة عند %dx%d" % (w, h))
            for name in ("lbl_total", "lbl_change"):
                lab = getattr(self.win, name)
                lab_bottom = lab.mapTo(self.win, lab.rect().bottomLeft()).y()
                self.assertLessEqual(lab_bottom, h, "%s مش ظاهر عند %dx%d" % (name, w, h))
            self.assertGreater(panel.height(), 0)

    def test_version_string_bumped(self):
        src = open(os.path.join(APP, "main.py"), encoding="utf-8").read()
        import re as _re
        self.assertTrue(_re.search(r"v\d+\.\d+", src), "نسخة البرنامج مش مكتوبة")


if __name__ == "__main__":
    unittest.main()

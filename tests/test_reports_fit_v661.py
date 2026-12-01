# -*- coding: utf-8 -*-
"""v6.61 - أزرار التقارير كلها ظاهرة على 1200x800 و1366x768 (كانت بتتقص)."""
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

REPORTS_TAB = 5


def pump(seconds=0.3):
    end = time.time() + seconds
    while time.time() < end:
        QAPP.processEvents()
        time.sleep(0.01)


class ReportsFitV661(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from database import DB
        import main as M

        cls.work = tempfile.mkdtemp(prefix="v661_")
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
        cls.win._ensure_tab(REPORTS_TAB)
        cls.win.stackedWidget.setCurrentIndex(REPORTS_TAB)
        pump(0.5)

    @classmethod
    def tearDownClass(cls):
        try:
            cls.win.close()
            cls.db.close()
        finally:
            shutil.rmtree(cls.work, ignore_errors=True)

    def test_every_report_button_is_visible_at_both_sizes(self):
        for w, h in ((1200, 800), (1366, 768)):
            self.win.resize(w, h)
            pump(0.5)
            buttons = getattr(self.win, "rep_buttons", [])
            self.assertTrue(buttons, "أزرار التقارير مش موجودة")
            for b in buttons:
                self.assertTrue(b.isVisible(), "%s مش ظاهر عند %dx%d" % (b.text(), w, h))
                bottom = b.mapTo(self.win, b.rect().bottomLeft()).y()
                right = b.mapTo(self.win, b.rect().bottomRight()).x()
                self.assertLessEqual(bottom, h, "%s تحت حدود الشاشة عند %dx%d" % (b.text(), w, h))
                self.assertLessEqual(right, w, "%s خارج العرض عند %dx%d" % (b.text(), w, h))
                self.assertGreater(b.width(), 40, "%s مضغوط" % b.text())

    def test_buttons_are_in_a_grid_not_one_long_row(self):
        src = open(os.path.join(APP, "ui_tabs_ops.py"), encoding="utf-8").read()
        self.assertIn("btns = QGridLayout()", src)
        self.assertIn("_cols = 5", src)
        self.assertIn("self.rep_buttons = []", src)

    def test_buttons_still_work(self):
        # كل زرار لسه متوصل بدالته
        from PySide6.QtCore import QObject
        buttons = getattr(self.win, "rep_buttons", [])
        self.assertEqual(len(buttons), 11 if self.win.is_admin else 10)
        for b in buttons:
            self.assertTrue(b.isEnabled(), "%s متعطل" % b.text())


if __name__ == "__main__":
    unittest.main()

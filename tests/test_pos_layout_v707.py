# -*- coding: utf-8 -*-
"""v7.07 — POS polish: the search box owns its row, the barcode field keeps
its button beside it, the results table shows four rows instead of two, and
the narrow (stacked) layout stops overlapping.

The numbers in the docstrings are what the screenshots showed before this
batch: at 1366x768 the results table was 110px (two rows), the barcode field
stretched to ~915px with «إضافة بالباركود» at the far edge, and at 1024x600
the two cards of the stacked splitter drew on top of each other.
"""
import os
import re
import shutil
import sys
import tempfile
import time
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
HERE = os.path.dirname(os.path.abspath(__file__))
APP = os.path.abspath(os.path.join(HERE, ".."))
sys.path.insert(0, APP)

from PySide6.QtCore import QRect, Qt  # noqa: E402
from PySide6.QtWidgets import QApplication, QPushButton  # noqa: E402

QAPP = QApplication.instance() or QApplication([])


def pump(seconds=0.3):
    end = time.time() + seconds
    while time.time() < end:
        QAPP.processEvents()
        time.sleep(0.01)


class PosPolishV707(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from database import DB
        import main as M

        cls.work = tempfile.mkdtemp(prefix="v707_")
        cls.db = DB(path=os.path.join(cls.work, "t.db"))
        cls.drug_id = cls.db.add_drug({
            "trade_en": "panadol extra 24 tablets", "trade_ar": "بنادول اكسترا",
            "scientific": "paracetamol", "form": "Tabs", "strength": "500mg",
            "strips_per_box": 2, "tablets_per_strip": 12,
            "buy_price": 18, "sell_price": 36, "barcode": "6220000000017",
        })
        d = cls.db.get_drug(cls.drug_id)
        cls.db.conn.execute(
            "INSERT INTO batches (drug_id, batch_no, expiry, qty_units, buy_price_unit, created_at)"
            " VALUES (?,?,?,?,?,?)",
            (cls.drug_id, "B-2026", "2027-06-30", 600, 0.75, "2026-11-01T09:00:00"))
        cls.db.conn.commit()
        cls.win = M.App(cls.db, {"username": "admin", "role": "admin"})
        cls.win.show()
        pump(0.2)
        cls.win._ensure_tab(1)
        cls.win.stackedWidget.setCurrentIndex(1)
        pump(0.6)

    @classmethod
    def tearDownClass(cls):
        try:
            cls.win.close()
            cls.db.close()
        finally:
            shutil.rmtree(cls.work, ignore_errors=True)

    # ---------- the search row ----------
    def test_the_search_box_is_alone_in_its_row(self):
        """No separate «بحث بالاسم / المادة الفعالة:» label: it wrapped onto
        two lines and stole the width the cashier types into."""
        win = self.win
        layout = win.e_search.parentWidget().layout()
        row = None
        for i in range(layout.count()):
            item = layout.itemAt(i)
            if item.layout() is not None and item.layout().indexOf(win.e_search) >= 0:
                row = item.layout()
                break
        self.assertIsNotNone(row, "خانة البحث مش في صف لوحدها")
        self.assertEqual(row.count(), 2, "الصف فيه عناصر زيادة على الخانة وزر البحث")
        self.assertIs(row.itemAt(0).widget(), win.e_search,
                      "خانة البحث مش أول عنصر في الصف")
        # the meaning that the label carried now lives on the field itself
        self.assertIn("المادة الفعالة", win.e_search.placeholderText())
        self.assertIn("المادة الفعالة", win.e_search.accessibleName())

    def test_typing_filters_without_pressing_anything(self):
        win = self.win
        win.e_search.setText("panadol")
        pump(0.6)          # 120 ms debounce, then the query
        self.assertGreaterEqual(win.list_search.rowCount(), 1)
        win.e_search.setText("zzzz-nothing")
        pump(0.6)
        # the v6.60 empty-state row is the only thing left
        self.assertEqual(win.list_search.rowCount(), 1)
        win.e_search.clear()
        pump(0.4)

    # ---------- the barcode bar ----------
    def test_the_scan_button_sits_beside_the_barcode_field(self):
        win = self.win
        win.resize(1366, 768)
        pump(0.5)
        self.assertLessEqual(win.e_barcode.width(), 400,
                             "خانة الباركود لسه بعرض الشاشة")
        card = win.e_barcode.parentWidget()
        btn = None
        for b in card.findChildren(QPushButton):
            if b.text() == "إضافة بالباركود":
                btn = b
                break
        self.assertIsNotNone(btn, "زر «إضافة بالباركود» مش موجود")
        gap = abs(win.e_barcode.mapTo(win, win.e_barcode.rect().bottomLeft()).x()
                  - btn.mapTo(win, btn.rect().bottomRight()).x())
        self.assertLessEqual(gap, 24,
                             "زر الإضافة بعيد عن خانة الباركود بـ%dpx" % gap)

    # ---------- the results table ----------
    def test_the_results_table_shows_four_rows(self):
        win = self.win
        win.resize(1366, 768)
        pump(0.5)
        self.assertGreaterEqual(win.list_search.minimumHeight(), 150,
                                "جدول النتائج رجع لارتفاع صفين")
        # 4 rows of 34px + the header
        self.assertGreaterEqual(win.list_search.height(), 4 * 34)

    def test_the_alternatives_line_only_appears_when_it_has_something(self):
        win = self.win
        # a freshly opened POS has nothing selected, so the line must not
        # hold a whole empty row above the unit picker
        self.assertFalse(win.lbl_alt.isVisible(),
                         "سطر البدائل بياخد مساحة وهو فاضي")
        win.pos_add_selected(win.db.get_drug(self.drug_id))
        pump(0.4)
        self.assertTrue(win.lbl_alt.isVisible(), "سطر البدائل مش ظاهر بعد إضافة دواء")
        self.assertTrue(win.lbl_alt.text().strip())

    # ---------- the total stays on screen at every size ----------
    def test_the_total_and_the_results_never_overlap(self):
        win = self.win
        for w, h in ((1366, 768), (1200, 800), (1024, 600)):
            win.resize(w, h)
            pump(0.6)
            # the window enforces its own minimum height, so measure against
            # what it really is after the resize, not the number asked for
            real_h = win.height()
            panel_top = win.pos_panel.mapTo(win, win.pos_panel.rect().topLeft()).y()
            for name in ("lbl_total", "lbl_change"):
                lab = getattr(win, name)
                lab_bottom = lab.mapTo(win, lab.rect().bottomLeft()).y()
                self.assertLessEqual(lab_bottom, real_h,
                                     "%s مش ظاهر عند %dx%d" % (name, w, h))
            # the two cards of the splitter must never draw on top of each
            # other (that was the 1024x600 defect: overlapping cards)
            split = win._pos_split
            a, b = split.widget(0), split.widget(1)
            ra = QRect(a.mapTo(win, a.rect().topLeft()), a.size())
            rb = QRect(b.mapTo(win, b.rect().topLeft()), b.size())
            self.assertFalse(ra.intersects(rb),
                             "كارتين فوق بعض في POS عند %dx%d" % (w, h))
            # and the results table is at least partly inside the window
            self.assertLess(win.list_search.mapTo(win, win.list_search.rect().topLeft()).y(),
                            real_h, "جدول النتائج مش ظاهر عند %dx%d" % (w, h))

    def test_the_stacked_splitter_reserves_room_for_both_cards(self):
        win = self.win
        win.resize(1024, 600)
        pump(0.6)
        split = win._pos_split
        self.assertEqual(split.orientation(), Qt.Vertical)
        need = 0
        for i in range(split.count()):
            child = split.widget(i)
            if child is not None:
                need += child.minimumSizeHint().height()
        self.assertGreaterEqual(split.minimumHeight(), min(need, 480),
                                "الـsplitter الرأسي لسه بيسمح بالتراكب")

    def test_version_string_is_at_least_this_batch(self):
        """v7.09 fix: النسخة بتتغيّر كل دفعة، فالاختبار بيتأكد إنها 7.07 أو
        أحدث بدل ما يتعلّق برقم واحد ويكسر كل الدفعات اللي بعده."""
        src = open(os.path.join(APP, "main.py"), encoding="utf-8").read()
        m = re.search(r"صيدلية المؤسسة v(\d+)\.(\d+)", src)
        self.assertIsNotNone(m, "رقم الإصدار مش مكتوب في عنوان النافذة")
        self.assertGreaterEqual((int(m.group(1)), int(m.group(2))), (7, 7),
                                "رقم الإصدار رجع لتحت v7.07")


if __name__ == "__main__":
    unittest.main(verbosity=2)

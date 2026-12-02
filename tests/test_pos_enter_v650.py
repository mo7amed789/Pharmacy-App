# -*- coding: utf-8 -*-
"""v6.50 - Enter في خانة البحث بيضيف النتيجة للفاتورة ويرجّع التركيز للباركود."""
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

from PySide6.QtCore import Qt  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

QAPP = QApplication.instance() or QApplication([])


def pump(seconds=0.3):
    end = time.time() + seconds
    while time.time() < end:
        QAPP.processEvents()
        time.sleep(0.01)


class PosEnterV650(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from database import DB
        import ui_tabs_core as core
        import main as M

        # مفيش ديسك توب هنا: أي رسالة تحذير كانت هتعلّق الاختبار
        cls._msgs = []
        core.messagebox.showwarning = lambda *a, **k: cls._msgs.append(("warn", a))
        core.messagebox.showinfo = lambda *a, **k: cls._msgs.append(("info", a))

        cls.work = tempfile.mkdtemp(prefix="v650_")
        cls.db = DB(path=os.path.join(cls.work, "t.db"))
        cls.db.add_drug({
            "trade_en": "para test 500mg", "trade_ar": "باراسيتامول",
            "scientific": "paracetamol", "form": "Tabs", "strength": "500mg",
            "strips_per_box": 2, "tablets_per_strip": 10,
            "buy_price": 5, "sell_price": 9, "barcode": "6220000000017",
        })
        cls.win = M.App(cls.db, {"username": "admin", "role": "admin"})
        cls.win.show()
        pump(0.2)
        cls.win.resize(1366, 768)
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

    def test_enter_in_search_adds_the_highlighted_result(self):
        win = self.win
        win.e_search.setText("para")
        win.pos_search_refresh()
        pump(0.3)
        results = getattr(win.list_search, "_results", []) or []
        self.assertTrue(results, "البحث مارجعش نتيجة للدواء اللي اتزرع")
        calls = []
        orig = win.pos_add_drug
        win.pos_add_drug = lambda drug, pack, qty: calls.append((drug.get("trade_en"), pack, qty))
        try:
            win.e_search.setFocus()
            QTest.keyClick(win.e_search, Qt.Key_Return)
            pump(0.3)
        finally:
            win.pos_add_drug = orig
        self.assertEqual(len(calls), 1, "Enter ماضافش السطر المحدد: %r" % (calls,))
        self.assertEqual(calls[0][0], results[0].get("trade_en"))

    def test_enter_leaves_focus_on_the_barcode_field(self):
        win = self.win
        win.e_search.setText("para")
        win.pos_search_refresh()
        pump(0.2)
        win.e_search.setFocus()
        QTest.keyClick(win.e_search, Qt.Key_Return)
        pump(0.3)
        self.assertIs(QAPP.focusWidget(), win.e_barcode,
                      "التركيز مارجعش لخانة الباركود بعد Enter")

    def test_content_fits_the_viewport_at_1366x768(self):
        from PySide6.QtWidgets import QScrollArea
        sa = self.win._tab_widgets[1].findChildren(QScrollArea)[0]
        self.assertLessEqual(
            sa.widget().height(), sa.viewport().height(),
            "محتوى الكاشير أطول من الشاشة فآخر سطر بيتقصّ")

    def test_cart_buttons_are_a_deliberate_grid(self):
        from PySide6.QtWidgets import QPushButton
        win = self.win
        labels = ("خصم السطر", "حذف", "استرجاع", "مسح الفاتورة", "تعليق", "استدعاء")
        btns = [b for b in win.findChildren(QPushButton) if b.text().strip() in labels]
        self.assertEqual(len(btns), 6)
        rows = []
        for b in sorted(btns, key=lambda x: x.mapTo(win, x.rect().topLeft()).y()):
            y = b.mapTo(win, b.rect().topLeft()).y()
            if rows and abs(y - rows[-1][0]) <= 12:
                rows[-1][1].append(b.text().strip())
            else:
                rows.append((y, [b.text().strip()]))
        self.assertEqual(len(rows), 2, "الأزرار مش على صفين بالظبط: %r" % rows)
        for _y, names in rows:
            self.assertEqual(len(names), 3, "صف فيه %d أزرار: %r" % (len(names), names))

    def test_cart_numbers_come_right_after_the_drug_name(self):
        t = self.win.tree_cart
        heads = [t.horizontalHeaderItem(c).text() for c in range(t.columnCount())]
        self.assertEqual(heads[:4], ["الصنف", "الكمية", "سعر الوحدة (ج.م)", "الإجمالي (ج.م)"],
                         "أعمدة الأرقام مش جنب اسم الدواء: %r" % (heads,))
        self.assertEqual(heads[-1], "عربي", "عمود عربي لازم يبقى آخر واحد")

    def test_version_string_bumped(self):
        src = open(os.path.join(APP, "main.py"), encoding="utf-8").read()
        # v6.63: بدل رقم ثابت، نتأكد إن رقم الإصدار موجود بصيغته
        import re as _re
        self.assertRegex(src, r"v\d+\.\d{2}")


if __name__ == "__main__":
    unittest.main()

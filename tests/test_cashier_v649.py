# -*- coding: utf-8 -*-
"""v6.49 - كاشير: صف طريقة الدفع كامل، الإجمالي وإتمام البيع مثبّتين تحت
الشاشة، وأزرار الفاتورة بأسماء واضحة.

    xvfb-run -a python3 -m unittest discover -s tests -p "test_cashier_v649.py" -v
"""
import ast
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

from PySide6.QtWidgets import (  # noqa: E402
    QApplication, QRadioButton, QScrollArea, QLineEdit,
)
from qfluentwidgets import PushButton  # noqa: E402

QAPP = QApplication.instance() or QApplication([])

import ui_icons  # noqa: E402

PAY_LABELS = ("نقدي", "فيزا / كارت", "محفظة إلكترونية", "آجل (عميل)")
CART_BUTTONS = ("خصم السطر", "حذف", "استرجاع", "مسح الفاتورة", "تعليق", "استدعاء")


def pump(seconds=0.3):
    end = time.time() + seconds
    while time.time() < end:
        QAPP.processEvents()
        time.sleep(0.01)


class CashierV649(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from database import DB
        import main as M

        cls.work = tempfile.mkdtemp(prefix="v649_")
        cls.db = DB(path=os.path.join(cls.work, "t.db"))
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

    # ---------- طريقة الدفع ----------
    def test_payment_radios_are_qt_and_wide_enough(self):
        rbs = self.win.pos_panel.findChildren(QRadioButton)
        self.assertEqual([r.text() for r in rbs], list(PAY_LABELS))
        for r in rbs:
            need = r.fontMetrics().horizontalAdvance(r.text())
            self.assertGreaterEqual(
                r.minimumWidth(), need + 20,
                "راديو %r ممكن يتقص: أدنى عرض %d والنص %d" % (r.text(), r.minimumWidth(), need))

    def test_payment_radios_share_one_row_alone(self):
        rbs = self.win.pos_panel.findChildren(QRadioButton)
        ys = {r.y() for r in rbs}
        self.assertEqual(len(ys), 1, "أزرار طريقة الدفع مش على سطر واحد: %r" % ys)
        pay_y = ys.pop()
        # سطر المدفوع فوقها، مش معاها
        self.assertNotEqual(self.win.e_paid.y(), pay_y)

    def test_paid_field_placeholder_is_short_enough(self):
        self.assertEqual(self.win.e_paid.placeholderText(), "اتركه فارغاً")

    # ---------- الإجمالي مثبّت ----------
    def test_totals_panel_is_pinned_outside_the_scroll(self):
        parent = self.win.pos_panel.parent()
        while parent is not None:
            self.assertNotIsInstance(
                parent, QScrollArea,
                "لوحة الإجمالي رجعت جوه منطقة التمرير فتغيب عن الشاشة")
            parent = parent.parent()

    def test_totals_and_checkout_are_visible_at_1366x768(self):
        panel = self.win.pos_panel
        self.assertGreater(panel.height(), 0)
        self.assertGreater(panel.width(), 0)
        bottom = panel.mapTo(self.win, panel.rect().bottomLeft()).y()
        self.assertLessEqual(bottom, self.win.height(),
                             "لوحة الإجمالي نازلة تحت حدود النافذة")
        self.assertGreater(bottom, self.win.height() * 0.5,
                           "لوحة الإجمالي مش في آخر الشاشة")

    # ---------- أزرار الفاتورة ----------
    def test_cart_buttons_are_labelled_plainly(self):
        texts = {b.text() for b in self.win.pos_panel.parent().findChildren(PushButton)}
        texts |= {b.text() for b in self.win.findChildren(PushButton)}
        for want in CART_BUTTONS:
            self.assertTrue(
                any(t.strip() == want for t in texts),
                "الزرار %r مش موجود بالنص ده (الموجود: %r)" % (want, sorted(texts)))

    def test_no_emoji_in_cashier_labels(self):
        for w in self.win.findChildren(PushButton):
            self.assertFalse(ui_icons._EMOJI_RE.search(w.text()), w.text())


class SourceContractV649(unittest.TestCase):
    """الحماية من رجوع علّة قص أول حرف في الراديو."""

    def src(self, name):
        return open(os.path.join(APP, name), encoding="utf-8").read()

    def test_no_fluent_radiobutton_in_cashier(self):
        src = self.src("ui_tabs_core.py")
        tree = ast.parse(src)
        for node in ast.walk(tree):
            if isinstance(node, ast.Call):
                fn = node.func
                name = getattr(fn, "id", getattr(fn, "attr", ""))
                self.assertNotEqual(
                    name, "RadioButton",
                    "qfluentwidgets RadioButton بيقص أول حرف في RTL — استخدم QRadioButton")

    def test_version_string_present(self):
        self.assertRegex(self.src("main.py"), r"صيدلية المؤسسة v\d+\.")


if __name__ == "__main__":
    unittest.main()

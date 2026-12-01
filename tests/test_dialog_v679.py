# -*- coding: utf-8 -*-
"""v6.79 — شريط نافذة التنبيه والخطأ أحمر زي الشكل القديم.

المستخدم وّرانا صورة النافذة الأصلية: شريط أحمر فوق "مخزون غير كافٍ".
الإصلاح (v6.77) بيفضل زي ما هو، الشكل بس رجع للأصل:
  * warning + error: شريط أحمر (لون danger).
  * info / success / question: لونهم زي ما كان بالظبط.
  * الأيقونة بتفضل بلون نوعها (مثلث أصفر للتنبيه).
"""
import os
import sys
import time
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from PySide6.QtCore import Qt, QTimer
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QDialog, QFrame, QWidget

import ui_dialogs
import ui_theme

QAPP = QApplication.instance() or QApplication([])


def pump(seconds=0.2):
    end = time.time() + seconds
    while time.time() < end:
        QAPP.processEvents()
        time.sleep(0.01)


class _Host(QWidget):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("host")
        self.resize(900, 600)


def _strip_of(dlg):
    for w in dlg.findChildren(QFrame):
        if w.height() == 5 or w.maximumHeight() == 5:
            return w
    return None


class StripColorTests(unittest.TestCase):
    def setUp(self):
        self.host = _Host()
        self.host.show()
        pump(0.15)

    def tearDown(self):
        self.host.close()
        self.host.deleteLater()
        pump(0.05)

    def _danger(self, theme="dark", accent="teal"):
        return ui_theme.status_colors("danger", theme, accent)[0]

    def test_warning_and_error_use_the_red_strip(self):
        for theme in ("dark", "light"):
            ui_dialogs.set_theme(theme, "teal")
            red = self._danger(theme).lower()
            self.assertEqual(ui_dialogs._strip_color("warning").lower(), red,
                             "شريط التنبيه مش أحمر في ثيم %s" % theme)
            self.assertEqual(ui_dialogs._strip_color("error").lower(), red,
                             "شريط الخطأ مش أحمر في ثيم %s" % theme)
        ui_dialogs.set_theme("dark", "teal")

    def test_info_and_success_keep_their_own_colour(self):
        ui_dialogs.set_theme("dark", "teal")
        red = self._danger("dark").lower()
        self.assertNotEqual(ui_dialogs._strip_color("info").lower(), red)
        self.assertNotEqual(ui_dialogs._strip_color("success").lower(), red)
        # نفس اللون اللي كان قبل v6.79 بالظبط
        for kind, key in (("info", "info"), ("success", "success")):
            self.assertEqual(
                ui_dialogs._strip_color(kind).lower(),
                ui_theme.status_colors(key, "dark", "teal")[0].lower(),
            )

    def test_the_real_warning_dialog_paints_a_red_strip(self):
        """النافذة الفعلية (مش الدالة لوحدها): الشريط المرسوم أحمر."""
        ui_dialogs.set_theme("light", "teal")
        red = self._danger("light").lower()
        seen = {}

        def inspect():
            for d in QAPP.allWidgets():
                if isinstance(d, QDialog) and d.isVisible():
                    st = _strip_of(d)
                    seen["qss"] = st.styleSheet() if st is not None else "NO_STRIP"
                    seen["size"] = d.size().width(), d.size().height()
                    for b in d.findChildren(QWidget):
                        if b.__class__.__name__ in ("PrimaryPushButton", "QPushButton"):
                            QTest.mouseClick(b, Qt.LeftButton)
                            break
                    return
            seen["qss"] = "NO_DIALOG"

        QTimer.singleShot(300, inspect)
        ui_dialogs.showwarning("مخزون غير كافٍ",
                               "المخزون المتاح غير كافي لهذه الكمية.",
                               parent=self.host)
        pump(0.2)
        self.assertIn("qss", seen)
        self.assertNotEqual(seen["qss"], "NO_DIALOG")
        self.assertNotEqual(seen["qss"], "NO_STRIP")
        self.assertIn(red, seen["qss"].lower(), "الشريط المرسوم مش أحمر: %r" % seen["qss"])

    def test_error_dialog_is_red_and_still_closes(self):
        ui_dialogs.set_theme("dark", "teal")
        red = self._danger("dark").lower()
        seen = {}

        def inspect():
            for d in QAPP.allWidgets():
                if isinstance(d, QDialog) and d.isVisible():
                    st = _strip_of(d)
                    seen["qss"] = st.styleSheet() if st is not None else "NO_STRIP"
                    for b in d.findChildren(QWidget):
                        if b.__class__.__name__ in ("PrimaryPushButton", "QPushButton"):
                            QTest.mouseClick(b, Qt.LeftButton)
                            break
                    return

        QTimer.singleShot(300, inspect)
        ui_dialogs.showerror("خطأ", "حصل خطأ أثناء الحفظ.", parent=self.host)
        pump(0.2)
        self.assertIn(red, str(seen.get("qss", "")).lower())
        self.assertEqual(ui_dialogs._OPEN_DIALOGS, [])
        self.assertTrue(self.host.isEnabled())


if __name__ == "__main__":
    unittest.main(verbosity=2)

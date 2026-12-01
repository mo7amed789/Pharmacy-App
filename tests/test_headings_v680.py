# -*- coding: utf-8 -*-
"""v6.80 — كل العناوين على اليمين.

قاعدة المستخدم: "كل عناوين البرنامج على اليمين".

اختبارات هنا بتحرس حاجتين اتكسروا فعلاً:
  1. عنوان نافذة الرسالة: على اليمين، ملزوق في الأيقونة اللي على حرف
     النافذة (زي نافذة البرنامج القديمة)، والنص اللي تحته على اليمين.
  2. الشريط العلوي: اسم الصيدلية/المستخدم/الوردية (عناوين) على اليمين،
     وأزرار الشريط على الشمال.
"""
import os
import sys
import tempfile
import time
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from PySide6.QtCore import Qt, QTimer
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QDialog, QLabel, QWidget

import ui_dialogs

QAPP = QApplication.instance() or QApplication([])


def pump(seconds=0.2):
    end = time.time() + seconds
    while time.time() < end:
        QAPP.processEvents()
        time.sleep(0.01)


class _Host(QWidget):
    def __init__(self):
        super().__init__()
        self.resize(900, 600)


def _heading_and_icon(dlg):
    """عنوان النافذة (SubtitleLabel) والأيقونة (QLabel بخط أكبر)."""
    title = None
    icon = None
    for w in dlg.findChildren(QLabel):
        cls = w.__class__.__name__
        if cls == "SubtitleLabel" and title is None:
            title = w
        elif cls == "QLabel" and (w.text() or "").strip() in ("⚠️", "⛔", "ℹ️", "✅", "❓"):
            icon = w
    return title, icon


class HeadingTests(unittest.TestCase):
    def setUp(self):
        self.host = _Host()
        self.host.show()
        pump(0.15)

    def tearDown(self):
        self.host.close()
        self.host.deleteLater()
        pump(0.05)

    def test_dialog_title_is_on_the_right_next_to_the_icon(self):
        seen = {}

        def inspect():
            for d in QAPP.allWidgets():
                if isinstance(d, QDialog) and d.isVisible():
                    t, ico = _heading_and_icon(d)
                    seen["title"], seen["icon"], seen["dlg"] = t, ico, d
                    for b in d.findChildren(QWidget):
                        if b.__class__.__name__ in ("PrimaryPushButton", "QPushButton"):
                            QTest.mouseClick(b, Qt.LeftButton)
                            break
                    return

        QTimer.singleShot(300, inspect)
        ui_dialogs.showwarning("مخزون غير كافٍ", "المخزون المتاح غير كافي لهذه الكمية.",
                               parent=self.host)
        pump(0.2)
        t, ico, dlg = seen.get("title"), seen.get("icon"), seen.get("dlg")
        self.assertIsNotNone(t, "مفيش عنوان في النافذة")
        self.assertIsNotNone(ico, "مفيش أيقونة في النافذة")
        self.assertTrue(t.alignment() & Qt.AlignRight, "عنوان النافذة مش على اليمين")
        # العنوان على شمال الأيقونة، والأيقونة على حرف النافذة اليمين
        self.assertLess(t.geometry().right(), ico.geometry().left() + 1,
                        "العنوان مش ملزوق في الأيقونة")
        self.assertGreater(ico.geometry().right(), dlg.width() - 60,
                           "الأيقونة مش على حرف النافذة اليمين")
        # النص تحت العنوان على اليمين كمان
        body = [w for w in dlg.findChildren(QLabel)
                if w.__class__.__name__ == "BodyLabel"]
        self.assertTrue(body, "مفيش نص في النافذة")
        self.assertTrue(body[0].alignment() & Qt.AlignRight, "نص الرسالة مش على اليمين")


class TopBarTests(unittest.TestCase):
    def setUp(self):
        from database import DB
        import main as M

        self.work = tempfile.mkdtemp(prefix="heads680_")
        self.db = DB(path=os.path.join(self.work, "t.db"))
        self.db.set_setting("ui_theme", "light")
        self.win = M.App(self.db, {"username": "admin", "role": "admin"})
        try:
            self.win._update_qtimer.stop()
        except Exception:
            pass
        self.win._startup_update_check = lambda: None
        self.win._show_update_notice = lambda *a, **k: None
        self.win.setMinimumSize(1366, 768)
        self.win.resize(1366, 768)
        self.win.show()
        pump(0.7)

    def tearDown(self):
        self.win.close()
        self.win.deleteLater()
        pump(0.1)

    def test_topbar_headings_are_on_the_right(self):
        bar = self.win.topbar
        self.assertEqual(bar.layoutDirection(), Qt.RightToLeft,
                         "الشريط العلوي مش RTL")
        brand = self.win._lbl_brand
        self.assertGreater(brand.geometry().right(), bar.width() * 0.6,
                           "اسم الصيدلية مش على يمين الشريط")
        # أول عنوان (اسم الصيدلية) يمين أول زرار في الشريط
        btn = self.win.btn_theme
        self.assertGreater(brand.geometry().left(), btn.geometry().right(),
                           "أزرار الشريط مش على شمال العناوين")


if __name__ == "__main__":
    unittest.main(verbosity=2)

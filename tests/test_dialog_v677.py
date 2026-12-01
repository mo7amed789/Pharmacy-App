# -*- coding: utf-8 -*-
"""v6.77 — النوافذ المنبثقة مش بتوقف البرنامج.

كل اختبار هنا بيحرس حاجة واحدة: إن نافذة الرسالة بتتقفل وبترجّع التحكم
على طول، وإن مفيش قناع فاضل بيمنع الكاشير من الشاشة بعدها.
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
from PySide6.QtWidgets import QApplication, QDialog, QWidget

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
        self.setWindowTitle("host")
        self.resize(900, 600)


def _click_primary():
    for d in QAPP.topLevelWidgets() + [w for w in QAPP.allWidgets()]:
        if isinstance(d, QDialog) and d.isVisible():
            for b in d.findChildren(QWidget):
                if b.__class__.__name__ in ("PrimaryPushButton", "QPushButton"):
                    QTest.mouseClick(b, Qt.LeftButton)
                    return True
    return False


class DialogTests(unittest.TestCase):
    def setUp(self):
        self.host = _Host()
        self.host.show()
        pump(0.15)

    def tearDown(self):
        self.host.close()
        self.host.deleteLater()
        pump(0.05)

    def _run(self, fn, ticks, expect_result=None):
        """بتشغّل نافذة، بتضغط زرارها من مؤقت، وبترجّع النتيجة + العدّاد.

        العدّاد مؤقت مستقل شغال جوه أي حلقة أحداث — فلو وقف يبقى
        الحلقة اتقفلت أثناء النافذة (ده التعليق اللي بنمنعه).
        """
        out = {}
        hb = QTimer()
        hb.setInterval(10)
        hb.timeout.connect(lambda: ticks.__setitem__("n", ticks["n"] + 1))
        hb.start()

        def call():
            out["result"] = fn()

        QTimer.singleShot(0, call)
        QTimer.singleShot(250, _click_primary)
        end = time.time() + 3.0
        while time.time() < end and "result" not in out:
            QAPP.processEvents()
            time.sleep(0.01)
        hb.stop()
        return out.get("result")

    def test_each_kind_returns_and_leaves_no_mask(self):
        for kind in ("info", "warning", "error", "question"):
            ticks = {"n": 0}
            fn = {
                "info": lambda: ui_dialogs.showinfo("عنوان", "رسالة قصيرة", parent=self.host),
                "warning": lambda: ui_dialogs.showwarning("مخزون غير كافٍ", "المخزون المتاح غير كافي", parent=self.host),
                "error": lambda: ui_dialogs.showerror("خطأ", "حصل خطأ", parent=self.host),
                "question": lambda: ui_dialogs.askyesno("تأكيد", "متأكد؟", parent=self.host),
            }[kind]
            res = self._run(fn, ticks)
            self.assertIsNotNone(res, "النافذة (%s) معلّقتش ترجع" % kind)
            self.assertGreater(ticks["n"], 5, "حلقة الأحداث اتقفلت أثناء النافذة (%s)" % kind)
            pump(0.15)
            # مفيش أي نافذة فاضلة شغالة أو قناع شايل الشاشة
            self.assertEqual(ui_dialogs._OPEN_DIALOGS, [], "نافذة (%s) سابت نفسها مفتوحة" % kind)
            self.assertTrue(self.host.isEnabled(), "النافذة الأم فضلت معطّلة بعد (%s)" % kind)
            vis = [d for d in self.host.findChildren(QDialog) if d.isVisible()]
            self.assertEqual(vis, [], "نافذة (%s) فضلت ظاهرة بعد القفل" % kind)

    def test_second_dialog_while_one_is_open_does_not_nest(self):
        inner = {}

        def open_inner():
            # نافذة تانية جوه الأولى: لازم ترجع فوراً من غير ما تفتح
            started = time.time()
            inner["result"] = ui_dialogs.askyesno("تانية", "جوّه الأولى", parent=self.host)
            inner["elapsed"] = time.time() - started

        def first():
            QTimer.singleShot(120, open_inner)
            QTimer.singleShot(400, _click_primary)
            ui_dialogs.showwarning("أولى", "نافذة أولى", parent=self.host)

        QTimer.singleShot(0, first)
        end = time.time() + 3.0
        while time.time() < end and "elapsed" not in inner:
            QAPP.processEvents()
            time.sleep(0.01)
        self.assertIn("elapsed", inner, "النافذة الداخلية ما رجعتش — ده التعليق نفسه")
        self.assertLess(inner["elapsed"], 1.0, "النافذة الداخلية قعدت تنتظر (تعليق)")
        self.assertFalse(inner["result"])          # سؤال: الإجابة الافتراضية = لا
        self.assertTrue(self.host.isEnabled())

    def test_app_takes_input_after_a_dialog(self):
        ticks = {"n": 0}
        self._run(lambda: ui_dialogs.showwarning("ت", "رسالة", parent=self.host), ticks)
        pump(0.1)
        self.host.setFocus()
        self.assertTrue(self.host.isEnabled())


if __name__ == "__main__":
    unittest.main(verbosity=2)

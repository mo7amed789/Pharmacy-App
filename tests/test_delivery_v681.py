# -*- coding: utf-8 -*-
"""v6.81 — نافذة الطلبية الجديدة بقت أبسط: مفيش لصق رسالة واتساب.

المستخدم قال الرسالة طويلة ومش مفهومة غير للصيدلي، فشيلنا خانة اللصق
وزرار «حلّل الرسالة» وكل اللي بيغذّي الخانات من الرسالة. اللي فضل هو
اللي الكاشير عارفه: بيانات العميل في خاناتها، والصنف بالاسم أو بالباركود.
"""
import os
import shutil
import sys
import tempfile
import time
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

HERE = os.path.dirname(os.path.abspath(__file__))
SRC = os.path.abspath(os.path.join(HERE, ".."))
WORK = tempfile.mkdtemp(prefix="dlv681_ui_")
for _f in os.listdir(SRC):
    if _f.endswith((".py", ".html", ".js", ".png", ".ico", ".json")):
        try:
            shutil.copy(os.path.join(SRC, _f), os.path.join(WORK, _f))
        except Exception:
            pass
if os.path.isdir(os.path.join(SRC, "assets")):
    shutil.copytree(os.path.join(SRC, "assets"), os.path.join(WORK, "assets"), dirs_exist_ok=True)
sys.path.insert(0, WORK)
os.chdir(WORK)

from PySide6.QtCore import Qt, QTimer  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QApplication, QDialog, QLabel, QWidget  # noqa: E402

QAPP = QApplication.instance() or QApplication(sys.argv[:1])

import ui_dialogs  # noqa: E402
import automation  # noqa: E402
import remote_monitor  # noqa: E402

automation.Automation.start = lambda self: None
remote_monitor.Monitor.start = lambda self: None
ui_dialogs.showinfo = lambda *a, **k: None
ui_dialogs.showwarning = lambda *a, **k: None
ui_dialogs.showerror = lambda *a, **k: None
ui_dialogs.askyesno = lambda *a, **k: False

import delivery  # noqa: E402
import main as M  # noqa: E402
from database import DB  # noqa: E402

BARCODE = "6221234567890"


class NewOrderDialogTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.dir = tempfile.mkdtemp(prefix="dlv681_db_")
        cls.db = DB(path=os.path.join(cls.dir, "pharmacy.db"))
        cls.db.conn.execute(
            "INSERT INTO drugs (trade_ar, trade_en, sell_price, strips_per_box,"
            " tablets_per_strip, min_stock) VALUES ('بانادول','Panadol',35,2,10,0)")
        cls.db.conn.commit()
        cls.drug_id = cls.db.conn.execute(
            "SELECT id FROM drugs WHERE trade_en='Panadol'").fetchone()["id"]
        cls.db.conn.execute(
            "INSERT INTO barcodes (barcode, drug_id) VALUES (?,?)", (BARCODE, cls.drug_id))
        cls.db.conn.execute(
            "INSERT INTO batches (drug_id, batch_no, expiry, qty_units, buy_price_unit)"
            " VALUES (?,?,?,?,?)", (cls.drug_id, "B1", "2027-12-31", 200, 20))
        cls.db.conn.commit()
        cls.db.set_actor("admin", "test")
        cls.user = dict(cls.db.conn.execute(
            "SELECT * FROM users WHERE username='admin'").fetchone())
        cls.win = M.App(cls.db, cls.user)
        try:
            cls.win._live_timer.stop()
        except Exception:
            pass
        try:
            cls.win._update_qtimer.stop()
        except Exception:
            pass
        cls.win._startup_update_check = lambda: None
        cls.win._show_update_notice = lambda *a, **k: None
        cls.win.setMinimumSize(1200, 700)
        cls.win.show()
        # النافذة بتتنادى بـ exec() (حلقة أحداث جوه حلقة) — بنخليها تفتح
        # وتظهر وترجع على طول، فالتست بيفحصها من غير حلقة متداخلة.
        cls._orig_exec = QDialog.exec
        QDialog.exec = lambda self: (self.show(), 0)[1]

    @classmethod
    def tearDownClass(cls):
        try:
            QDialog.exec = cls._orig_exec
        except Exception:
            pass
        try:
            for t in cls.win.findChildren(QTimer):
                t.stop()
        except Exception:
            pass
        try:
            cls.win.close()
            cls.win.deleteLater()
        except Exception:
            pass
        QAPP.processEvents()
        cls.db.close()
        # PySide6 بيفشل وقت إغلاق البايثون لو ساب QObjects تتحصد بعدين
        # (Fatal Python error: none_dealloc) — بنحصدهم هنا والنافذة لسه حية.
        import gc
        cls.win = None
        gc.collect()
        QAPP.processEvents()

    def _pump(self, s=0.3):
        end = time.time() + s
        while time.time() < end:
            QAPP.processEvents()
            time.sleep(0.01)

    def _with_dialog(self, inspect):
        """بيفتح نافذة الطلبية الحقيقية، بيفحصها، وبعدين بيقفلها."""
        out = {}
        self.win.dlv_new_order()
        self._pump(0.3)
        dlg = None
        for d in self.win.findChildren(QDialog):
            if d.isVisible():
                dlg = d
                break
        self.assertIsNotNone(dlg, "نافذة الطلبية مفتتحتش")
        try:
            inspect(dlg, out)
        finally:
            dlg.reject()
            self._pump(0.15)
        self.assertFalse(dlg.isVisible(), "نافذة الطلبية معلّقتش تقفل")
        return out

    def _buttons(self, dlg):
        return [b for b in dlg.findChildren(QWidget)
                if b.__class__.__name__ in ("PushButton", "PrimaryPushButton")]

    def _texts(self, dlg):
        return "\n".join((w.text() or "") for w in dlg.findChildren(QLabel))

    def test_no_paste_box_and_no_analyse_button(self):
        def inspect(dlg, out):
            out["plain"] = [w for w in dlg.findChildren(QWidget)
                            if w.__class__.__name__ == "PlainTextEdit"]
            out["buttons"] = [b.text() for b in self._buttons(dlg)]
            out["labels"] = self._texts(dlg)

        out = self._with_dialog(inspect)
        self.assertEqual(out["plain"], [], "خانة اللصق لسه موجودة")
        self.assertFalse([t for t in out["buttons"] if "حلّل" in t],
                         "زرار «حلّل الرسالة» لسه موجود")
        self.assertNotIn("واتساب", out["labels"], "لسه فيه كلام عن رسالة الواتساب")

    def test_dialog_opens_with_customer_fields_and_item_row(self):
        def inspect(dlg, out):
            out["edits"] = len(dlg.findChildren(QWidget, ""))
            out["labels"] = self._texts(dlg)
            out["search"] = [w for w in dlg.findChildren(QWidget)
                             if w.__class__.__name__ == "SearchLineEdit"]
            out["buttons"] = [b.text() for b in self._buttons(dlg)]

        out = self._with_dialog(inspect)
        for lbl in ("العميل", "التليفون", "المنطقة", "العنوان"):
            self.assertIn(lbl, out["labels"], "خانة %s مش موجودة" % lbl)
        self.assertEqual(len(out["search"]), 1, "خانة البحث مش موجودة")
        self.assertTrue(any("أضف" in t for t in out["buttons"]))
        self.assertTrue(any("حفظ" in t for t in out["buttons"]))

    def test_scanning_a_barcode_adds_the_item(self):
        def inspect(dlg, out):
            s = [w for w in dlg.findChildren(QWidget)
                 if w.__class__.__name__ == "SearchLineEdit"][0]
            s.setText(BARCODE)
            b = [x for x in self._buttons(dlg) if "أضف" in x.text()][0]
            QTest.mouseClick(b, Qt.LeftButton)
            self._pump(0.2)
            out["labels"] = self._texts(dlg)
            out["rows"] = [t.rowCount() for t in dlg.findChildren(QWidget)
                           if t.__class__.__name__ == "TableWidget"]

        out = self._with_dialog(inspect)
        self.assertIn("بانادول", out["labels"], "الباركود مضافش الصنف")
        self.assertTrue(out["rows"] and out["rows"][0] == 1,
                        "الصنف مضافش في الجدول: %r" % (out["rows"],))

    def test_typing_a_name_still_adds_the_item(self):
        def inspect(dlg, out):
            s = [w for w in dlg.findChildren(QWidget)
                 if w.__class__.__name__ == "SearchLineEdit"][0]
            s.setText("بانادول")
            b = [x for x in self._buttons(dlg) if "أضف" in x.text()][0]
            QTest.mouseClick(b, Qt.LeftButton)
            self._pump(0.2)
            out["labels"] = self._texts(dlg)

        out = self._with_dialog(inspect)
        self.assertIn("بانادول", out["labels"], "البحث بالاسم اتكسر")

    def test_parser_still_in_the_codebase_but_unused_by_the_dialog(self):
        self.assertTrue(hasattr(delivery, "parse_whatsapp"),
                        "موديول التحليل اتشال — المفروض يفضل مكانه")
        with open(os.path.join(WORK, "ui_delivery.py"), encoding="utf-8") as fh:
            src = fh.read()
        self.assertNotIn("parse_whatsapp", src, "الواجهة لسه بتنادي المحلّل")


if __name__ == "__main__":
    unittest.main(verbosity=2)

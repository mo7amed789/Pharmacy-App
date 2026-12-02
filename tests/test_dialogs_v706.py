# -*- coding: utf-8 -*-
"""v7.06 — البرنامج ما يشتغلش في الخلفية والنافذة (popup) مفتوحة.

الشكوى اللي جاية من الصيدلية: «لما بتظهر أي نافذة البرنامج بيوقف».
السبب: النافذة المودال بتخلي حلقة الأحداث شغالة، فكانت بناية الصفحات
المؤجلة (صفحة كل 120 مللي) وتحديث كل 3 ثوانٍ بيكملوا تحتها — إعادة بناء
جداول وتمرير responsive على صفحة كاملة والنافذة مفتوحة قدام الكاشير.

الاختبار بيثبت:
  • وفيه نافذة مفتوحة: _prebuild_next مش بيبني صفحة (وبيعيد الجدولة).
  • بعد ما النافذة تتقفل: البناية بترجع تكمل عادي.
  • وفيه نافذة مفتوحة: _live_tick مش بيعمل تحديث ولا refresh.

Run: python3 tests/test_dialogs_v706.py
"""
import os
import sys
import tempfile
import time
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

HERE = os.path.dirname(os.path.abspath(__file__))
APP = os.path.abspath(os.path.join(HERE, ".."))
sys.path.insert(0, APP)

from PySide6.QtWidgets import QApplication, QDialog  # noqa: E402


def pump(app, seconds=0.05):
    end = time.time() + seconds
    while time.time() < end:
        app.processEvents()
        time.sleep(0.005)


class DialogBackgroundWorkTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])
        from database import DB
        import main as M
        cls.dir = tempfile.mkdtemp(prefix="dlg706_")
        cls.db = DB(path=os.path.join(cls.dir, "pharmacy.db"))
        cls.db.set_actor("admin")
        did = cls.db.add_drug({"trade_en": "Panadol", "strength": "500mg",
                               "form": "tab", "strips_per_box": 2,
                               "tablets_per_strip": 10, "buy_price": 10,
                               "sell_price": 40, "min_stock": 0})
        cls.db.conn.execute("INSERT INTO batches(drug_id,expiry,qty_units)"
                            " VALUES(?,?,?)", (did, "2030-12-31", 400))
        cls.db.conn.commit()
        cls.user = dict(cls.db.conn.execute(
            "SELECT * FROM users WHERE username='admin'").fetchone())
        cls.win = M.App(cls.db, cls.user)
        try:
            cls.win._live_timer.stop()
        except Exception:
            pass
        pump(cls.app, 0.1)

    @classmethod
    def tearDownClass(cls):
        try:
            cls.win.close()
        except Exception:
            pass
        cls.app.processEvents()

    def _modal(self):
        dlg = QDialog(self.win)
        dlg.setModal(True)
        dlg.show()
        pump(self.app, 0.05)
        return dlg

    def test_the_prebuild_waits_while_a_dialog_is_open(self):
        # جهّز قايمة صفحات لسه ما اتبنتش
        pending = [i for i in range(10) if not self.win._tab_built.get(i)]
        if not pending:
            self.skipTest("كل الصفحات مبنية في هذا التشغيل")
        self.win._prebuild_queue = list(pending)
        built_before = dict(self.win._tab_built)
        dlg = self._modal()
        try:
            self.win._prebuild_next()
            self.assertEqual(built_before, self.win._tab_built,
                             "الصفحة اتبنت والنافذة مفتوحة")
            self.assertEqual(pending, self.win._prebuild_queue,
                             "قايمة البناية اتغيّرت والنافذة مفتوحة")
        finally:
            dlg.reject()
            dlg.deleteLater()
            pump(self.app, 0.05)

    def test_the_prebuild_resumes_after_the_dialog_closes(self):
        pending = [i for i in range(10) if not self.win._tab_built.get(i)]
        if not pending:
            self.skipTest("كل الصفحات مبنية في هذا التشغيل")
        self.win._prebuild_queue = list(pending)
        self.win._prebuild_next()
        self.assertTrue(self.win._tab_built.get(pending[0]),
                        "البناية ما رجعتش بعد ما النافذة اتقفلت")

    def test_the_live_poll_does_nothing_while_a_dialog_is_open(self):
        calls = {"n": 0}
        original = self.win.refresh_dashboard

        def counted():
            calls["n"] += 1
            return original()

        self.win.refresh_dashboard = counted
        self.win._live_last_sale_id = -1      # أي تغيير هيبان كأنه جديد
        self.win._live_last_pending = -1
        dlg = self._modal()
        try:
            self.win._live_tick()
            self.assertEqual(0, calls["n"],
                             "الصفحة اتحدّثت والنافذة مفتوحة")
        finally:
            dlg.reject()
            dlg.deleteLater()
            pump(self.app, 0.05)
            self.win.refresh_dashboard = original


if __name__ == "__main__":
    unittest.main(verbosity=2)

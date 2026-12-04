# -*- coding: utf-8 -*-
"""v7.42 — فتح التابات بقى أسرع: الدليفري والإعدادات مش بيتبنوا وقت الضغطة.

اللي بيتأكد هنا:
  * الدليفري (10) والإعدادات (7) بقوا في آخر طابور البناء في الخلفية،
    والموبايل (9) فضل زي ما هو (بالطلب)؛
  * الدليفري بيملأ الجدول بعد ما الصفحة تظهر، مش جوه البناء؛
  * الإعدادات بتقرأ سجل التدقيق بعد ما الصفحة تظهر؛
  * الصفحة بتاخد ستايل الثيم وقت بنائها، مش أول ما تتفتح؛
  * وبالفعل بعد تشغيل البرنامج شوية، التابين اتبنوا في الخلفية.

Run: python3 tests/test_tab_speed_v742.py
Exit 0 only if ALL tests pass.
"""
import io
import os
import sys
import tempfile
import time
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

APP = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, APP)


def read(name):
    with io.open(os.path.join(APP, name), encoding="utf-8") as f:
        return f.read()


class TestTabSpeedSources(unittest.TestCase):
    def setUp(self):
        self.main = read("main.py")
        self.dlv = read("ui_delivery.py")
        self.sys_ = read("ui_tabs_system.py")

    def test_delivery_and_settings_join_prebuild_queue(self):
        self.assertIn("for i in (4, 6, 5, 8, 3, 1, 2, 10, 7)", self.main)

    def test_mobile_stays_on_demand(self):
        self.assertNotIn("for i in (4, 6, 5, 8, 3, 1, 2, 10, 7, 9)", self.main)
        self.assertNotIn("9, 10, 7", self.main)

    def test_heavy_pages_get_a_longer_gap(self):
        self.assertIn("900 if idx in (10, 7) else 120", self.main)

    def test_delivery_fill_is_deferred(self):
        self.assertIn("QTimer.singleShot(0, self.dlv_refresh)", self.dlv)
        # the old synchronous call at the end of build_delivery is gone
        self.assertNotIn("        self.dlv_load_settings()\n        self.dlv_refresh()\n", self.dlv)

    def test_settings_audit_read_is_deferred(self):
        self.assertIn("QTimer.singleShot(0, self.audit_refresh)", self.sys_)
        self.assertNotIn("        f.addWidget(c_au)\n        self.audit_refresh()\n", self.sys_)

    def test_page_is_styled_when_built(self):
        body = self.main.split("def _ensure_tab(self, idx):", 1)[1].split("def _prebuild_next", 1)[0]
        self.assertIn("self._stamp_theme_qss(page)", body)


class TestPrebuildActuallyBuildsThem(unittest.TestCase):
    """يشغّل البرنامج فعلاً ويتأكد إن التابين اتبنوا من غير ما حد يضغط."""

    def test_tabs_built_in_background(self):
        from PySide6.QtWidgets import QApplication
        from database import DB
        import main as M

        app = QApplication.instance() or QApplication(sys.argv[:1])
        d = tempfile.mkdtemp(prefix="tabspeed742_")
        db = DB(path=os.path.join(d, "pharmacy.db"))
        db.set_actor("admin")
        u = db.conn.execute("SELECT * FROM users WHERE role='admin' LIMIT 1").fetchone()
        w = M.App(db, {"username": u["username"], "role": u["role"]})
        for t in ("_live_timer", "_update_qtimer"):
            try:
                getattr(w, t).stop()
            except Exception:
                pass
        end = time.perf_counter() + 8.0
        while time.perf_counter() < end:
            app.processEvents()
            time.sleep(0.01)
        self.assertTrue(w._tab_built.get(10), "الدليفري ما اتبناش في الخلفية")
        self.assertTrue(w._tab_built.get(7), "الإعدادات ما اتبنتش في الخلفية")
        self.assertFalse(w._tab_built.get(9), "الموبايل المفروض يفضل بالطلب")
        # الصفحة اللي اتبنت في الخلفية لازم تكون واخدة ستايل الثيم
        page = w._tab_widgets[7]
        self.assertEqual(page.property("theme_qss_ver"), getattr(w, "_theme_qss_ver", 0))
        w.close()


if __name__ == "__main__":
    unittest.main(verbosity=2)

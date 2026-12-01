# -*- coding: utf-8 -*-
"""v6.53 - رمز الموبايل: مصدر واحد للشاشتين، مخفي افتراضياً، وزرار إظهار."""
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
MASK = "••••••"


def pump(seconds=0.3):
    end = time.time() + seconds
    while time.time() < end:
        QAPP.processEvents()
        time.sleep(0.01)


def make_app(work, role="admin", user="admin"):
    from database import DB
    import main as M
    db = DB(path=os.path.join(work, "t.db"))
    win = M.App(db, {"username": user, "role": role})
    win.show()
    pump(0.2)
    win.resize(1366, 768)
    return db, win


class PinV653(unittest.TestCase):
    def setUp(self):
        self.work = tempfile.mkdtemp(prefix="v653_")
        self.db, self.win = make_app(self.work)
        for idx in (7, 9):
            self.win._ensure_tab(idx)
        pump(0.4)

    def tearDown(self):
        try:
            self.win.close()
            self.db.close()
        finally:
            shutil.rmtree(self.work, ignore_errors=True)

    def test_both_screens_read_the_same_pin(self):
        pin = self.db.ensure_mobile_pin()
        self.win._pin_shown = True
        self.win._refresh_pin_labels()
        self.assertEqual(self.win.lbl_mobile_pin.text(), pin)
        self.assertIn(pin, self.win.lbl_settings_pin.text())

    def test_pin_is_masked_by_default(self):
        pin = self.db.ensure_mobile_pin()
        self.win._pin_shown = False
        self.win._refresh_pin_labels()
        self.assertEqual(self.win.lbl_mobile_pin.text(), MASK)
        self.assertIn(MASK, self.win.lbl_settings_pin.text())
        self.assertNotIn(pin, self.win.lbl_mobile_pin.text())
        self.assertNotIn(pin, self.win.lbl_settings_pin.text())

    def test_one_toggle_shows_it_on_both_screens(self):
        pin = self.db.ensure_mobile_pin()
        self.win.chk_show_pin_mobile.setChecked(True)
        pump(0.2)
        self.assertEqual(self.win.lbl_mobile_pin.text(), pin)
        self.assertIn(pin, self.win.lbl_settings_pin.text())
        self.assertTrue(self.win.chk_show_pin_settings.isChecked())
        self.win.chk_show_pin_settings.setChecked(False)
        pump(0.2)
        self.assertEqual(self.win.lbl_mobile_pin.text(), MASK)
        self.assertFalse(self.win.chk_show_pin_mobile.isChecked())

    def test_regenerating_updates_both_screens(self):
        self.win._pin_shown = True
        self.win._refresh_pin_labels()
        old = self.win.lbl_mobile_pin.text()
        new_pin = self.db.regenerate_mobile_pin()
        self.win._refresh_pin_labels()
        self.assertNotEqual(old, new_pin)
        self.assertEqual(self.win.lbl_mobile_pin.text(), new_pin)
        self.assertIn(new_pin, self.win.lbl_settings_pin.text())

    def test_no_clear_pin_in_the_settings_label_at_build_time(self):
        # لقطة الشاشة اللي المستخدم بعتها كانت بتطبع الرقم صريح
        pin = self.db.ensure_mobile_pin()
        src = open(os.path.join(APP, "ui_tabs_system.py"), encoding="utf-8").read()
        self.assertNotIn('"رمز الموبايل الحالي (PIN): %s" % self.mobile_pin()', src)
        self.assertIn("_refresh_pin_labels", src)
        self.assertNotIn(pin, self.win.lbl_settings_pin.text())


if __name__ == "__main__":
    unittest.main()

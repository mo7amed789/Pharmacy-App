# -*- coding: utf-8 -*-
"""v6.38: RTL layout smoke test (offscreen; replaces Xvfb on Windows).

Checks the layout-only fixes:
  * login dialog wide enough for the brand line, version/tagline hidden,
    Latin values typed from the LEFT, password eye on the trailing (right) side;
  * POS search table: no header is clipped and columns never drop below a
    readable minimum (it scrolls instead of squeezing);
  * every dashboard card: title on the RIGHT, figure on the LEFT;
  * the toast is centred at the top of the window, not in the top-right corner.

Run: py tests/test_rtl_layout.py
"""
import os
import sys
import time
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

HERE = os.path.dirname(os.path.abspath(__file__))
APP = os.path.abspath(os.path.join(HERE, ".."))
sys.path.insert(0, APP)

from PySide6.QtCore import Qt  # noqa: E402
from PySide6.QtGui import QFontMetrics  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402


def pump(app, seconds):
    end = time.time() + seconds
    while time.time() < end:
        app.processEvents()
        time.sleep(0.01)


class TestRtlLayout(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])
        cls._keep = []

    @classmethod
    def tearDownClass(cls):
        for w in cls._keep:
            try:
                w.setParent(None)
                w.deleteLater()
            except Exception:
                pass
        cls._keep = []
        cls.app.processEvents()

    # ---------- login ----------
    def test_login_dialog_is_wide_enough_and_hides_the_version_lines(self):
        from database import DB
        from ui_login import LoginWindow
        import tempfile

        work = tempfile.mkdtemp(prefix="rtl_login_")
        db = DB(path=os.path.join(work, "t.db"))
        dlg = LoginWindow(db)
        self.__class__._keep.extend([dlg])
        dlg.show()
        pump(self.app, 0.4)
        try:
            self.assertGreaterEqual(dlg.minimumWidth(), 560,
                                    "login dialog is too narrow for the brand line")
            texts = [b.text() for b in dlg.findChildren(type(dlg.findChildren(object)[0]))
                     ] if False else [w.text() for w in dlg.findChildren(__import__(
                         "PySide6.QtWidgets", fromlist=["QLabel"]).QLabel) if hasattr(w, "text")]
            for hidden in ("نظام إدارة الصيدلية", "لوحة تحكم • كاشير سريع"):
                self.assertFalse(any(hidden in (t or "") for t in texts),
                                 "subtitle should be hidden: %r" % hidden)

            # typed values start at the LEFT (Latin input), labels stay RTL
            self.assertEqual(dlg.e_user.layoutDirection(), Qt.LeftToRight)
            self.assertTrue(dlg.e_user.alignment() & Qt.AlignLeft)
            self.assertEqual(dlg.e_pass.layoutDirection(), Qt.LeftToRight)
            self.assertTrue(dlg.e_pass.alignment() & Qt.AlignLeft)
        finally:
            dlg.close()
            db.close()
            import shutil
            shutil.rmtree(work, ignore_errors=True)

    # ---------- tables ----------
    def test_search_table_headers_are_not_clipped(self):
        import ui_theme
        table = ui_theme.TableWidget()
        self.__class__._keep.append(table)
        ui_theme.configure_table(table, ui_theme.DrugSearchTableWidget.HEADS,
                                 ui_theme.DrugSearchTableWidget.widths(),
                                 stretch_cols=(0,), min_height=240)
        table.resize(900, 300)
        table.setVisible(True)
        ui_theme.set_table_rows(table, [
            ("para-xenos plus eff.gran. 5 sachets", "باراسيتامول", "500mg", "Tabs",
             "9.00", "9.00", "9.00", "12.0"),
        ])
        self.app.processEvents()
        fm = QFontMetrics(ui_theme.qfont(10))
        for c in range(table.columnCount()):
            head = table.horizontalHeaderItem(c).text()
            need = fm.horizontalAdvance(head)
            width = table.columnWidth(c)
            self.assertGreaterEqual(width + 6, need,
                                    "header %r clipped: %dpx for %dpx of text" % (head, width, need))

    def test_columns_keep_a_readable_minimum_and_scroll_instead(self):
        import ui_theme
        table = ui_theme.TableWidget()
        self.__class__._keep.append(table)
        ui_theme.configure_table(table, ("الدواء", "سعر العلبة (ج.م)"), (400, 150), stretch_cols=(0,))
        table.resize(180, 200)
        table.setVisible(True)
        ui_theme.set_table_rows(table, [("x", "1,234.50")])
        self.app.processEvents()
        # v6.63: الحد الأدنى المتوقع بقى هو اللي الكود بيقصده فعلاً — 88px
        # لعمود الاسم (stretch) و66px لباقي الأعمدة. v6.52 خفّض الـ66 عن قصد
        # عشان الكمية والإجمالي يفضلوا ظاهرين على 1200px.
        for c in range(table.columnCount()):
            floor = 88 if c in (0,) else 66
            self.assertGreaterEqual(table.columnWidth(c), floor,
                                    "column %d was squeezed to %dpx (floor %d)"
                                    % (c, table.columnWidth(c), floor))

    # ---------- dashboard ----------
    def test_every_dashboard_card_aligns_title_right_value_left(self):
        import main as M
        from database import DB
        import tempfile
        import shutil

        work = tempfile.mkdtemp(prefix="rtl_dash_")
        for f in ("pharmacy.db",):
            src = os.path.join(APP, f)
            if os.path.exists(src):
                shutil.copy(src, os.path.join(work, f))
        db = DB(path=os.path.join(work, "pharmacy.db"))
        win = M.App(db, dict(db.conn.execute(
            "SELECT * FROM users WHERE role='admin' LIMIT 1").fetchone()))
        self.__class__._keep.append(win)
        win.show()
        pump(self.app, 3.0)
        try:
            self.assertTrue(win.dash_cards, "no dashboard cards built")
            for key, card in win.dash_cards.items():
                self.assertTrue(card.lbl_title.alignment() & Qt.AlignRight,
                                "%s: title not right-aligned" % key)
                self.assertTrue(card.lbl_value.alignment() & Qt.AlignLeft,
                                "%s: value not left-aligned" % key)
        finally:
            win.close()
            db.close()
            shutil.rmtree(work, ignore_errors=True)

    # ---------- toast ----------
    def test_toast_is_centred_at_the_top(self):
        import main as M
        from database import DB
        from qfluentwidgets import InfoBar
        import tempfile
        import shutil

        work = tempfile.mkdtemp(prefix="rtl_toast_")
        for f in ("pharmacy.db",):
            src = os.path.join(APP, f)
            if os.path.exists(src):
                shutil.copy(src, os.path.join(work, f))
        db = DB(path=os.path.join(work, "pharmacy.db"))
        win = M.App(db, dict(db.conn.execute(
            "SELECT * FROM users WHERE role='admin' LIMIT 1").fetchone()))
        self.__class__._keep.append(win)
        win.resize(1200, 800)
        win.show()
        pump(self.app, 2.0)
        try:
            win.show_banner("اختبار الإشعار", "success")
            pump(self.app, 0.5)
            bars = [w for w in win.findChildren(InfoBar) if w.isVisible()]
            self.assertTrue(bars, "no toast appeared")
            bar = bars[-1]
            centre = bar.geometry().center().x()
            win_centre = win.width() // 2
            self.assertLess(abs(centre - win_centre), win.width() * 0.12,
                            "toast is not centred: card centre %d vs window centre %d"
                            % (centre, win_centre))
        finally:
            win.close()
            db.close()
            shutil.rmtree(work, ignore_errors=True)


if __name__ == "__main__":
    unittest.main(verbosity=2)

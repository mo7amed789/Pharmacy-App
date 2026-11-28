# -*- coding: utf-8 -*-
"""v6.33: theme switching must stay cheap.

A theme switch used to (a) restyle every registered Fluent widget twice —
once for setTheme, once for setThemeColor — and (b) re-apply the window
stylesheet over the whole FluentWindow, which re-polishes every widget in it.

These are static + behavioural checks, no screen needed:
  * apply_qt_theme sets both Fluent values and then restyles exactly ONCE,
    with lazy=True;
  * the main window no longer gets a window-wide stylesheet; pages are
    stamped individually (main.py has no `self.setStyleSheet(window_qss)`);
  * a theme switch does not rebuild the inventory table when another tab
    is open.

Run: py tests/test_theme_apply.py
"""
import ast
import os
import sys
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

HERE = os.path.dirname(os.path.abspath(__file__))
APP = os.path.abspath(os.path.join(HERE, ".."))
sys.path.insert(0, APP)

MAIN = os.path.join(APP, "main.py")
UI_THEME = os.path.join(APP, "ui_theme.py")


class TestThemeSwitchCost(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with open(MAIN, encoding="utf-8") as fh:
            cls.main_src = fh.read()
        cls.main_tree = ast.parse(cls.main_src)

    def test_fluent_restyle_runs_once_per_switch(self):
        from PySide6.QtWidgets import QApplication
        from qfluentwidgets.common import style_sheet
        import ui_theme

        # apply_qt_theme touches QApplication (font/direction): no app, no test.
        app = QApplication.instance() or QApplication([])

        calls = []
        real = style_sheet.updateStyleSheet

        def spy(lazy=False):
            calls.append(lazy)

        style_sheet.updateStyleSheet = spy
        try:
            ui_theme.apply_qt_theme(app, "light", "teal", 0)
            ui_theme.apply_qt_theme(app, "dark", "teal", 0)
        finally:
            style_sheet.updateStyleSheet = real
        self.assertEqual(calls, [True, True],
                         "one lazy restyle per theme application: %r" % (calls,))

    def test_window_stylesheet_is_not_applied_to_the_whole_window(self):
        self.assertNotIn("self.setStyleSheet(ui_theme.window_qss", self.main_src)
        self.assertNotIn("self.setStyleSheet(ui_theme.window_qss(theme_name", self.main_src)

    def test_pages_are_stamped_per_page(self):
        methods = {n.name for c in ast.walk(self.main_tree)
                   if isinstance(c, ast.ClassDef) and c.name == "App"
                   for n in c.body if isinstance(n, ast.FunctionDef)}
        for name in ("_stamp_theme_qss", "_refresh_after_theme",
                     "_refresh_if_theme_stale"):
            self.assertIn(name, methods)

    def test_one_notification_per_theme_action(self):
        """v6.34: the switch popped the same toast twice."""
        seg = None
        for cls in [n for n in ast.walk(self.main_tree) if isinstance(n, ast.ClassDef)]:
            for fn in cls.body:
                if isinstance(fn, ast.FunctionDef) and fn.name == "_refresh_after_theme":
                    seg = ast.get_source_segment(self.main_src, fn)
        self.assertIn("toast=False", seg)
        # customization reuses apply_theme_now; it must not double-notify
        self.assertIn("notify=False", self.main_src)

    def test_theme_change_does_not_rebuild_every_table(self):
        seg = None
        for cls in [n for n in ast.walk(self.main_tree) if isinstance(n, ast.ClassDef)]:
            for fn in cls.body:
                if isinstance(fn, ast.FunctionDef) and fn.name == "_refresh_after_theme":
                    seg = ast.get_source_segment(self.main_src, fn)
        self.assertIsNotNone(seg)
        # both refreshes must be behind a "current tab is ..." condition
        self.assertIn("_current_tab_index", seg)
        self.assertIn("_theme_stale_tabs", seg)


if __name__ == "__main__":
    unittest.main(verbosity=2)

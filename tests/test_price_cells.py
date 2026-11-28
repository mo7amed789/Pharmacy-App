# -*- coding: utf-8 -*-
"""v6.37: prices must be fully readable in tables.

Before this, a price cell held money() ("1,234.50 ج.م") inside a 90px column,
so Qt elided it to "1,234.… ج.م" and the user could not read the amount. The
currency moved into the column header, cells carry the whole number, numeric
columns keep the width they need, and long values carry a tooltip.

Run: py tests/test_price_cells.py
"""
import os
import sys
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

HERE = os.path.dirname(os.path.abspath(__file__))
APP = os.path.abspath(os.path.join(HERE, ".."))
sys.path.insert(0, APP)

from PySide6.QtWidgets import QApplication  # noqa: E402
from PySide6.QtGui import QFontMetrics  # noqa: E402
import ui_theme  # noqa: E402


class TestPriceCells(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])
        cls._widgets = []

    @classmethod
    def tearDownClass(cls):
        # Widgets must be destroyed while Qt is still alive: letting Python
        # collect them after QApplication teardown segfaults the interpreter.
        for w in cls._widgets:
            try:
                w.setParent(None)
                w.deleteLater()
            except Exception:
                pass
        cls._widgets = []
        cls.app.processEvents()

    def make_table(self, headers, widths, stretch=()):
        table = ui_theme.TableWidget()
        ui_theme.configure_table(table, headers, widths, stretch_cols=stretch)
        self.__class__._widgets.append(table)
        return table

    def test_cell_text_has_no_currency(self):
        self.assertEqual(ui_theme.price_cell(1234.5), "1,234.50")
        self.assertEqual(ui_theme.price_cell(0), "0.00")
        self.assertEqual(ui_theme.price_cell(None), "0.00")
        self.assertNotIn("ج.م", ui_theme.price_cell(10_000_000))

    def test_search_table_headers_carry_the_currency(self):
        heads = ui_theme.DrugSearchTableWidget.HEADS
        for col, name in ((4, "سعر العلبة"), (5, "سعر الشريط"), (6, "سعر الحبة")):
            self.assertIn(name, heads[col])
            self.assertIn("ج.م", heads[col], "currency must be in the header: %s" % heads[col])

    def test_numeric_column_keeps_the_width_it_needs(self):
        table = self.make_table(("الدواء", "سعر (ج.م)"), (240, 90), stretch=(0,))
        table.resize(1000, 200)
        table.setVisible(True)
        value = "1,234,567.00"
        ui_theme.set_table_rows(table, [("دواء طويل الاسم هنا", value)])
        self.app.processEvents()
        need = QFontMetrics(ui_theme.qfont(10)).horizontalAdvance(value)
        width = table.columnWidth(1)
        self.assertGreaterEqual(width + 6, need,
                                "price column %dpx cannot show %r (needs %dpx)" % (width, value, need))

    def test_extreme_price_falls_back_to_the_tooltip(self):
        """A price too long for any sane column is still reachable on hover."""
        table = self.make_table(("الدواء", "سعر (ج.م)"), (600, 90), stretch=(0,))
        table.resize(700, 200)
        table.setVisible(True)
        value = "10,000,000.00"
        ui_theme.set_table_rows(table, [("دواء", value)])
        self.app.processEvents()
        self.assertEqual(table.item(0, 1).toolTip(), value)

    def test_long_cell_text_gets_a_tooltip(self):
        table = self.make_table(("أ", "ب"), (200, 200))
        ui_theme.set_table_rows(table, [("1,234,567.00", "قصير")])
        self.assertEqual(table.item(0, 0).toolTip(), "1,234,567.00")
        self.assertEqual(table.item(0, 1).toolTip(), "")


if __name__ == "__main__":
    unittest.main(verbosity=2)

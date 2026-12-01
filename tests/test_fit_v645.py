"""v6.45 — every field shows its own text and fits the screen.

    python3 -m unittest discover -s tests -p "test_fit_v645.py" -v
"""
import os
import sys
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

HERE = os.path.dirname(os.path.abspath(__file__))
APP = os.path.abspath(os.path.join(HERE, ".."))
sys.path.insert(0, APP)

from PySide6.QtWidgets import (  # noqa: E402
    QApplication, QDialog, QLabel, QLineEdit, QScrollArea, QVBoxLayout, QWidget,
)
from qfluentwidgets import ComboBox, TableWidget  # noqa: E402

QAPP = QApplication.instance() or QApplication(sys.argv[:1])

import ui_theme  # noqa: E402

LONG_AR = "أموكسيسيلين + حمض الكلافولانيك ١ جم ١٤ قرص — أكياس"
LONG_EN = "amoxicillin + clavulanic acid 1000 mg 14 film coated tablets"


def pump(times=6):
    for _ in range(times):
        QApplication.processEvents()


class TableFitTest(unittest.TestCase):
    def setUp(self):
        self.table = TableWidget()
        ui_theme.configure_table(
            self.table,
            ("#", "الدواء", "المادة الفعالة", "التركيز", "الشكل", "السعر", "المخزون"),
            (40, 240, 200, 110, 90, 110, 90),
            stretch_cols=(1,),
            min_height=200,
        )
        self.table.resize(700, 380)
        pump()
        ui_theme.set_table_rows(self.table, [
            (1, LONG_EN, LONG_AR, "1gm", "Tablets", "210.00", "8.0"),
            (2, "concor 5 mg 30 f.c. tabs", "كونكور ٥ مجم ٣٠ قرص", "5mg", "Tablets", "72.00", "4.0"),
        ] * 6)
        pump()

    def tearDown(self):
        self.table.deleteLater()
        pump(2)

    def test_columns_never_exceed_the_viewport(self):
        """A right-to-left table that is wider than its viewport hides the first
        column; the widths must always add up to the space the table has."""
        total = sum(self.table.columnWidth(c) for c in range(self.table.columnCount()))
        avail = self.table.viewport().width()
        self.assertLessEqual(total, avail + 2,
                             "columns %d px in a %d px viewport" % (total, avail))

    def test_long_text_wraps_instead_of_eliding(self):
        self.assertTrue(self.table.wordWrap())
        # the drug-name cell keeps the whole text
        item = self.table.item(0, 1)
        self.assertEqual(item.text(), LONG_EN)

    def test_rows_grow_but_stay_compact(self):
        heights = [self.table.rowHeight(r) for r in range(self.table.rowCount())]
        self.assertTrue(all(30 <= h <= 52 for h in heights), heights)

    def test_squeezing_the_table_keeps_it_fitting(self):
        self.table.resize(520, 380)
        pump()
        total = sum(self.table.columnWidth(c) for c in range(self.table.columnCount()))
        self.assertLessEqual(total, self.table.viewport().width() + 2)


class FieldFitTest(unittest.TestCase):
    def test_labels_wrap_and_need_no_tooltip(self):
        root = QWidget()
        lab = QLabel(LONG_AR, root)
        lab.setWordWrap(False)
        ui_theme.install_text_fit(root)
        self.assertTrue(lab.wordWrap())
        # v6.47: النص بيلف كامل، فمش محتاج tooltip. الـtooltip الفاضي هو
        # اللي كان بيطلع مستطيل أسود فوق الكاشير.
        self.assertEqual(lab.toolTip(), "")

    def test_short_labels_are_left_alone(self):
        root = QWidget()
        lab = QLabel("المخزون", root)
        ui_theme.install_text_fit(root)
        self.assertFalse(lab.wordWrap())

    def test_input_keeps_its_full_value_in_a_tooltip(self):
        root = QWidget()
        edit = QLineEdit(root)
        edit.setText(LONG_EN)
        ui_theme.install_text_fit(root)
        self.assertEqual(edit.toolTip(), LONG_EN)
        # a placeholder is a value too: it must be readable on hover
        empty = QLineEdit(root)
        empty.setPlaceholderText("ابحث باسم الدواء أو المادة الفعالة")
        ui_theme.install_text_fit(root)
        self.assertEqual(empty.toolTip(), "ابحث باسم الدواء أو المادة الفعالة")

    def test_combo_tooltip_follows_the_selection(self):
        root = QWidget()
        cb = ComboBox(root)
        cb.addItems(["panadol extra 24 f.c. tabs", LONG_EN])
        ui_theme.install_text_fit(root)
        self.assertEqual(cb.toolTip(), "panadol extra 24 f.c. tabs")
        cb.setCurrentIndex(1)
        self.assertEqual(cb.toolTip(), LONG_EN)

    def test_install_is_safe_twice(self):
        root = QWidget()
        edit = QLineEdit(root)
        edit.setText(LONG_EN)
        ui_theme.install_text_fit(root)
        ui_theme.install_text_fit(root)
        self.assertEqual(edit.toolTip(), LONG_EN)


class DialogFitTest(unittest.TestCase):
    def test_a_wide_dialog_shrinks_to_the_screen_and_scrolls(self):
        screen = QAPP.primaryScreen().availableGeometry()
        dlg = QDialog()
        wide = QWidget(dlg)
        wide.setMinimumWidth(900)          # wider than the screen on purpose
        lay = QVBoxLayout(dlg)
        lay.addWidget(wide)
        lay.addWidget(QLabel(LONG_AR))
        ui_theme.fit_dialog_widget(dlg, 1000, 700)
        dlg.show()
        pump(10)
        try:
            # the content no longer dictates a width bigger than the screen,
            # and the dialog is capped to it (the offscreen platform reports the
            # pre-clamp geometry, a real display honours the cap)
            self.assertLessEqual(dlg.minimumSizeHint().width(), screen.width())
            self.assertLessEqual(dlg.maximumWidth(), screen.width())
            self.assertTrue(dlg.findChildren(QScrollArea), "content should be scrollable")
        finally:
            dlg.hide()
            dlg.deleteLater()
            pump(2)

    def test_a_small_dialog_is_left_as_it_is(self):
        dlg = QDialog()
        lay = QVBoxLayout(dlg)
        lay.addWidget(QLabel("تم"))
        ui_theme.fit_dialog_widget(dlg, 420, 260)
        dlg.show()
        pump(8)
        try:
            self.assertFalse(dlg.findChildren(QScrollArea))
        finally:
            dlg.hide()
            dlg.deleteLater()
            pump(2)


if __name__ == "__main__":
    unittest.main()

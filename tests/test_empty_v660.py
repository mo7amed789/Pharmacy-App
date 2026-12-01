# -*- coding: utf-8 -*-
"""v6.60 - الجداول الفاضية بتقول "لا توجد بيانات"، خطوة الهوت سبوت بترقيم
عربي مش قوس مقلوب، مفيش | جوه جملة، سطر الوردية بتاريخ مقروء،
وأسماء الأدوية في تاب AI بالعربي جنب الإنجليزي."""
import os
import sys
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
HERE = os.path.dirname(os.path.abspath(__file__))
APP = os.path.abspath(os.path.join(HERE, ".."))
sys.path.insert(0, APP)


class EmptyAndTextV660(unittest.TestCase):
    def test_empty_table_says_no_data(self):
        from PySide6.QtWidgets import QApplication
        from ui_theme import TableWidget, configure_table, set_table_rows, EMPTY_TABLE_TEXT
        qapp = QApplication.instance() or QApplication([])
        tree = TableWidget()
        configure_table(tree, ("أ", "ب", "ج"), (80, 80, 80))
        set_table_rows(tree, [])
        self.assertEqual(tree.rowCount(), 1)
        self.assertEqual(tree.item(0, 0).text(), EMPTY_TABLE_TEXT)
        qapp.processEvents()

    def test_non_empty_table_is_untouched(self):
        from PySide6.QtWidgets import QApplication
        from ui_theme import TableWidget, configure_table, set_table_rows
        qapp = QApplication.instance() or QApplication([])
        tree = TableWidget()
        configure_table(tree, ("أ", "ب"), (80, 80))
        set_table_rows(tree, [("x", "y"), ("z", "w")])
        self.assertEqual(tree.rowCount(), 2)
        self.assertEqual(tree.item(1, 0).text(), "z")
        qapp.processEvents()

    def test_numbered_step_uses_arabic_digits_not_a_bracket(self):
        src = open(os.path.join(APP, "ui_tabs_system.py"), encoding="utf-8").read()
        self.assertIn("١ - شغّل الهوت سبوت", src)
        self.assertNotIn("1) شغّل الهوت سبوت", src)

    def test_no_pipe_inside_prose(self):
        core = open(os.path.join(APP, "ui_tabs_core.py"), encoding="utf-8").read()
        ops = open(os.path.join(APP, "ui_tabs_ops.py"), encoding="utf-8").read()
        self.assertNotIn("(%s) | %s | المخزون", core)
        self.assertIn("(%s) • %s • المخزون", core)
        self.assertNotIn("وحدة/يوم | الاتجاه", ops)
        self.assertIn("وحدة/يوم • الاتجاه", ops)

    def test_shift_line_has_a_readable_date(self):
        ops = open(os.path.join(APP, "ui_tabs_ops.py"), encoding="utf-8").read()
        self.assertIn('ar_datetime(self.current_shift["opened_at"])', ops)

    def test_ai_table_has_arabic_names(self):
        ops = open(os.path.join(APP, "ui_tabs_ops.py"), encoding="utf-8").read()
        self.assertIn("SELECT id, trade_ar FROM drugs WHERE id IN", ops)
        self.assertIn('"%s %s" % (r["drug_name"], ar_names.get(int(r["drug_id"]), ""))', ops)


if __name__ == "__main__":
    unittest.main()

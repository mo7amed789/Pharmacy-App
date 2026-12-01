# -*- coding: utf-8 -*-
"""v6.58 - شريط علوي من غير إيموجي (كان بيطلع مربعات على ويندوز)،
ومربع تاريخ التقارير بيعرض يوم/شهر/سنة بدل التاريخ الخام."""
import os
import re
import sys
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
HERE = os.path.dirname(os.path.abspath(__file__))
APP = os.path.abspath(os.path.join(HERE, ".."))
sys.path.insert(0, APP)

EMOJI = re.compile("[\U0001F300-\U0001FAFF\u2600-\u27BF\uFE0F]")


class ToolbarV658(unittest.TestCase):
    def test_top_bar_labels_have_no_emoji(self):
        src = open(os.path.join(APP, "main.py"), encoding="utf-8").read()
        for needle in ('StrongBodyLabel("صيدلية المؤسسة")',
                       'self.lbl_top_user.setText("%s (%s)"',
                       'self.lbl_top_shift.setText("وردية #%d مفتوحة"',
                       'self.lbl_top_shift.setText("لا توجد وردية مفتوحة")',
                       'lay.addWidget(BodyLabel(name))'):
            self.assertTrue(needle in src, "ناقص: " + needle)
        # ولا إيموجي في ليبلات الشريط العلوي نفسها (الأزرار عندها أيقونات مرسومة)
        for line in src.splitlines():
            if ("lbl_top_" in line or "_lbl_brand" in line) and "setText" in line:
                self.assertEqual(EMOJI.findall(line), [], "إيموجي في: " + line[:80])

    def test_report_date_input_is_a_calendar_showing_day_first(self):
        src = open(os.path.join(APP, "ui_tabs_ops.py"), encoding="utf-8").read()
        self.assertIn('self.e_rep_date = LineEdit()', src)
        self.assertIn('self.e_rep_date.setText(ar_date(date.today().isoformat()))', src)
        self.assertIn('التاريخ (يوم-شهر-سنة)', src)
        # والاستعلامات كلها بتمر على _rep_day (اللي بيرجع ISO)
        self.assertEqual(src.count("day = self._rep_day()"), 5)
        self.assertIn("def _rep_day(self):", src)

    def test_rep_day_parses_both_formats(self):
        from PySide6.QtWidgets import QApplication, QWidget, QLineEdit
        import ui_tabs_ops as Ops
        qapp = QApplication.instance() or QApplication([])
        holder = QWidget()
        ed = QLineEdit()
        holder.e_rep_date = ed
        for typed, iso in (("05/12/2026", "2026-12-05"), ("5-12-2026", "2026-12-05"),
                           ("2026-12-05", "2026-12-05")):
            ed.setText(typed)
            self.assertEqual(Ops.OpsTabsMixin._rep_day(holder), iso, typed)


if __name__ == "__main__":
    unittest.main()

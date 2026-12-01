# -*- coding: utf-8 -*-
"""v6.57 - التاريخ والوقت بصيغة مقروءة (dd/mm/yyyy HH:MM) في كل الجداول والشاشات،
ومفيش إيموجي جوه خلايا الجداول (خط ويندوز بيرسمها مربعات فاضية)."""
import os
import re
import sys
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

HERE = os.path.dirname(os.path.abspath(__file__))
APP = os.path.abspath(os.path.join(HERE, ".."))
sys.path.insert(0, APP)

SOURCES = ("ui_tabs_core.py", "ui_tabs_ops.py", "ui_tabs_system.py", "main.py")


class DateTimeFormatV657(unittest.TestCase):
    def test_ar_date_and_ar_datetime_shapes(self):
        from app_helpers import ar_date, ar_datetime
        self.assertEqual(ar_date("2026-12-25"), "25/12/2026")
        self.assertEqual(ar_datetime("2026-12-25 09:05:33"), "25/12/2026 09:05")
        self.assertEqual(ar_datetime("2026-12-25T09:05:33"), "25/12/2026 09:05")
        self.assertEqual(ar_datetime("2026-12-25T09:05"), "25/12/2026 09:05")
        self.assertEqual(ar_datetime("2026-12-25"), "25/12/2026")
        self.assertEqual(ar_datetime(""), "")
        self.assertEqual(ar_datetime(None), "")

    def test_ar_datetime_never_leaks_iso(self):
        from app_helpers import ar_datetime
        for raw in ("2026-01-02 00:00:00", "2026-01-02T23:59:59", "2026-01-02T23:59"):
            out = ar_datetime(raw)
            self.assertNotIn("-", out, out)
            self.assertNotIn("T", out, out)

    def test_no_raw_iso_datetime_in_tables(self):
        # الشرط: مفيش خلية تاريخ بتتبني بـ replace("T", " ") أو strftime بالثواني
        offenders = []
        for name in SOURCES:
            src = open(os.path.join(APP, name), encoding="utf-8").read()
            for m in re.finditer(r'\.replace\("T", " "\)', src):
                line = src[:m.start()].count("\n") + 1
                offenders.append("%s:%d" % (name, line))
            for m in re.finditer(r'strftime\("%H:%M:%S"\)', src):
                line = src[:m.start()].count("\n") + 1
                offenders.append("%s:%d strftime-seconds" % (name, line))
        self.assertEqual(offenders, [], "تاريخ خام في الواجهة: %r" % (offenders,))

    def test_strip_emoji_helper(self):
        from ui_theme import strip_emoji
        self.assertEqual(strip_emoji("موبايل 📱"), "موبايل")
        self.assertEqual(strip_emoji("مطبوعة 🖨️ 12:30"), "مطبوعة 12:30")
        self.assertEqual(strip_emoji("  ✅  "), "")
        self.assertEqual(strip_emoji("لا توجد تنبيهات"), "لا توجد تنبيهات")
        # أرقام ورموز مالية بتفضل زي ما هي
        self.assertEqual(strip_emoji("1,250.00 ج.م"), "1,250.00 ج.م")

    def test_table_rows_are_stripped(self):
        src = open(os.path.join(APP, "ui_theme.py"), encoding="utf-8").read()
        self.assertIn("cell_text = strip_emoji(val)", src)

    def test_real_table_cell_has_no_emoji(self):
        from PySide6.QtWidgets import QApplication
        from ui_theme import TableWidget, configure_table, set_table_rows
        qapp = QApplication.instance() or QApplication([])
        tree = TableWidget()
        configure_table(tree, ("الفاتورة", "التاريخ", "المصدر", "الحالة"),
                        (120, 150, 100, 140), stretch_cols=(3,))
        set_table_rows(tree, [("INV-1", "25/12/2026 09:05", "موبايل 📱", "🖨️ مطبوعة")])
        texts = [tree.item(0, c).text() for c in range(4)]
        joined = "".join(texts)
        for ch in ("📱", "🖨", "\ufe0f"):
            self.assertNotIn(ch, joined, texts)
        self.assertEqual(texts[2], "موبايل")
        self.assertEqual(texts[3], "مطبوعة")
        qapp.processEvents()


if __name__ == "__main__":
    unittest.main()

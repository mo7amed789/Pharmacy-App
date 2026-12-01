# -*- coding: utf-8 -*-
"""v6.59 - توحيد المصطلحات: الصنف للصنف المعدود في الجداول والتقارير،
والدواء للسجل الدوائي بس، ومنتج اختفى من الواجهة،
ومرتجع/استرجاع فضلوا كلمتين مختلفتين لأنهم عمليتين مختلفتين."""
import os
import re
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
APP = os.path.abspath(os.path.join(HERE, ".."))
UI = ("ui_tabs_core.py", "ui_tabs_ops.py", "ui_tabs_system.py", "ui_theme.py", "main.py")


def src(name):
    return open(os.path.join(APP, name), encoding="utf-8").read()


class TermsV659(unittest.TestCase):
    def test_table_headers_say_alsanf(self):
        for needle in ('("الصنف", "الكمية", "الإجمالي")',
                       '("الصنف", "الكمية", "سعر الوحدة (ج.م)", "الإجمالي (ج.م)"',
                       '("#", "الصنف", "عربي"',
                       '("الصنف", "عدد العلب", "سعر الشراء", "الإجمالي")',
                       '("الصنف", "الوحدة", "الكمية", "السعر", "الإجمالي")',
                       '("الصنف", "الوحدة", "الكمية", "السعر", "الخصم", "الإجمالي")',
                       '("الصنف", "المخزون (علبة)"',
                       '("الصنف", "التشغيلة"',
                       'HEADS = ("الصنف", "عربي"'):
            found = any(needle in src(f) for f in UI)
            self.assertTrue(found, "مش موجود: " + needle)

    def test_no_al_dawa_as_a_table_header(self):
        offenders = []
        for f in UI:
            for m in re.finditer(r'\("الدواء"', src(f)):
                offenders.append("%s:%d" % (f, src(f)[:m.start()].count("\n") + 1))
        self.assertEqual(offenders, [], "الدواء كعنوان جدول: %r" % (offenders,))

    def test_prompts_say_sanf(self):
        for needle in ('"اختر صنفاً من نتائج البحث أولاً"',
                       '"اكتب اسم الصنف أو المادة الفعالة..."',
                       '"الصنف غير موجود"',
                       '"ابحث عن الصنف:"'):
            self.assertTrue(any(needle in src(f) for f in UI), "مش موجود: " + needle)

    def test_almontag_is_gone_from_the_ui(self):
        for f in UI:
            for line in src(f).splitlines():
                if line.lstrip().startswith("#"):
                    continue
                self.assertNotIn("منتج", line, "%s: %s" % (f, line[:80]))

    def test_mortaga_and_estergaa_stay_two_different_words(self):
        ops = src("ui_tabs_ops.py")
        core = src("ui_tabs_core.py")
        joined = ops + core
        self.assertIn("مرتجع بيع", ops)          # عملية إرجاع بيع
        self.assertIn("مرتجع مشتريات", core)      # عملية إرجاع مشتريات
        self.assertIn("استرجاع المحذوف", joined)   # تراجع عن حذف مؤقت
        # ومفيش دمج للكلمتين في كلمة واحدة
        self.assertNotIn("استرجاع مشتريات", joined)
        self.assertNotIn("مرتجع المحذوف", joined)

    def test_spelling(self):
        joined = "".join(src(f) for f in UI)
        self.assertIn("أكثر الأصناف", joined)
        self.assertNotIn("اكثر الأصناف", joined)
        self.assertIn("تغيير الرمز", src("ui_tabs_system.py"))
        self.assertNotIn("تعيير", joined)


if __name__ == "__main__":
    unittest.main()

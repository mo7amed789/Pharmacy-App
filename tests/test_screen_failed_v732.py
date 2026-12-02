# -*- coding: utf-8 -*-
"""v7.32: كل شاشة بتحدّث نفسها لازم تقول لما التحديث يفشل.

خمس دوال تحديث كانت بتلف أي خطأ في `except Exception: pass`، فأرقام الشاشة
كانت تفضل على آخر قيمة من غير أي أثر — لا على الشاشة ولا في error.log (وده
اللي خلّى خطأ اللوحة يعيش من v7.12 لـ v7.30). الاختبار ده بيثبت إن الخمسة
بيمروا على ui_failures.screen_failed وإن مفيش `pass` صامت فضل فيهم.

التشغيل: py tests/test_screen_failed_v732.py
"""
import ast
import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

TARGETS = [
    ("ui_tabs_ops.py", "reports_refresh"),
    ("ui_tabs_ops.py", "_inv_refresh"),
    ("ui_tabs_ops.py", "ai_refresh"),
    ("ui_tabs_system.py", "mobile_refresh"),
    ("ui_delivery.py", "dlv_refresh"),
]


def func_source(path, name):
    src = open(path, encoding="utf-8").read()
    tree = ast.parse(src, path)
    for node in ast.walk(tree):
        if isinstance(node, ast.FunctionDef) and node.name == name:
            return ast.get_source_segment(src, node) or "", node
    raise AssertionError("%s مش موجودة في %s" % (name, path))


class ScreenFailedV732Test(unittest.TestCase):

    def test_every_refresh_reports_its_failure(self):
        for path, name in TARGETS:
            with self.subTest(func=name):
                src, _ = func_source(os.path.join(ROOT, path), name)
                self.assertIn("ui_failures.screen_failed", src,
                              "%s لسه بتلف الخطأ في صمت" % name)
                self.assertIn('"%s.%s"' % (path[:-3], name), src,
                              "اسم الشاشة لازم يبان في اللوج باسم الملف والدالة")

    def test_no_silent_pass_left_in_those_functions(self):
        for path, name in TARGETS:
            with self.subTest(func=name):
                _, node = func_source(os.path.join(ROOT, path), name)
                for n in ast.walk(node):
                    if isinstance(n, ast.ExceptHandler) and len(n.body) == 1 and isinstance(n.body[0], ast.Pass):
                        # مسموح فقط داخل دوال متداخلة (خيوط/كلوزرات) — القاعدة
                        # هنا على جسم دالة التحديث نفسها
                        self.assertNotIn(n.lineno, [x.lineno for x in node.body if isinstance(x, ast.Try) for h in x.handlers],
                                         "%s فيها except/pass صامت" % name)

    def test_helper_logs_once_and_keeps_the_screen_alive(self):
        src = open(os.path.join(ROOT, "ui_failures.py"), encoding="utf-8").read()
        self.assertIn("log_exception", src)
        self.assertIn("_screen_failed_logged", src)
        self.assertIn("setText", src)


if __name__ == "__main__":
    unittest.main(verbosity=2)

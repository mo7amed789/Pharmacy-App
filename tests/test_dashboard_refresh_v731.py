# -*- coding: utf-8 -*-
"""v7.31: اللوحة الرئيسية — الاسم القديم اللي خلّى كل الكروت «—».

من v7.12 لحد v7.30، `refresh_dashboard` بتحسب عنوان كارت قيمة المخزون من
متغير `_rows` اتشال وقت تحسين v7.12 (الرقم بقى من `inventory_totals`)، والاسم
القديم فضل في السطر. كل تحديث للوحة كان بيرمي NameError جوّه
`except Exception: pass`، فالكروت الثمانية فضلت على «—» والبيانات سليمة —
والخطأ مكانش بيتكتب في أي لوج.

نفس المسح لقى خطأ تاني من نفس النوع: `units_per_box` مستخدمة في مسار حجز
الدليفري (drug_label و pos_add_drug) من غير ما تكون مستوردة.

الاختبار ده بيمنع رجوع النوع ده:
  1. مفيش اسم غير معرَّف في أي ملف .py في جذر التطبيق (مسح AST، بدون Qt).
  2. عقد `refresh_dashboard`: بتاخد عدد الأصناف من inventory_totals، ومفيش
     `_rows`، والفشل بيتسجل في error.log بدل ما يتشاف.
  3. `units_per_box` مستوردة في ui_tabs_core.

التشغيل: py tests/test_dashboard_refresh_v731.py
"""

import ast
import builtins
import os
import re
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

BUILTINS = set(dir(builtins)) | {
    "__file__", "__name__", "__doc__", "__package__", "__spec__",
    "__loader__", "__builtins__",
}


def _bindings(node):
    """كل اسم بيتعرّف جوّه النطاق ده (بأي ترتيب — مش مهم هنا)."""
    out = set()
    for n in ast.walk(node):
        if isinstance(n, ast.Name) and isinstance(n.ctx, (ast.Store, ast.Del)):
            out.add(n.id)
        elif isinstance(n, ast.arg):
            out.add(n.arg)
        elif isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            out.add(n.name)
        elif isinstance(n, ast.ExceptHandler) and n.name:
            out.add(n.name)
        elif isinstance(n, (ast.Import, ast.ImportFrom)):
            for a in n.names:
                out.add((a.asname or a.name).split(".")[0])
        elif isinstance(n, (ast.Global, ast.Nonlocal)):
            out |= set(n.names)
    return out


def _undefined_in(path):
    """أسماء بتتقرأ ومش معرَّفة في أي نطاق محيط — نفس اللي بيعمل NameError."""
    with open(path, encoding="utf-8") as f:
        src = f.read()
    tree = ast.parse(src, path)
    found = []

    def walk(node, chain, scope_name):
        for child in ast.iter_child_nodes(node):
            if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef,
                                  ast.ClassDef, ast.Lambda)):
                walk(child, chain + [_bindings(child)],
                     getattr(child, "name", scope_name))
            elif isinstance(child, ast.Name) and isinstance(child.ctx, ast.Load):
                if (child.id not in BUILTINS
                        and not any(child.id in s for s in chain)):
                    found.append((child.lineno, scope_name, child.id))
            else:
                walk(child, chain, scope_name)

    walk(tree, [_bindings(tree)], os.path.basename(path))
    return sorted(set(found))


def _func_source(module_path, name):
    with open(module_path, encoding="utf-8") as f:
        src = f.read()
    tree = ast.parse(src, module_path)
    for node in ast.walk(tree):
        if isinstance(node, ast.FunctionDef) and node.name == name:
            return ast.get_source_segment(src, node) or ""
    raise AssertionError("%s مش موجودة في %s" % (name, module_path))


class DashboardRefreshV731Test(unittest.TestCase):

    def test_no_undefined_names_anywhere_in_the_app(self):
        """أي NameError زي اللي خلّى اللوحة فاضية لازم يبان هنا قبل الشحن."""
        offenders = []
        for name in sorted(os.listdir(ROOT)):
            if not name.endswith(".py"):
                continue
            offenders.extend(_undefined_in(os.path.join(ROOT, name)))
        self.assertEqual(
            [], offenders,
            "أسماء غير معرَّفة (NameError مستني يحصل): %r" % (offenders,))

    def test_inventory_card_takes_its_count_from_inventory_totals(self):
        src = _func_source(os.path.join(ROOT, "ui_tabs_core.py"),
                           "refresh_dashboard")
        self.assertIn("inventory_totals()", src)
        self.assertIn('_it["items"]', src)
        self.assertIn('_it["sell_total"]', src)
        code_only = "\n".join(
            line for line in src.splitlines()
            if not line.strip().startswith("#"))
        self.assertIsNone(
            re.search(r"\b_rows\b", code_only),
            "الاسم القديم رجع: الرقم لازم ييجي من inventory_totals")

    def test_refresh_failure_is_logged_not_swallowed(self):
        src = _func_source(os.path.join(ROOT, "ui_tabs_core.py"),
                           "refresh_dashboard")
        self.assertIn("_dash_refresh_failed", src)
        helper = _func_source(os.path.join(ROOT, "ui_tabs_core.py"),
                              "_dash_refresh_failed")
        self.assertIn("log_exception", helper)
        self.assertIn("error.log", helper)
        # الفشل مايوقفش الواجهة: الرسالة بتتحط في سطر التاريخ
        self.assertIn("lbl_dash_date", helper)

    def test_units_per_box_is_imported_for_the_reservation_path(self):
        with open(os.path.join(ROOT, "ui_tabs_core.py"), encoding="utf-8") as f:
            src = f.read()
        self.assertIn("    units_per_box,\n", src,
                      "drug_label / pos_add_drug بيستخدموها في مسار حجز الدليفري")


if __name__ == "__main__":
    unittest.main(verbosity=2)

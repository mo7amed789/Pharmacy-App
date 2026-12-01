# -*- coding: utf-8 -*-
"""v6.56 - مفيش أزرق في أي نص: النصوص بلون النص العادي،
والألوان للدلالة بس (أحمر خطر، أخضر نجاح) والـaccent للأزرار والتحديد."""
import os
import re
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
APP = os.path.abspath(os.path.join(HERE, ".."))
SOURCES = ("ui_tabs_core.py", "ui_tabs_ops.py", "ui_tabs_system.py", "main.py")

BLUE_AS_TEXT = re.compile(
    r"setStyleSheet\(\s*f?\"color:\s*(\{self\.pal\['info'\]\}|#[0-9A-Fa-f]{6})", re.I)


def _blue_hex(value):
    v = value.strip().lstrip("#")
    if len(v) != 6:
        return False
    try:
        r, g, b = int(v[0:2], 16), int(v[2:4], 16), int(v[4:6], 16)
    except ValueError:
        return False
    return b > 170 and b - r > 60 and b - g > 40


class TextColourV656(unittest.TestCase):
    def test_no_blue_text_colour_in_the_ui(self):
        offenders = []
        for name in SOURCES:
            src = open(os.path.join(APP, name), encoding="utf-8").read()
            for m in BLUE_AS_TEXT.finditer(src):
                val = m.group(1)
                if "info" in val or _blue_hex(val):
                    line = src[:m.start()].count("\n") + 1
                    offenders.append("%s:%d %s" % (name, line, val))
        self.assertEqual(offenders, [], "أزرق في نص: %r" % (offenders,))

    def test_change_and_pin_labels_use_the_normal_text_colour(self):
        core = open(os.path.join(APP, "ui_tabs_core.py"), encoding="utf-8").read()
        sys_src = open(os.path.join(APP, "ui_tabs_system.py"), encoding="utf-8").read()
        self.assertIn("self.lbl_change.setStyleSheet(f\"color: {self.pal['text']}", core)
        self.assertIn("self.lbl_mobile_pin.setStyleSheet(f\"color: {self.pal['text']}", sys_src)

    def test_meaning_colours_are_kept(self):
        core = open(os.path.join(APP, "ui_tabs_core.py"), encoding="utf-8").read()
        self.assertIn("self.pal['danger']", core)
        self.assertIn("self.pal['success']", core)


if __name__ == "__main__":
    unittest.main()

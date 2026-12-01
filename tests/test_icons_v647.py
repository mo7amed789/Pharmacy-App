"""v6.47 - drawn icons, no empty tooltips, right-aligned headings, plain
status line.

    python3 -m unittest discover -s tests -p "test_icons_v647.py" -v
"""
import os
import sys
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

HERE = os.path.dirname(os.path.abspath(__file__))
APP = os.path.abspath(os.path.join(HERE, ".."))
sys.path.insert(0, APP)

from PySide6.QtCore import Qt  # noqa: E402
from PySide6.QtGui import QPalette  # noqa: E402
from PySide6.QtWidgets import (  # noqa: E402
    QApplication, QLabel, QLineEdit, QVBoxLayout, QWidget,
)
from qfluentwidgets import (  # noqa: E402
    PushButton, StrongBodyLabel, SubtitleLabel, TitleLabel,
)

QAPP = QApplication.instance() or QApplication(sys.argv[:1])

import ui_icons  # noqa: E402
import ui_theme  # noqa: E402

# الأزرار الأربعة من صورة المستخدم: حذف، خصم السطر، تعليق، إتمام البيع
CASHIER_BUTTONS = [
    ("\U0001F5D1 حذف", "حذف", "trash"),
    ("\U0001F39F خصم السطر", "خصم السطر", "ticket"),
    ("\u23F8 تعليق", "تعليق", "pause"),
    ("\u2705 إتمام البيع (F9)", "إتمام البيع (F9)", "check"),
]


def pump(times=3):
    for _ in range(times):
        QApplication.processEvents()


class DrawnIconTest(unittest.TestCase):
    def test_cashier_buttons_lose_the_emoji_and_keep_an_icon(self):
        for raw, clean, key in CASHIER_BUTTONS:
            btn = PushButton(raw)
            self.assertTrue(ui_icons.decorate_button(btn, "#1B1B1B"), raw)
            self.assertEqual(btn.text(), clean)
            self.assertFalse(btn.icon().isNull(), key)
            self.assertEqual(ui_icons.emoji_key(raw), key)

    def test_no_emoji_survives_in_any_button_text(self):
        for raw, _clean, _key in CASHIER_BUTTONS:
            btn = PushButton(raw)
            ui_icons.decorate_button(btn)
            self.assertFalse(ui_icons._EMOJI_RE.search(btn.text()), btn.text())

    def test_unknown_emoji_is_dropped_without_a_fake_icon(self):
        btn = PushButton("\U0001F680 إطلاق")
        ui_icons.decorate_button(btn)
        self.assertEqual(btn.text(), "إطلاق")
        self.assertTrue(btn.icon().isNull())

    def test_plain_arabic_button_is_left_alone(self):
        btn = PushButton("حفظ")
        self.assertFalse(ui_icons.decorate_button(btn))
        self.assertEqual(btn.text(), "حفظ")

    def test_decorating_twice_changes_nothing(self):
        btn = PushButton("\U0001F5D1 حذف")
        ui_icons.decorate_button(btn)
        icon1 = btn.icon().cacheKey()
        self.assertFalse(ui_icons.decorate_button(btn))
        self.assertEqual(btn.text(), "حذف")
        self.assertEqual(btn.icon().cacheKey(), icon1)

    def test_every_icon_name_draws_something(self):
        """أي اسم عندنا رسم له لازم يطلع بكسل، والباقي مايتحطّش أيقونة فاضية."""
        for key in set(ui_icons.EMOJI_ICONS.values()):
            pix = ui_icons.icon_for(key, "#000000", 24).pixmap(24, 24)
            if key not in ui_icons._DRAWN:
                self.assertTrue(pix.isNull(), key)
                continue
            self.assertFalse(pix.isNull(), key)
            img = pix.toImage()
            drawn = any(img.pixelColor(x, y).alpha() > 0
                        for x in range(0, 24, 3) for y in range(0, 24, 3))
            self.assertTrue(drawn, "icon %r drew nothing" % key)

    def test_install_text_fit_decorates_buttons_in_a_tree(self):
        page = QWidget()
        lay = QVBoxLayout(page)
        btn = PushButton("\U0001F39F خصم السطر")
        lay.addWidget(btn)
        ui_theme.install_text_fit(page)
        self.assertEqual(btn.text(), "خصم السطر")
        self.assertFalse(btn.icon().isNull())


class TooltipTest(unittest.TestCase):
    def test_no_tooltip_is_ever_empty_or_whitespace(self):
        for text in ("", "   ", "\u200f", "\u200b\u200f"):
            lbl = QLabel(text)
            ui_theme.install_text_fit(lbl)
            self.assertEqual(lbl.toolTip(), "", repr(text))

    def test_short_label_needs_no_tooltip(self):
        lbl = QLabel("خصم إضافي (ج.م)")
        lbl.resize(300, 30)
        ui_theme.install_text_fit(lbl)
        self.assertEqual(lbl.toolTip(), "")

    def test_wrapped_label_gets_no_tooltip(self):
        long_text = ("أموكسيسيلين + حمض الكلافولانيك ١ جم ١٤ قرص، أكياس، "
                     "العبوة تحتوي على شريطين، سعر البيع النهائي")
        lbl = QLabel(long_text)
        lbl.setFixedWidth(120)
        lbl.resize(120, 60)
        ui_theme.install_text_fit(lbl)
        self.assertTrue(lbl.wordWrap())
        self.assertEqual(lbl.toolTip(), "")

    def test_field_tooltip_shows_the_text_that_does_not_fit(self):
        edit = QLineEdit("amoxicillin 500 mg capsules 20")
        edit.setFixedWidth(80)
        ui_theme.install_text_fit(edit)
        self.assertEqual(edit.toolTip(), "amoxicillin 500 mg capsules 20")

    def test_short_field_value_clears_a_stale_tooltip(self):
        edit = QLineEdit("old value")
        edit.setToolTip("old value")
        edit.setText("0")
        edit.setFixedWidth(120)
        ui_theme.install_text_fit(edit)
        self.assertEqual(edit.toolTip(), "")


class HeadingAlignTest(unittest.TestCase):
    def test_main_headings_sit_on_the_right(self):
        for cls, text in ((TitleLabel, "لوحة التحكم الرئيسية"),
                          (SubtitleLabel, "تنبيهات تحتاج انتباهك"),
                          (StrongBodyLabel, "⚡ الأكثر مبيعاً اليوم")):
            w = cls(text)
            ui_theme.install_text_fit(w)
            self.assertTrue(w.alignment() & Qt.AlignRight, cls.__name__)


class StatusColourTest(unittest.TestCase):
    def test_ready_line_is_plain_text_not_blue(self):
        for theme in ("light", "dark"):
            fg, _bg = ui_theme.status_colors("info", theme, "teal")
            pal = ui_theme.palette(theme, "teal")
            self.assertEqual(fg.lower(), pal["text"].lower())
            self.assertNotEqual(fg.lower(), pal["info"].lower())

    def test_error_and_success_keep_their_meaning(self):
        pal = ui_theme.palette("light", "teal")
        self.assertEqual(ui_theme.status_colors("error", "light", "teal")[0], pal["danger"])
        self.assertEqual(ui_theme.status_colors("danger", "light", "teal")[0], pal["danger"])
        self.assertEqual(ui_theme.status_colors("success", "light", "teal")[0], pal["success"])

    def test_tooltip_colours_are_readable_in_both_themes(self):
        for theme in ("light", "dark"):
            ui_theme.apply_qt_theme(QAPP, theme, "teal", 0, lazy=True)
            pal = QAPP.palette()
            base = pal.color(QPalette.ToolTipBase)
            fg = pal.color(QPalette.ToolTipText)
            self.assertNotEqual(base.name(), fg.name(), theme)
            self.assertEqual(fg.name().lower(),
                             ui_theme.palette(theme, "teal")["text"].lower())
        ui_theme.apply_qt_theme(QAPP, "dark", "teal", 0, lazy=True)


if __name__ == "__main__":
    unittest.main()

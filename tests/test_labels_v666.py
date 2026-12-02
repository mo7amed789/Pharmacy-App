# -*- coding: utf-8 -*-
"""v6.66 — ملصقات الرفوف: ورقة A4 كاملة (اسم + سعر + باركود) ونسخة 80مم.

الاختبارات هنا على الدوال النقية في report_tools (HTML/موارد/سطور)،
وعلى العقد الثابت في الشاشة (الزر والديالوج موجودين ومربوطين).
"""
import os
import sys
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
HERE = os.path.dirname(os.path.abspath(__file__))
APP = os.path.abspath(os.path.join(HERE, ".."))
sys.path.insert(0, APP)

import report_tools  # noqa: E402
from database import ean13_complete, ean13_png_bytes  # noqa: E402


def _code(first12):
    return ean13_complete(first12)


ITEMS = [
    ("panadol extra 24 tablets", "بادول اكسترا", 36.0, _code("622000000011")),
    ("augmentin 1g 14 tablets", "اوجمنتين 1 جم", 120.5, _code("622000000028")),
]


def _qt_app():
    from PySide6.QtWidgets import QApplication
    return QApplication.instance() or QApplication([])


def _qt_image(png):
    from PySide6.QtGui import QImage
    _qt_app()
    return QImage.fromData(png)


def _dark_rows(img):
    """عدد البكسلات الغامقة في كل صف — الباركود بيدي صفوف فيها خطوط كتير."""
    out = []
    step = max(1, img.height() // 120)
    for y in range(0, img.height(), step):
        n = 0
        for x in range(0, img.width(), 2):
            if img.pixelColor(x, y).lightness() < 100:
                n += 1
        out.append(n)
    return out


def setUpModule():
    _qt_app()


class LabelsV666(unittest.TestCase):
    # ------------------------------------------------ ورقة A4
    def test_presets_and_fallback(self):
        self.assertEqual(report_tools.sheet_grid("a4_3x8"), (3, 8))
        self.assertEqual(report_tools.sheet_grid("a4_4x10"), (4, 10))
        self.assertEqual(report_tools.sheet_grid("a4_2x7"), (2, 7))
        self.assertEqual(report_tools.sheet_grid("nope"), (3, 8))

    def test_pages_split_by_real_sheet_capacity(self):
        items = list(range(30))
        pages = report_tools.sheet_pages(items, "a4_3x8")
        self.assertEqual([len(p) for p in pages], [24, 6])
        pages4 = report_tools.sheet_pages(items, "a4_4x10")
        self.assertEqual([len(p) for p in pages4], [30])
        self.assertEqual(report_tools.sheet_pages([], "a4_3x8"), [])

    def test_doc_has_one_cell_per_slot_and_a_barcode_image(self):
        doc, res = report_tools.labels_doc(ITEMS, "a4_3x8")
        cols, rows = report_tools.sheet_grid("a4_3x8")
        self.assertEqual(doc.count('<td class="lbl'), cols * rows)
        self.assertEqual(doc.count('class="lbl empty"'), cols * rows - 2)
        self.assertEqual(doc.count('class="lbl"'), 2)
        self.assertEqual(len(res), 2)
        for code in (ITEMS[0][3], ITEMS[1][3]):
            self.assertIn("barcode_%s" % code, res)
            self.assertTrue(res["barcode_%s" % code].startswith(b"\x89PNG"))
            self.assertIn('src="barcode_%s"' % code, doc)
        self.assertIn('dir="rtl"', doc)
        self.assertIn("ورقة 1 من 1", doc)

    def test_price_arabic_name_and_phone_are_on_the_label(self):
        doc, _res = report_tools.labels_doc(
            ITEMS[:1], "a4_3x8", "صيدلية النور", "01001234567")
        self.assertIn("36.00 ج.م", doc)
        self.assertIn("بادول اكسترا", doc)
        self.assertIn("صيدلية النور — 01001234567", doc)
        doc2, _r2 = report_tools.labels_doc(
            ITEMS[:1], "a4_3x8", "صيدلية النور", "",
            show_price=False, show_name_ar=False)
        self.assertNotIn("ج.م", doc2)
        self.assertNotIn("بادول اكسترا", doc2)
        self.assertIn("panadol extra", doc2)

    def test_copies_repeat_the_label_and_push_to_a_second_page(self):
        doc, _res = report_tools.labels_doc(ITEMS, "a4_3x8", copies=3)
        self.assertEqual(doc.count('<td class="lbl"'), 6)
        doc2, _res2 = report_tools.labels_doc(ITEMS, "a4_2x7", copies=10)
        self.assertIn("ورقة 1 من 2", doc2)
        self.assertIn("ورقة 2 من 2", doc2)
        doc3, _r3 = report_tools.labels_doc(ITEMS[:1], "a4_3x8", copies=0)
        self.assertEqual(doc3.count('<td class="lbl"'), 1)

    def test_invalid_barcode_prints_digits_without_bars(self):
        doc, res = report_tools.labels_doc(
            [("x", "س", 10.0, "6220000000017")], "a4_3x8")
        self.assertIn("6220000000017", doc)
        self.assertNotIn("<img", doc)
        self.assertTrue(all(not v for v in res.values()))

    def test_missing_barcode_uses_code_of_and_never_invents_one(self):
        doc, _res = report_tools.labels_doc(
            [("y", "ص", 5.0, "")], "a4_3x8", code_of=lambda it: _code("622000000035"))
        self.assertIn(_code("622000000035"), doc)
        doc2, res2 = report_tools.labels_doc([("z", "ع", 7.0, "")], "a4_3x8")
        self.assertNotIn("<img", doc2)
        self.assertEqual(res2, {})

    def test_long_names_are_clipped_not_overflowing(self):
        doc, _res = report_tools.labels_doc(
            [("A" * 200, "ب" * 200, 9.0, "")], "a4_3x8")
        self.assertIn("A" * 60, doc)
        self.assertNotIn("A" * 61, doc)

    # ------------------------------------------------ 80مم
    def test_thermal_list_fits_42_chars_and_counts_labels(self):
        lines = report_tools.labels_thermal(ITEMS, pharmacy="صيدلية النور")
        for ln in lines:
            self.assertLessEqual(len(ln), 42, ln)
        self.assertTrue(any("panadol extra" in ln for ln in lines))
        self.assertTrue(any(ITEMS[0][3] in ln for ln in lines))
        self.assertTrue(any("120.50" in ln for ln in lines))
        self.assertIn("عدد الملصقات: 2", lines)
        no_price = report_tools.labels_thermal(ITEMS, show_price=False)
        self.assertFalse(any("ج.م" in ln for ln in no_price))

    # ------------------------------------------------ صورة الباركود نفسها
    def test_barcode_png_is_a_real_decodable_image(self):
        """v6.66: الصورة كانت مكسورة — العَرْض بالـscale والصفوف مش متكررة،
        فالملف كان بيطلع «PNG» بالاسم بس ومفيش عارض بيقراه."""
        import struct
        import zlib
        code = _code("622000000011")
        png = ean13_png_bytes(code, scale=3, height=64)
        self.assertTrue(png.startswith(b"\x89PNG\r\n\x1a\n"))
        w, h = struct.unpack(">II", png[16:24])
        self.assertEqual(w, (95 + 2 * 10) * 3)      # 95 موديول + هامش 10 على كل ناحية
        self.assertEqual(h, 64)
        i = png.index(b"IDAT")
        ln = struct.unpack(">I", png[i - 4:i])[0]
        raw = zlib.decompress(png[i + 4:i + 4 + ln])
        self.assertEqual(len(raw), h * (1 + 3 * w))
        for y in range(h):
            self.assertEqual(raw[y * (1 + 3 * w)], 0)   # فلتر الصف = None
        self.assertIn(b"\x00\x00\x00", raw)             # فيه أعمدة سودة
        self.assertIn(b"\xff\xff\xff", raw)             # وفيه فراغ أبيض

    def test_barcode_png_scales_horizontally(self):
        import struct
        code = _code("622000000011")
        w1 = struct.unpack(">II", ean13_png_bytes(code, scale=1, height=10)[16:24])[0]
        w3 = struct.unpack(">II", ean13_png_bytes(code, scale=3, height=10)[16:24])[0]
        self.assertEqual(w3, w1 * 3)

    # ------------------------------------------------ صورة الملصق (الطباعة الحقيقية)
    def test_label_image_has_the_exact_label_size(self):
        png = report_tools.label_png(ITEMS[0], 70, 36)
        self.assertTrue(png.startswith(b"\x89PNG"))
        img = _qt_image(png)
        self.assertFalse(img.isNull())
        # 300dpi: 70×36mm = 827×425 بكسل
        self.assertEqual((img.width(), img.height()), (827, 425))
        small = _qt_image(report_tools.label_png(ITEMS[0], 48, 25))
        self.assertEqual((small.width(), small.height()), (567, 295))

    def test_label_image_contains_text_and_bars(self):
        img = _qt_image(report_tools.label_png(ITEMS[0], 70, 36))
        dark = _dark_rows(img)
        # الباركود = صف فيه خطوط سودة كتير، والنص فوقه
        self.assertTrue(any(n > 100 for n in dark), "مفيش خطوط باركود في الصورة")
        self.assertTrue(any(0 < n <= 100 for n in dark), "مفيش نص في الصورة")

    def test_sheet_embeds_label_images_at_sheet_size(self):
        doc, res = report_tools.labels_doc(
            ITEMS, "a4_3x8", render_label=report_tools.label_png)
        self.assertEqual(len(res), 2)
        # كل خانة صورة بمقاس الملصق (70×36مم → 265×136 بكسل في المستند)
        self.assertIn('width="265" height="136"', doc)
        self.assertIn('class="lblimg"', doc)
        cols, rows = report_tools.sheet_grid("a4_3x8")
        self.assertEqual(doc.count('<td class="lblimg'), cols * rows)
        self.assertEqual(doc.count('class="lblimg empty"'), cols * rows - 2)

    # ------------------------------------------------ الشاشة
    def test_inventory_tab_has_the_button_and_the_dialog(self):
        with open(os.path.join(APP, "ui_tabs_core.py"), encoding="utf-8") as f:
            src = f.read()
        self.assertIn("def shelf_labels_dialog(self):", src)
        self.assertIn("def _shelf_labels_win(self):", src)
        self.assertIn('("🏷️ ملصقات الرفوف (ورقة A4)", self.shelf_labels_dialog)', src)
        self.assertIn("report_tools.labels_doc(", src)
        self.assertIn("report_tools.labels_thermal(", src)
        self.assertIn("report_tools.print_html(", src)

    def test_version_is_bumped(self):
        """الإصدار لازم يبقى 6.66 أو أحدث (الباتشات اللي بعده بترفعه)."""
        import re
        with open(os.path.join(APP, "main.py"), encoding="utf-8") as f:
            src = f.read()
        m = re.search(r"v(\d+)\.(\d+)", src)
        self.assertTrue(m, "مفيش رقم إصدار في main.py")
        # v7.01: الإصدار طلع 7.x — المقارنة على (major, minor).
        self.assertGreaterEqual((int(m.group(1)), int(m.group(2))), (6, 66))
        self.assertNotIn("v6.65", src)

    def test_labels_do_not_touch_stock_or_money(self):
        with open(os.path.join(APP, "ui_tabs_core.py"), encoding="utf-8") as f:
            src = f.read()
        block = src[src.index("    def shelf_labels_dialog(self):"):
                    src.index("    def _selected_inv_drug(self):")]
        for forbidden in ("adjust_stock", "create_sale", "record_purchase",
                          "customer_pay", "close_shift"):
            self.assertNotIn(forbidden, block)


if __name__ == "__main__":
    unittest.main()

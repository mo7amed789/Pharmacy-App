# -*- coding: utf-8 -*-
"""v7.09 — كل مسار طباعة يقول جملة واحدة صادقة.

v7.02 صحّحت مسار الإيصال: «اتبعتت للطباعة» مش «طُبعت». لكن تقارير A4 و
ملصقات الرفوف فضلت ترجع «طُبعت %s» وتفتح نافذة info، وبعض البانرات كانت
بتقول «طُبعت الفاتورة — اتبعتت للطباعة…» (تناقض في نفس السطر).

دلوقتي: النجاح بانر فيه «اتبعتت للطباعة … راجع الطابعة قبل ما تسلّم»،
والإلغاء/الفشل بيقولوا صريح «مفيش حاجة اتبعتت/اتطبعت»، ولو فيه ملف محفوظ
بيتقول مكانه.
"""
import os
import sys
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
HERE = os.path.dirname(os.path.abspath(__file__))
APP = os.path.abspath(os.path.join(HERE, ".."))
sys.path.insert(0, APP)

from PySide6.QtWidgets import QApplication  # noqa: E402

QAPP = QApplication.instance() or QApplication([])

import report_tools  # noqa: E402


def src(name):
    with open(os.path.join(APP, name), encoding="utf-8") as f:
        return f.read()


class PrintWording(unittest.TestCase):
    def test_the_success_sentence_never_claims_the_paper_came_out(self):
        msg = report_tools.print_sent_message("تقرير اليوم")
        self.assertIn("اتبعتت للطباعة", msg)
        self.assertIn("تقرير اليوم", msg)
        self.assertIn("راجع الطابعة", msg)
        self.assertNotIn("طُبعت", msg)

    def test_cancelling_says_nothing_was_sent(self):
        self.assertIn("مفيش حاجة", report_tools.PRINT_CANCELLED_MESSAGE)
        self.assertIn("أُلغيت", report_tools.PRINT_CANCELLED_MESSAGE)

    def test_a_failure_says_nothing_was_printed_and_keeps_the_reason(self):
        msg = report_tools.print_failed_message("طابعة مش متصلة")
        self.assertIn("مفيش حاجة اتطبعت", msg)
        self.assertIn("طابعة مش متصلة", msg)
        self.assertNotIn("طُبعت ", msg)


class TheDialogPathsUseThoseSentences(unittest.TestCase):
    """Real calls, with Qt's print dialog stubbed to «cancel»."""

    def setUp(self):
        from PySide6.QtPrintSupport import QPrintDialog, QPrinter
        self._dlg, self._printer = QPrintDialog, QPrinter
        self._orig_exec = QPrintDialog.exec
        self._orig_page = QPrinter.setPageSize
        QPrintDialog.exec = lambda self: 0        # the cashier pressed Cancel
        # Qt here may spell the page size as QPageSize.A4 (newer PySide6);
        # the wording is what this test is about, not the page size call
        self._had_a4 = hasattr(QPrinter, "A4")
        if not self._had_a4:
            QPrinter.A4 = 9
        QPrinter.setPageSize = lambda self, size: None

    def tearDown(self):
        self._dlg.exec = self._orig_exec
        self._printer.setPageSize = self._orig_page
        if not self._had_a4:
            try:
                del self._printer.A4
            except Exception:
                pass

    def test_html_print_cancel_returns_the_cancel_sentence(self):
        ok, msg = report_tools.print_html(None, "ملصقات الرفوف", "<p>x</p>")
        self.assertFalse(ok)
        self.assertEqual(msg, report_tools.PRINT_CANCELLED_MESSAGE)

    def test_a4_print_cancel_returns_the_cancel_sentence(self):
        ok, msg = report_tools.print_a4(None, "تقرير اليوم", ["الصنف"], [["بنادول"]])
        self.assertFalse(ok)
        self.assertEqual(msg, report_tools.PRINT_CANCELLED_MESSAGE)


class NoScreenClaimsPrintingAnyMore(unittest.TestCase):
    def test_report_tools_never_returns_a_printed_claim(self):
        s = src("report_tools.py")
        self.assertNotIn('return True, "طُبعت', s)
        self.assertIn("print_sent_message(title)", s)
        self.assertIn("PRINT_CANCELLED_MESSAGE", s)

    def test_no_banner_says_printed_on_a_send_we_cannot_verify(self):
        for name in ("ui_tabs_system.py", "ui_tabs_core.py", "ui_tabs_ops.py"):
            s = src(name)
            for bad in ('show_banner("🖨️ طُبعت', 'show_banner("🏷️ طُبعت',
                        'show_banner("🏷️ طُبع ملصق', 'show_banner("🖨️ طُبعت الفاتورة'):
                self.assertNotIn(bad, s, "%s لسه بتقول %s" % (name, bad))

    def test_the_escpos_line_does_not_claim_the_paper_came_out(self):
        s = src("ui_tabs_system.py")
        self.assertNotIn('"طُبعت مباشرة على طابعة ESC/POS', s)
        self.assertIn("اتبعتت للطباعة مباشرة على طابعة ESC/POS", s)

    def test_every_failure_box_still_says_where_the_file_is_saved(self):
        # the three thermal/text paths keep "حُفظ في:" on the failure branch
        for name in ("ui_tabs_system.py", "ui_tabs_core.py", "ui_tabs_ops.py"):
            self.assertIn("حُفظ في:", src(name), name)

    def test_successful_report_prints_use_a_banner_not_a_modal(self):
        s = src("ui_tabs_ops.py")
        self.assertNotIn('win.accept()\n            messagebox.showinfo("الطباعة", msg', s)
        self.assertIn('self.show_banner("🖨️ %s" % msg, "success")', s)


class VersionBumped(unittest.TestCase):
    def test_version_string(self):
        # v7.14: كان بيثبّت النسخة على 7.09 بالظبط، فبقى أحمر من v7.10
        # لحد دلوقتي من غير ما حد ياخد باله. المطلوب إن النسخة 7.09 أو أحدث.
        import re
        m = re.search(r"صيدلية المؤسسة v(\d+)\.(\d+)", src("main.py"))
        self.assertIsNotNone(m, "مفيش رقم نسخة في main.py")
        self.assertGreaterEqual((int(m.group(1)), int(m.group(2))), (7, 9))


if __name__ == "__main__":
    unittest.main(verbosity=2)

# -*- coding: utf-8 -*-
"""v7.02 — الطباعة من ويندوز ما تقولش «طُبعت» وهي مش متأكدة.

os.startfile(path, "print") بيرجع أول ما البرنامج المسؤول يفتح، مش لما
الورقة تطلع. فلو الطابعة مقفولة، أو مفيش ورق، أو الكاشير لغى نافذة
الطباعة، البرنامج كان يقول «طُبعت» والعميل يمشي من غير إيصال. ولو مفيش
طابعة متثبتة أصلاً كان بيفتح نافذة خطأ ويندوز.

Run: python3 tests/test_print_v702.py
"""
import os
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import printer


class ShellPrintTests(unittest.TestCase):
    def _call(self, printers, startfile):
        with mock.patch.object(printer.os, "name", "nt"), \
             mock.patch.object(printer, "list_windows_printers", return_value=printers), \
             mock.patch.object(printer.os, "startfile", create=True,
                               side_effect=startfile) as sf:
            ok, msg = printer.shell_print("C:/x/receipt.txt")
        return ok, msg, sf

    def test_no_printer_says_so_and_does_not_claim_a_print(self):
        ok, msg, sf = self._call([], None)
        self.assertFalse(ok)
        self.assertIn("مفيش طابعة", msg)
        sf.assert_not_called()

    def test_a_handed_off_job_says_sent_not_printed(self):
        ok, msg, sf = self._call(["HP LaserJet"], None)
        self.assertTrue(ok)
        self.assertIn("اتبعتت للطباعة", msg)
        self.assertNotIn("طُبعت", msg)
        sf.assert_called_once()

    def test_a_startfile_error_is_reported(self):
        ok, msg, sf = self._call(["HP LaserJet"], OSError("boom"))
        self.assertFalse(ok)
        self.assertIn("لم تُطبع", msg)

    def test_not_windows_is_refused_plainly(self):
        with mock.patch.object(printer.os, "name", "posix"):
            ok, msg = printer.shell_print("/tmp/x.txt")
        self.assertFalse(ok)
        self.assertIn("ويندوز فقط", msg)

    def test_listing_printers_never_raises(self):
        with mock.patch.object(printer.os, "name", "nt"), \
             mock.patch.object(printer, "list_windows_printers",
                               side_effect=OSError("nope")), \
             mock.patch.object(printer.os, "startfile", create=True) as sf:
            ok, msg = printer.shell_print("C:/x/receipt.txt")
        self.assertFalse(ok)
        self.assertIn("مفيش طابعة", msg)
        sf.assert_not_called()


if __name__ == "__main__":
    unittest.main(verbosity=2)

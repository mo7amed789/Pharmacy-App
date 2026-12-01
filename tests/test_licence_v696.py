# -*- coding: utf-8 -*-
"""v6.96 — المفتاح العام من ملف جنب البرنامج، مش من تعديل في الكود.

قبل كده كان لازم حد يعدّل licensing.LICENCE_PUBKEY_HEX ويبني البرنامج
من جديد عشان أي مفتاح يتحقّق. دلوقتي licence_public.txt جنب قاعدة
البيانات بيكفي.

Run: python3 tests/test_licence_v696.py
"""
import io
import os
import shutil
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import database
import licensing
import update_signing

SRC = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SEED = bytes(range(32))
PUB = update_signing.public_key(SEED).hex()


class PublicKeyFileTests(unittest.TestCase):
    def setUp(self):
        self._old_pub = licensing.LICENCE_PUBKEY_HEX
        licensing.LICENCE_PUBKEY_HEX = ""
        self.addCleanup(setattr, licensing, "LICENCE_PUBKEY_HEX", self._old_pub)
        self.dir = tempfile.mkdtemp(prefix="lic696_")
        self.addCleanup(shutil.rmtree, self.dir, True)
        self.db = database.DB(os.path.join(self.dir, "pharmacy.db"))
        self.addCleanup(self.db.close)

    def _write_pub(self, text):
        with io.open(os.path.join(self.dir, licensing.PUBLIC_KEY_NAME), "w",
                     encoding="utf-8") as f:
            f.write(text)

    def test_the_file_is_read_from_the_program_folder(self):
        self._write_pub(PUB + "\n")
        self.assertEqual(PUB, licensing.load_public_key(self.dir))
        self.assertTrue(licensing.public_key_file(self.dir).endswith(
            licensing.PUBLIC_KEY_NAME))

    def test_a_key_verifies_with_only_the_file_and_no_code_change(self):
        self._write_pub(PUB)
        key = licensing.issue(SEED, "صيدلية النور", "2026-01-01", "2027-01-01")
        payload = licensing.verify(key, base=self.dir)
        self.assertEqual("صيدلية النور", payload["pharmacy"])

    def test_the_status_uses_the_file_too(self):
        self._write_pub(PUB)
        key = licensing.issue(SEED, "صيدلية النور", "2026-01-01", "2027-01-01")
        licensing.apply_key(self.db, key, base=self.dir, allow_plain_fallback=True)
        st = licensing.status(self.db, now="2026-06-01")
        self.assertEqual("valid", st["state"])
        self.assertEqual("صيدلية النور", st["pharmacy"])

    def test_no_file_and_no_constant_means_no_key(self):
        key = licensing.issue(SEED, "صيدلية النور", "2026-01-01", "2027-01-01")
        with self.assertRaises(ValueError) as ctx:
            licensing.verify(key, base=self.dir)
        self.assertIn("مفتاح الترخيص العام", str(ctx.exception))

    def test_a_garbage_file_falls_back_instead_of_crashing(self):
        self._write_pub("not a key at all")
        self.assertEqual("", licensing.load_public_key(self.dir))
        licensing.LICENCE_PUBKEY_HEX = PUB
        self.assertEqual(PUB, licensing.load_public_key(self.dir))

    def test_an_explicit_key_still_wins_over_the_file(self):
        self._write_pub("0" * 64)
        key = licensing.issue(SEED, "صيدلية النور", "2026-01-01", "2027-01-01")
        self.assertEqual("صيدلية النور",
                         licensing.verify(key, pubkey_hex=PUB, base=self.dir)["pharmacy"])

    def test_a_key_from_another_keypair_is_still_refused(self):
        self._write_pub(PUB)
        other = bytes(range(32, 64))
        key = licensing.issue(other, "صيدلية تانية", "2026-01-01", "2027-01-01")
        with self.assertRaises(ValueError):
            licensing.verify(key, base=self.dir)


class WiringTests(unittest.TestCase):
    def test_the_tool_says_where_the_public_key_goes(self):
        src = open(os.path.join(SRC, "tools", "licence_tool.py"), encoding="utf-8").read()
        self.assertIn("licence_public.txt", src)

    def test_run_all_registers_this_test(self):
        src = open(os.path.join(SRC, "tests", "run_all.py"), encoding="utf-8").read()
        self.assertIn('"test_licence_v696.py"', src)


if __name__ == "__main__":
    unittest.main(verbosity=2)

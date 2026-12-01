# -*- coding: utf-8 -*-
"""v6.83 — النسخة الاحتياطية: كلمة السر مش بتتخزن كنص عادي.

  1. لو حماية ويندوز (DPAPI) فشلت، الحفظ بيترفض برسالة عربية — مش بنكتب
     كلمة السر مكشوفة على القرص.
  2. كلمة السر ١٢ حرف على الأقل.
  3. scrypt بقى n=2**15، والمعاملات مكتوبة في هيدر النسخة.
  4. النسخ القديمة (n=2**14، هيدر v1) لسه بتتفتح عادي.
"""
import os
import sqlite3
import struct
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import secure_backup as sb

PW = "correct horse battery"


def make_base():
    return tempfile.mkdtemp(prefix="sec683_")


def make_sqlite(path):
    conn = sqlite3.connect(path)
    conn.execute("CREATE TABLE drugs (id INTEGER PRIMARY KEY, trade_ar TEXT)")
    conn.execute("INSERT INTO drugs (trade_ar) VALUES ('بانادول')")
    conn.commit()
    conn.close()
    return path


class PassphraseStorageTests(unittest.TestCase):
    def setUp(self):
        self.base = make_base()

    def test_plaintext_save_is_refused_when_dpapi_fails(self):
        orig = sb._dpapi

        def boom(*a, **k):
            raise RuntimeError("DPAPI على ويندوز فقط")
        sb._dpapi = boom
        try:
            with self.assertRaises(ValueError) as ctx:
                sb.save_passphrase(self.base, PW)
            self.assertIn("نص عادي", str(ctx.exception))
        finally:
            sb._dpapi = orig
        self.assertFalse(os.path.exists(sb.key_path(self.base)),
                         "اتكتب ملف مفتاح رغم إن الحفظ اترفض")

    def test_short_passphrase_is_refused(self):
        with self.assertRaises(ValueError) as ctx:
            sb.save_passphrase(self.base, "short-pass1", allow_plain_fallback=True)
        self.assertIn("12", str(ctx.exception))

    def test_eleven_chars_is_still_too_short(self):
        with self.assertRaises(ValueError):
            sb.save_passphrase(self.base, "a" * 11, allow_plain_fallback=True)

    def test_twelve_chars_is_accepted_on_the_test_fallback(self):
        how, warn = sb.save_passphrase(self.base, "a" * 12, allow_plain_fallback=True)
        self.assertEqual(how, "file")
        self.assertTrue(warn)
        self.assertEqual(sb.load_passphrase(self.base), "a" * 12)

    def test_dpapi_entropy_is_passed_when_protecting(self):
        seen = {}
        orig = sb._dpapi

        def fake(data, protect=True, entropy=None):
            seen["entropy"] = entropy
            seen["protect"] = protect
            return b"sealed"
        sb._dpapi = fake
        try:
            how, warn = sb.save_passphrase(self.base, PW)
        finally:
            sb._dpapi = orig
        self.assertEqual(how, "dpapi")
        self.assertEqual(warn, "")
        self.assertEqual(seen["entropy"], sb.DPAPI_ENTROPY)


class BackupFileTests(unittest.TestCase):
    def setUp(self):
        self.base = make_base()

    def test_new_backup_records_n_2_15_in_the_header(self):
        src = make_sqlite(os.path.join(self.base, "db.sqlite"))
        out = os.path.join(self.base, "b.bak")
        sb.encrypt_file(src, out, PW)
        with open(out, "rb") as f:
            head = f.read(len(sb.MAGIC_V2) + 4)
        self.assertTrue(head.startswith(sb.MAGIC_V2))
        self.assertEqual(struct.unpack(">I", head[len(sb.MAGIC_V2):])[0], 2 ** 15)
        self.assertEqual(sb.SCRYPT_N, 2 ** 15)

    def test_new_backup_verifies_and_round_trips(self):
        src = make_sqlite(os.path.join(self.base, "db.sqlite"))
        out = os.path.join(self.base, "b.bak")
        sb.encrypt_file(src, out, PW)
        ok, msg = sb.verify_backup(out, PW)
        self.assertTrue(ok, msg)
        self.assertFalse(sb.verify_backup(out, "another password")[0])

    def test_old_v1_backup_still_opens(self):
        """نسخة اتعملت قبل v6.83 (هيدر v1، n=2**14) لازم تتفتح بنفس كلمة السر."""
        from cryptography.hazmat.primitives.ciphers.aead import AESGCM
        src = make_sqlite(os.path.join(self.base, "db.sqlite"))
        with open(src, "rb") as f:
            raw = f.read()
        salt, nonce = os.urandom(16), os.urandom(12)
        header = sb.MAGIC + salt + nonce
        sealed = AESGCM(sb._derive(PW, salt, 2 ** 14)).encrypt(nonce, raw, header)
        old = os.path.join(self.base, "old.bak")
        with open(old, "wb") as f:
            f.write(header + sealed)
        ok, msg = sb.verify_backup(old, PW)
        self.assertTrue(ok, msg)
        self.assertEqual(sb.decrypt_file(old, os.path.join(self.base, "x.db"), PW),
                         os.path.join(self.base, "x.db"))


if __name__ == "__main__":
    unittest.main(verbosity=2)

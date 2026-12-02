# -*- coding: utf-8 -*-
"""v7.15 — الاستعادة: فك التشفير والتحقق والفحص في مجلد منفصل.

قبل كده النسخ المشفّرة اللي البرنامج بيعملها كل يوم مكانش ليها أي طريق
للاستعادة من الشاشة؛ والاستعادة الموجودة كانت بتقبل ملف SQLite عادي بس.

الاختبارات دي بتحرس:

1. كلمة سر غلط أو ملف متلاعب فيه = رفض بجملة عربية واحدة، ومفيش ملف ناقص.
2. الاستعادة الصحيحة في مجلد منفصل بتطلع نفس أرقام الأصل بالظبط.
3. نسخة الأمان بتتاخد وتتفحص قبل أي استبدال.
4. مفيش أي استبدال لقاعدة بيانات شغّالة في الملف ده.

Run: python3 tests/test_restore_v715.py
"""
import os
import re
import shutil
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import restore_core as rc  # noqa: E402
import secure_backup as sb  # noqa: E402
from database import DB  # noqa: E402

APP = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PW = "correct horse battery staple"


def _demo_db(path):
    db = DB(path=path)
    db.set_actor("admin")
    d1 = db.add_drug({"trade_en": "Panadol", "trade_ar": "بنادول",
                      "form": "tab", "buy_price": 10.0, "sell_price": 20.0,
                      "strips_per_box": 2, "tablets_per_strip": 10})
    d2 = db.add_drug({"trade_en": "Augmentin", "trade_ar": "اوجمنتين",
                      "form": "tab", "buy_price": 30.0, "sell_price": 55.0,
                      "strips_per_box": 1, "tablets_per_strip": 14})
    db.open_shift("admin", 500.0)
    for did in (d1, d2):
        dd = db.get_drug(did)
        per_box = max(1, int(dd["strips_per_box"] or 1)
                      * int(dd["tablets_per_strip"] or 1))
        unit_buy = round(float(dd["buy_price"] or 0) / per_box, 4) or 0.01
        db.conn.execute(
            "INSERT INTO batches (drug_id, batch_no, expiry, qty_units,"
            " buy_price_unit, created_at) VALUES (?,?,?,?,?,?)",
            (did, "B-2026", "2027-06-30", 3000, unit_buy,
             "2026-11-01T09:00:00"))
    db.conn.commit()
    db.create_sale_from_items("admin", [
        {"drug_id": d1, "unit": "box", "qty": 2},
        {"drug_id": d2, "unit": "box", "qty": 1},
    ], payment_method="cash", source="pc")
    db.close()


@unittest.skipUnless(sb.crypto_available(), "cryptography غير متاحة هنا")
class TestRestore(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="restore715_")
        self.addCleanup(shutil.rmtree, self.dir, True)
        self.src = os.path.join(self.dir, "pharmacy.db")
        _demo_db(self.src)
        self.enc = os.path.join(self.dir, "backup.bak")
        sb.encrypt_file(self.src, self.enc, PW)
        self.scratch = os.path.join(self.dir, "scratch")
        os.makedirs(self.scratch)

    def test_kind_detected(self):
        self.assertEqual(rc.backup_kind(self.enc), "encrypted")
        self.assertEqual(rc.backup_kind(self.src), "plain")

    def test_wrong_passphrase_plain_sentence_and_no_file(self):
        with self.assertRaises(rc.RestoreError) as ctx:
            rc.decrypt_verified(self.enc, self.scratch, "definitely wrong pass")
        self.assertEqual(ctx.exception.sentence, rc.MSG_WRONG_PASS)
        self.assertEqual(os.listdir(self.scratch), [])

    def test_tampered_file_refused(self):
        tam = os.path.join(self.dir, "tampered.bak")
        data = bytearray(open(self.enc, "rb").read())
        data[-40] ^= 0xFF
        open(tam, "wb").write(bytes(data))
        with self.assertRaises(rc.RestoreError) as ctx:
            rc.decrypt_verified(tam, self.scratch, PW)
        self.assertEqual(ctx.exception.sentence, rc.MSG_WRONG_PASS)
        self.assertEqual(os.listdir(self.scratch), [])

    def test_junk_file_refused(self):
        junk = os.path.join(self.dir, "notes.bak")
        open(junk, "wb").write(b"hello world")
        with self.assertRaises(rc.RestoreError) as ctx:
            rc.restore_into_folder(junk, self.scratch, PW)
        self.assertEqual(ctx.exception.sentence, rc.MSG_NOT_DB)
        self.assertEqual(os.listdir(self.scratch), [])

    def test_missing_passphrase_says_so(self):
        with self.assertRaises(rc.RestoreError) as ctx:
            rc.restore_into_folder(self.enc, self.scratch, None)
        self.assertEqual(ctx.exception.sentence, rc.MSG_NO_PASS)

    def test_encrypted_restore_matches_source(self):
        res = rc.restore_into_folder(self.enc, self.scratch, PW)
        self.assertEqual(res["kind"], "encrypted")
        self.assertTrue(os.path.exists(res["path"]))
        self.assertEqual(rc.compare_with(self.src, res["path"]), [])
        src_sum = rc.summary(self.src)
        self.assertEqual(res["summary"]["sales"], src_sum["sales"])
        self.assertEqual(res["summary"]["sales_total"], src_sum["sales_total"])
        self.assertEqual(res["summary"]["stock_units"], src_sum["stock_units"])
        self.assertEqual(res["summary"]["shifts"], src_sum["shifts"])
        self.assertEqual(res["summary"]["last_invoice"], src_sum["last_invoice"])

    def test_plain_restore_matches_source(self):
        res = rc.restore_into_folder(self.src, self.scratch, None, name="plain.db")
        self.assertEqual(res["kind"], "plain")
        self.assertEqual(rc.compare_with(self.src, res["path"]), [])

    def test_safety_copy_is_valid(self):
        safe = rc.safety_copy(self.src, self.dir)
        self.assertTrue(os.path.exists(safe))
        ok, detail = rc.check_file(safe)
        self.assertTrue(ok, detail)

    def test_no_live_replace_in_this_module(self):
        # الملف ده مش مسموح له يلمس قاعدة البيانات الشغّالة — الاستبدال
        # جزء منفصل ومحتاج موافقة قبل ما يتبني.
        with open(os.path.join(APP, "restore_core.py"), encoding="utf-8") as f:
            src = f.read()
        self.assertNotIn("shutil.copyfile(src, db_path", src)
        self.assertNotIn("os.replace(", src)

    def test_version_at_least_7_15(self):
        with open(os.path.join(APP, "main.py"), encoding="utf-8") as f:
            m = re.search(r"صيدلية المؤسسة v(\d+)\.(\d+)", f.read())
        self.assertIsNotNone(m)
        self.assertGreaterEqual((int(m.group(1)), int(m.group(2))), (7, 15))


if __name__ == "__main__":
    unittest.main(verbosity=2)

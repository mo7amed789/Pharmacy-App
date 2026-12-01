# -*- coding: utf-8 -*-
"""v6.67 — النسخة الاحتياطية المشفّرة اليومية لمجلد تاني.

الاختبارات بتشتغل على قاعدة بيانات مؤقتة ومجلد مؤقت: تشفير/فك، فحص السلامة،
كلمة سر غلط، الاحتفاظ بالأيام (وبس ملفاتنا)، ومن غير أي سؤال كلمة سر كل يوم.
"""
import os
import shutil
import sqlite3
import sys
import tempfile
import unittest
from datetime import datetime, timedelta

HERE = os.path.dirname(os.path.abspath(__file__))
APP = os.path.abspath(os.path.join(HERE, ".."))
sys.path.insert(0, APP)

import secure_backup as sb  # noqa: E402
from database import DB  # noqa: E402

PW = "pharmacy-test-2026"


class SecureBackupV667(unittest.TestCase):
    def setUp(self):
        self.work = tempfile.mkdtemp(prefix="v667_")
        self.base = os.path.join(self.work, "app")
        self.dest = os.path.join(self.work, "usb")
        os.makedirs(self.base, exist_ok=True)
        os.makedirs(self.dest, exist_ok=True)
        self.db = DB(path=os.path.join(self.base, "pharmacy.db"))
        self.db.add_drug({"trade_en": "panadol", "trade_ar": "بادول",
                          "scientific": "s", "form": "Tabs", "strength": "500mg",
                          "strips_per_box": 2, "tablets_per_strip": 12,
                          "buy_price": 10, "sell_price": 20, "barcode": ""})

    def tearDown(self):
        try:
            self.db.close()
        finally:
            shutil.rmtree(self.work, ignore_errors=True)

    # ------------------------------------------------ التشفير
    def test_encrypted_file_is_not_a_plain_database(self):
        res = sb.run_backup(self.db, self.base, self.db.path, password=PW,
                            folder=self.dest, keep_days=7)
        self.assertTrue(res["ok"], res["msg"])
        with open(res["path"], "rb") as f:
            head = f.read(64)
        self.assertTrue(head.startswith(sb.MAGIC) or head.startswith(sb.MAGIC_V2))
        self.assertNotIn(b"SQLite format 3", head)

    def test_roundtrip_decrypts_to_a_healthy_database(self):
        res = sb.run_backup(self.db, self.base, self.db.path, password=PW,
                            folder=self.dest)
        self.assertTrue(res["ok"], res["msg"])
        out = os.path.join(self.work, "restored.db")
        sb.decrypt_file(res["path"], out, PW)
        conn = sqlite3.connect(out)
        try:
            self.assertEqual(conn.execute("PRAGMA integrity_check").fetchone()[0], "ok")
            self.assertEqual(conn.execute("SELECT count(*) FROM drugs").fetchone()[0], 1)
        finally:
            conn.close()

    def test_wrong_passphrase_is_refused(self):
        res = sb.run_backup(self.db, self.base, self.db.path, password=PW,
                            folder=self.dest)
        ok, msg = sb.verify_backup(res["path"], "wrong-passphrase")
        self.assertFalse(ok)
        self.assertIn("كلمة السر", msg)

    def test_tampered_file_is_detected(self):
        res = sb.run_backup(self.db, self.base, self.db.path, password=PW,
                            folder=self.dest)
        with open(res["path"], "rb") as f:
            data = bytearray(f.read())
        data[-5] ^= 0xFF
        with open(res["path"], "wb") as f:
            f.write(data)
        ok, _msg = sb.verify_backup(res["path"], PW)
        self.assertFalse(ok)

    # ------------------------------------------------ الاحتفاظ
    def test_prune_keeps_recent_days_and_only_our_files(self):
        old = datetime.now() - timedelta(days=30)
        keep = datetime.now() - timedelta(days=1)
        old_name = sb.PREFIX + old.strftime("%Y%m%d_%H%M%S") + sb.SUFFIX
        keep_name = sb.PREFIX + keep.strftime("%Y%m%d_%H%M%S") + sb.SUFFIX
        foreign = "pharmacy_20200101_000000.db"      # نسخة البرنامج القديمة
        for name in (old_name, keep_name, foreign):
            with open(os.path.join(self.dest, name), "wb") as f:
                f.write(b"x")
        removed = sb.prune(self.dest, 7)
        self.assertEqual(removed, [old_name])
        self.assertTrue(os.path.exists(os.path.join(self.dest, keep_name)))
        # ملف مش بتاعنا مايتلمسش أبداً
        self.assertTrue(os.path.exists(os.path.join(self.dest, foreign)))

    def test_retention_days_are_honoured(self):
        now = datetime.now()
        for d in range(0, 10):
            name = sb.PREFIX + (now - timedelta(days=d)).strftime("%Y%m%d_%H%M%S") + sb.SUFFIX
            with open(os.path.join(self.dest, name), "wb") as f:
                f.write(b"x")
        sb.prune(self.dest, 3, now=now)
        left = [n for n in os.listdir(self.dest) if n.startswith(sb.PREFIX)]
        self.assertEqual(len(left), 3)

    # ------------------------------------------------ من غير كلمة سر كل يوم
    def test_saved_passphrase_is_reused_without_asking(self):
        _how, _warn = sb.save_passphrase(self.base, PW, allow_plain_fallback=True)
        self.assertTrue(sb.have_passphrase(self.base))
        self.assertEqual(sb.load_passphrase(self.base), PW)
        self.db.set_setting(sb.K_FOLDER, self.dest)
        res = sb.run_daily(self.db, self.base, self.db.path)
        self.assertTrue(res["ok"], res["msg"])
        self.assertTrue(os.path.exists(self.db.get_setting(sb.K_PATH)))

    def test_forgetting_the_passphrase_stops_the_backup_with_a_clear_reason(self):
        sb.save_passphrase(self.base, PW, allow_plain_fallback=True)
        sb.forget_passphrase(self.base)
        self.db.set_setting(sb.K_FOLDER, self.dest)
        res = sb.run_daily(self.db, self.base, self.db.path)
        self.assertFalse(res["ok"])
        self.assertIn("كلمة سر", res["msg"])
        self.assertIn("كلمة سر", self.db.get_setting(sb.K_ERROR))

    # ------------------------------------------------ الحالة والاستحقاق
    def test_due_needs_a_folder_and_a_day(self):
        self.assertFalse(sb.due(self.db))                 # مفيش مجلد
        self.db.set_setting(sb.K_FOLDER, self.dest)
        self.assertTrue(sb.due(self.db))                  # مجلد ومفيش نسخة
        sb.save_passphrase(self.base, PW, allow_plain_fallback=True)
        sb.run_daily(self.db, self.base, self.db.path)
        self.assertFalse(sb.due(self.db))                 # عملنا واحدة الآن
        self.db.set_setting(sb.K_ENABLED, "0")
        self.assertFalse(sb.due(self.db))

    def test_status_reports_where_and_when(self):
        sb.save_passphrase(self.base, PW, allow_plain_fallback=True)
        self.db.set_setting(sb.K_FOLDER, self.dest)
        res = sb.run_daily(self.db, self.base, self.db.path)
        st = sb.status(self.db, self.base)
        self.assertTrue(st["enabled"])
        self.assertEqual(st["folder"], self.dest)
        self.assertTrue(st["last"])
        self.assertEqual(st["last_path"], res["path"])
        self.assertGreater(st["last_size"], 0)
        self.assertTrue(st["has_key"])
        self.assertEqual(st["error"], "")

    def test_failure_is_recorded_not_hidden(self):
        sb.save_passphrase(self.base, PW, allow_plain_fallback=True)
        self.db.set_setting(sb.K_FOLDER, os.path.join(self.work, "missing"))
        res = sb.run_daily(self.db, self.base, self.db.path)
        self.assertFalse(res["ok"])
        self.assertIn("مش موجود", self.db.get_setting(sb.K_ERROR))

    def test_no_folder_selected_says_so(self):
        sb.save_passphrase(self.base, PW, allow_plain_fallback=True)
        res = sb.run_daily(self.db, self.base, self.db.path)
        self.assertFalse(res["ok"])
        self.assertIn("مجلد", res["msg"])

    def test_crypto_missing_is_reported_not_faked(self):
        real = sb.crypto_available
        sb.crypto_available = lambda: False
        try:
            res = sb.run_backup(self.db, self.base, self.db.path, password=PW,
                                folder=self.dest)
        finally:
            sb.crypto_available = real
        self.assertFalse(res["ok"])
        self.assertIn("cryptography", res["msg"])
        self.assertEqual([n for n in os.listdir(self.dest) if n.startswith(sb.PREFIX)], [])


if __name__ == "__main__":
    unittest.main()

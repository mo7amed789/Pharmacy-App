# -*- coding: utf-8 -*-
"""v6.98 — تحذير لما النسخ الاحتياطي يبقى واقف.

المشكلة اللي بيتحمّي منها: فشل النسخ كان بيتسجل في الإعدادات بس، فممكن
تعدّي أيام من غير ما صاحب الصيدلية ياخد باله إن مفيش نسخة.

Run: python3 tests/test_backup_v698.py
"""
import os
import shutil
import sys
import tempfile
import unittest
from datetime import datetime, timedelta

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import automation
import secure_backup
from database import DB

SRC = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _ago(hours):
    return (datetime.now() - timedelta(hours=hours)).strftime("%Y-%m-%d %H:%M:%S")


class PlainBackupWarningTests(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="bk698_")
        self.addCleanup(shutil.rmtree, self.dir, True)
        self.db = DB(path=os.path.join(self.dir, "pharmacy.db"))
        self.addCleanup(self.db.close)

    def test_a_healthy_backup_says_nothing(self):
        self.db.set_setting(automation.K_BACKUP_LAST, _ago(2))
        self.assertEqual("", automation.backup_warning(self.db))

    def test_a_recorded_error_is_reported(self):
        self.db.set_setting(automation.K_BACKUP_LAST, _ago(2))
        self.db.set_setting(automation.K_BACKUP_ERROR, "disk full")
        self.assertIn("فشلت", automation.backup_warning(self.db))

    def test_a_backup_older_than_two_days_is_reported(self):
        self.db.set_setting(automation.K_BACKUP_LAST, _ago(72))
        self.assertIn("واقف", automation.backup_warning(self.db))

    def test_a_disabled_backup_says_nothing(self):
        self.db.set_setting(automation.K_BACKUP_ENABLED, "0")
        self.db.set_setting(automation.K_BACKUP_LAST, _ago(500))
        self.assertEqual("", automation.backup_warning(self.db))


class SecureBackupWarningTests(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="sb698_")
        self.addCleanup(shutil.rmtree, self.dir, True)
        self.db = DB(path=os.path.join(self.dir, "pharmacy.db"))
        self.addCleanup(self.db.close)
        self.folder = os.path.join(self.dir, "backups")
        os.makedirs(self.folder, exist_ok=True)

    def _configured(self):
        self.db.set_setting(secure_backup.K_FOLDER, self.folder)

    def test_no_folder_means_no_warning(self):
        self.assertEqual("", secure_backup.warning(self.db, self.dir))

    def test_a_missing_passphrase_is_reported(self):
        self._configured()
        self.assertIn("كلمة سر", secure_backup.warning(self.db, self.dir))

    def test_a_recorded_error_is_reported(self):
        self._configured()
        secure_backup.save_passphrase(self.dir, "a-long-enough-passphrase",
                                          allow_plain_fallback=True)
        self.db.set_setting(secure_backup.K_ERROR, "المجلد مش موجود")
        self.assertIn("فشلت", secure_backup.warning(self.db, self.dir))

    def test_never_ran_is_reported(self):
        self._configured()
        secure_backup.save_passphrase(self.dir, "a-long-enough-passphrase",
                                          allow_plain_fallback=True)
        self.assertIn("ولا مرة", secure_backup.warning(self.db, self.dir))

    def test_healthy_says_nothing(self):
        self._configured()
        secure_backup.save_passphrase(self.dir, "a-long-enough-passphrase",
                                          allow_plain_fallback=True)
        self.db.set_setting(secure_backup.K_LAST, _ago(3))
        self.assertEqual("", secure_backup.warning(self.db, self.dir))

    def test_stale_is_reported(self):
        self._configured()
        secure_backup.save_passphrase(self.dir, "a-long-enough-passphrase",
                                          allow_plain_fallback=True)
        self.db.set_setting(secure_backup.K_LAST, _ago(72))
        self.assertIn("واقف", secure_backup.warning(self.db, self.dir))

    def test_disabled_says_nothing(self):
        self._configured()
        self.db.set_setting(secure_backup.K_ENABLED, "0")
        self.assertEqual("", secure_backup.warning(self.db, self.dir))


class WiringTests(unittest.TestCase):
    def test_main_shows_the_backup_warning_to_the_admin(self):
        src = open(os.path.join(SRC, "main.py"), encoding="utf-8").read()
        self.assertIn("backup_warning(db)", src)
        self.assertIn("secure_backup as _sb", src)
        block = src[src.index("v6.98: تحذير النسخ"):]
        self.assertIn("if self.is_admin", block[:400])

    def test_run_all_registers_this_test(self):
        src = open(os.path.join(SRC, "tests", "run_all.py"), encoding="utf-8").read()
        self.assertIn('"test_backup_v698.py"', src)


if __name__ == "__main__":
    unittest.main(verbosity=2)

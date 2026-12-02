# -*- coding: utf-8 -*-
"""v7.08 — a backup that fails must leave a trace.

Before this batch the startup backup (main._startup_backup_async) ended in
`except Exception: pass`, so a machine could run for weeks with no backup and
nothing anywhere said so: no settings row, no system-log line, no startup.log
line. The daily backup in automation.tick already recorded its failures; the
startup one did not.

What is checked here:
  * every failure gets a short Arabic reason (folder missing, no permission,
    disk full, missing passphrase) instead of a bare exception name;
  * record_backup_failure writes the settings row that the startup warning
    reads, a system_log row, and an audit row;
  * the warning the user sees carries the reason;
  * main.py really calls it, and the silent `pass` is gone.
"""
import os
import shutil
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
APP = os.path.abspath(os.path.join(HERE, ".."))
sys.path.insert(0, APP)

import automation  # noqa: E402
from database import DB  # noqa: E402


class BackupFailureReason(unittest.TestCase):
    def test_each_reason_is_named_in_arabic(self):
        cases = [
            (PermissionError(13, "Permission denied"), "صلاحية"),
            (FileNotFoundError(2, "No such file or directory"), "مش موجود"),
            (NotADirectoryError(20, "Not a directory"), "مسار"),
            (OSError(28, "No space left on device"), "القرص اتملى"),
            (OSError(13, "Permission denied"), "صلاحية"),
            (ValueError("كلمة سر النسخة الاحتياطية لازم 8 حرف على الأقل"), "كلمة سر"),
            (RuntimeError("فشل التحقق من سلامة النسخة الاحتياطية"), "خطأ غير متوقع"),
        ]
        for exc, want in cases:
            got = automation.backup_failure_reason(exc)
            self.assertIn(want, got, "%r -> %r" % (exc, got))
            # never an English-only message
            self.assertTrue(any("\u0600" <= ch <= "\u06ff" for ch in got),
                            "السبب مش بالعربي: %r" % got)

    def test_a_disk_full_oserror_is_not_read_as_a_permission_problem(self):
        self.assertEqual(automation.backup_failure_reason(
            OSError(28, "No space left on device")), "القرص اتملى")
        self.assertEqual(automation.backup_failure_reason(
            OSError(13, "Permission denied")), "مفيش صلاحية كتابة على مجلد النسخ")


class BackupFailureIsRecorded(unittest.TestCase):
    def setUp(self):
        self.work = tempfile.mkdtemp(prefix="v708_")
        self.db = DB(path=os.path.join(self.work, "t.db"))

    def tearDown(self):
        try:
            self.db.close()
        finally:
            shutil.rmtree(self.work, ignore_errors=True)

    def test_the_settings_row_the_warning_reads_gets_the_reason(self):
        automation.record_backup_failure(
            self.db, PermissionError(13, "Permission denied"), where="startup")
        stored = self.db.get_setting(automation.K_BACKUP_ERROR, "")
        self.assertIn("صلاحية", stored)
        # and the startup banner sentence carries it
        warn = automation.backup_warning(self.db)
        self.assertIn("صلاحية", warn)
        self.assertIn("النسخة الاحتياطية اليومية فشلت", warn)

    def test_a_missing_folder_is_named_as_a_missing_folder(self):
        automation.record_backup_failure(
            self.db, FileNotFoundError(2, "No such file or directory"))
        self.assertIn("مش موجود",
                      self.db.get_setting(automation.K_BACKUP_ERROR, ""))

    def test_a_disk_full_failure_is_recorded_as_a_full_disk(self):
        automation.record_backup_failure(self.db, OSError(28, "No space left"))
        self.assertIn("اتملى", self.db.get_setting(automation.K_BACKUP_ERROR, ""))

    def test_the_system_log_and_the_audit_log_both_get_a_row(self):
        automation.record_backup_failure(
            self.db, OSError(28, "No space left on device"), where="startup")
        sys_rows = self.db.conn.execute(
            "SELECT level, component, event, message FROM system_log"
            " WHERE event='startup_backup_failed'").fetchall()
        self.assertEqual(len(sys_rows), 1)
        self.assertEqual(sys_rows[0][0], "error")
        self.assertEqual(sys_rows[0][1], "backup")
        self.assertIn("القرص اتملى", sys_rows[0][3])
        audit = self.db.conn.execute(
            "SELECT action FROM audit_log WHERE action='startup_backup_failed'").fetchall()
        self.assertEqual(len(audit), 1)

    def test_a_successful_daily_backup_still_clears_the_error(self):
        automation.record_backup_failure(self.db, OSError(28, "No space left"))
        automation.run_backup_now(self.db)
        self.assertEqual(self.db.get_setting(automation.K_BACKUP_ERROR, ""), "")
        self.assertEqual(automation.backup_warning(self.db), "")

    def test_recording_never_raises_even_when_the_db_is_closed(self):
        self.db.close()
        try:
            automation.record_backup_failure(self.db, OSError(28, "No space"))
        except Exception as e:      # pragma: no cover - the point of the test
            self.fail("سجل الفشل رفع استثناء: %r" % (e,))
        self.db = DB(path=os.path.join(self.work, "t.db"))   # for tearDown


class StartupBackupIsWired(unittest.TestCase):
    def test_main_calls_record_backup_failure_and_no_longer_swallows(self):
        src = open(os.path.join(APP, "main.py"), encoding="utf-8").read()
        start = src.index("def _startup_backup_async")
        end = src.index("threading.Thread(target=_startup_backup_async")
        body = src[start:end]
        self.assertIn("record_backup_failure", body)
        self.assertIn("startup.log" if "startup.log" in body else "_startup_log", body)
        # the old silent swallow inside that function is gone
        self.assertNotIn("except Exception:\n                pass", body)
        self.assertNotIn("except Exception:\n            pass", body)


if __name__ == "__main__":
    unittest.main(verbosity=2)

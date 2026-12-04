# -*- coding: utf-8 -*-
"""v6.88 — أول تشغيل: كلمة سر عشوائية بدل admin123/cashier123.

القاعدة: قاعدة بيانات جديدة (ملف لسه بيتولد) بتاخد كلمات سر عشوائية
بتتعرض مرة واحدة. قاعدة موجودة وشغالة مبتتلمسش خالص. والإجبار على
تغيير كلمة السر أول دخول لسه شغال.

Run: python3 tests/test_security_v688.py
"""
import os
import shutil
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import database

SRC = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


class FreshDatabaseTests(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="pw688_")
        self.addCleanup(shutil.rmtree, self.dir, True)
        self.path = os.path.join(self.dir, "pharmacy.db")
        self.db = database.DB(self.path)
        self.addCleanup(self.db.close)

    def test_a_new_file_is_marked_fresh(self):
        self.assertTrue(self.db.fresh_database)

    def _creds(self):
        # v7.19: الكلمات بتتولد وقت إنشاء الملف نفسه، مش في rotate
        import json
        return json.loads(self.db.get_setting("first_run_credentials", "") or "{}")

    def test_the_two_accounts_get_long_random_passwords(self):
        got = self._creds()
        self.assertEqual({"admin", "cashier"}, set(got))
        for pwd in got.values():
            self.assertGreaterEqual(len(pwd), 12)
            self.assertNotIn(pwd, ("admin123", "cashier123"))
        self.assertNotEqual(got["admin"], got["cashier"])

    def test_the_new_passwords_work_and_the_old_defaults_do_not(self):
        got = self._creds()
        self.assertIsNotNone(self.db.authenticate("admin", got["admin"]))
        self.assertIsNotNone(self.db.authenticate("cashier", got["cashier"]))
        self.assertIsNone(self.db.authenticate("admin", "admin123"))
        self.assertIsNone(self.db.authenticate("cashier", "cashier123"))

    def test_the_forced_change_is_kept(self):
        self.db.rotate_first_run_passwords()
        self.assertTrue(self.db.is_default_password("admin"))
        self.assertTrue(self.db.is_default_password("cashier"))

    def test_changing_the_password_clears_the_forced_change(self):
        got = self._creds()
        self.db.change_password("admin", "my-own-password-9")
        self.assertFalse(self.db.is_default_password("admin"))
        self.assertIsNotNone(self.db.authenticate("admin", "my-own-password-9"))
        self.assertIsNone(self.db.authenticate("admin", got["admin"]))

    def test_rotating_twice_does_not_issue_a_second_password(self):
        self.db.rotate_first_run_passwords()
        self.assertEqual({}, self.db.rotate_first_run_passwords())


class ExistingDatabaseTests(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="pw688b_")
        self.addCleanup(shutil.rmtree, self.dir, True)
        self.path = os.path.join(self.dir, "pharmacy.db")
        first = database.DB(self.path)
        first.close()

    def test_a_second_open_of_the_same_file_is_not_fresh(self):
        db = database.DB(self.path)
        self.addCleanup(db.close)
        self.assertFalse(db.fresh_database)
        self.assertEqual({}, db.rotate_first_run_passwords())

    def test_a_live_database_keeps_its_passwords(self):
        # v7.19: مفيش admin123 من الأصل؛ الكلمة العشوائية اللي اتولدت مع
        # الملف هي اللي بتفضل شغالة، وrotate مش بيعمل حاجة على قاعدة شغالة.
        import json
        db = database.DB(self.path)
        self.addCleanup(db.close)
        self.assertEqual({}, db.rotate_first_run_passwords())
        cred = json.loads(db.get_setting("first_run_credentials", "") or "{}")
        self.assertIsNotNone(db.authenticate("admin", cred["admin"]))
        self.assertIsNone(db.authenticate("admin", "admin123"))

    def test_an_already_changed_account_is_never_rotated(self):
        db = database.DB(self.path)
        self.addCleanup(db.close)
        db.change_password("admin", "owner-choice-77")
        # pretend this file looked fresh — the default check must still stop it
        db.fresh_database = True
        got = db.rotate_first_run_passwords()
        self.assertNotIn("admin", got)
        self.assertIsNotNone(db.authenticate("admin", "owner-choice-77"))


class WiringTests(unittest.TestCase):
    def test_main_shows_the_passwords_once_and_only_on_a_fresh_database(self):
        src = open(os.path.join(SRC, "main.py"), encoding="utf-8").read()
        self.assertIn("db.rotate_first_run_passwords()", src)
        self.assertIn("_show_first_run_passwords", src)
        # the dialog is only opened when the call returned passwords
        self.assertIn("if _first_run:", src)
        # v7.41: main.py delegates to first_run.show_passwords, and it does
        # NOT wipe the stored passwords on read any more — they are cleared
        # only after the owner confirms he wrote them down.
        self.assertIn("first_run.show_passwords", src)
        self.assertNotIn('db.set_setting("first_run_credentials", "")', src)
        first = open(os.path.join(SRC, "first_run.py"), encoding="utf-8").read()
        self.assertIn("كتبت كلمات السر في مكان آمن", first)
        self.assertIn("clear_pending(db)", first)

    def test_the_password_is_never_written_to_the_log(self):
        src = open(os.path.join(SRC, "main.py"), encoding="utf-8").read()
        self.assertNotIn("_startup_log(str(_first_run", src)
        self.assertIn("first-run passwords issued for %d account(s)", src)

    def test_run_all_registers_this_test(self):
        src = open(os.path.join(SRC, "tests", "run_all.py"), encoding="utf-8").read()
        self.assertIn('"test_security_v688.py"', src)

    def test_the_version_string_is_bumped(self):
        src = open(os.path.join(SRC, "main.py"), encoding="utf-8").read()
        self.assertIn("v6.88", src)


if __name__ == "__main__":
    unittest.main(verbosity=2)

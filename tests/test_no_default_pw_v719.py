# -*- coding: utf-8 -*-
"""v7.19 — مفيش كلمة سر افتراضية في أي قاعدة جديدة (Finding 9).

قبل كده seed_if_empty كانت بتكتب admin/admin123 وcashier/cashier123،
وبعدها rotate_first_run_passwords بتغيّرها — بس rotate بتتنادى من main.py
بس. فلو الملف اتعمل من سيرفر الموبايل (أو البرنامج وقع قبل rotate)، كانت
admin123 بتفضل شغالة على الجهاز.

Run: python3 tests/test_no_default_pw_v719.py
"""
import io
import json
import os
import re
import shutil
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from database import DB  # noqa: E402

APP = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


class TestFreshInstall(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="nopw719_")
        self.addCleanup(shutil.rmtree, self.dir, True)
        self.path = os.path.join(self.dir, "pharmacy.db")
        self.db = DB(path=self.path)
        self.addCleanup(self.db.close)

    def test_default_passwords_do_not_work(self):
        self.assertIsNone(self.db.authenticate("admin", "admin123"))
        self.assertIsNone(self.db.authenticate("cashier", "cashier123"))

    def test_random_credentials_issued_and_working(self):
        cred = json.loads(self.db.get_setting("first_run_credentials", "") or "{}")
        self.assertEqual(sorted(cred), ["admin", "cashier"])
        self.assertIsNotNone(self.db.authenticate("admin", cred["admin"]))
        self.assertIsNotNone(self.db.authenticate("cashier", cred["cashier"]))

    def test_change_is_forced_on_first_login(self):
        self.assertEqual(self.db.get_setting("first_run_password_pending", ""), "1")
        self.assertTrue(self.db.is_default_password("admin"))

    def test_no_default_hash_in_seed_source(self):
        with io.open(os.path.join(APP, "database.py"), encoding="utf-8") as f:
            src = f.read()
        self.assertNotIn('_hash("admin123")', src)
        self.assertNotIn('_hash("cashier123")', src)

    def test_reopen_does_not_reseed(self):
        self.db.close()
        db2 = DB(path=self.path)
        self.addCleanup(db2.close)
        self.assertEqual(db2.conn.execute(
            "SELECT count(*) FROM users").fetchone()[0], 2)
        self.assertIsNone(db2.authenticate("admin", "admin123"))

    def test_upgrade_path_still_rotates_legacy_defaults(self):
        import database as _db
        p2 = os.path.join(self.dir, "legacy.db")
        db3 = DB(path=p2)
        self.addCleanup(db3.close)
        db3.conn.execute("UPDATE users SET password_hash=? WHERE username='admin'",
                         (_db._hash("admin123"),))
        db3.conn.commit()
        db3.fresh_database = True
        got = db3.rotate_first_run_passwords()
        self.assertIn("admin", got)
        self.assertIsNone(db3.authenticate("admin", "admin123"))


class TestVersion(unittest.TestCase):
    def test_version_at_least_7_19(self):
        with io.open(os.path.join(APP, "main.py"), encoding="utf-8") as f:
            m = re.search(r"صيدلية المؤسسة v(\d+)\.(\d+)", f.read())
        self.assertIsNotNone(m)
        self.assertGreaterEqual((int(m.group(1)), int(m.group(2))), (7, 19))


if __name__ == "__main__":
    unittest.main(verbosity=2)

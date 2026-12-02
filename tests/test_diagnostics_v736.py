"""v7.36: the diagnostic file keeps secrets and customer data out, and survives missing logs."""
import os
import tempfile
import unittest

import diagnostics
from database import DB


class Diagnostics(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.base = self.tmp.name
        self.db = DB(os.path.join(self.base, "p.db"))
        self.db.set_setting("first_run_password_pending", "0")

    def tearDown(self):
        self.db.close()
        self.tmp.cleanup()

    def test_scrub_removes_secrets_emails_numbers_and_user_name(self):
        t = diagnostics.scrub("password=hunter2 pin: 4821 mail a.b@x.com tel 01012345678 C:\\Users\\Mohamed\\app token=abc123")
        for bad in ("hunter2", "4821", "a.b@x.com", "01012345678", "Mohamed", "abc123"):
            self.assertNotIn(bad, t)

    def test_missing_logs_are_written_as_missing(self):
        txt = diagnostics.build_report(self.db, self.base, "v7.36")
        self.assertEqual(txt.count("MISSING"), 2)
        self.assertIn("v7.36", txt)

    def test_activity_is_summary_only(self):
        self.db._audit_row("admin", "create_sale", "INV-7 total 99.50 customer Ahmed Hassan", entity="sale", entity_id=7)
        self.db.conn.commit()
        txt = diagnostics.build_report(self.db, self.base, "v7.36")
        self.assertIn("create_sale", txt)
        for bad in ("99.50", "Ahmed", "Hassan", "INV-7"):
            self.assertNotIn(bad, txt)

    def test_write_report_names_version_and_timestamp(self):
        p = diagnostics.write_report(self.db, self.base, "v7.36", out_dir=self.base)
        self.assertTrue(os.path.basename(p).startswith("pharmacy-diagnostic-v7.36-"))
        self.assertTrue(os.path.isfile(p))


if __name__ == "__main__":
    unittest.main()

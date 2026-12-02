"""v7.21 — the app refuses to start when the database and the code disagree
about the schema version, and still migrates a normal older database forward.

Run: python3 -m unittest tests.test_schema_guard_v721 -v
"""
import os
import tempfile
import unittest

import database
from database import DB, SCHEMA_VERSION, SchemaMismatchError


class SchemaGuard(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = os.path.join(self.tmp.name, "pharmacy.db")
        db = DB(self.path)
        db.close()

    def tearDown(self):
        self.tmp.cleanup()

    def set_version(self, v):
        db = DB(self.path, init=False)
        try:
            db.conn.execute("PRAGMA user_version=%d" % v)
            db.conn.commit()
        finally:
            db.close()

    def version(self):
        db = DB(self.path, init=False)
        try:
            return db._read_schema_version()
        finally:
            db.close()

    def test_fresh_database_is_stamped_with_the_code_version(self):
        self.assertEqual(self.version(), SCHEMA_VERSION)

    def test_newer_database_than_code_refuses_and_names_both_numbers(self):
        self.set_version(SCHEMA_VERSION + 1)
        with self.assertRaises(SchemaMismatchError) as ctx:
            DB(self.path)
        text = ctx.exception.sentence
        self.assertIn(str(SCHEMA_VERSION + 1), text)
        self.assertIn(str(SCHEMA_VERSION), text)
        self.assertIn("أحدث من البرنامج", text)
        # it must not have touched the file's version on the way out
        self.assertEqual(self.version(), SCHEMA_VERSION + 1)

    def test_older_database_migrates_forward_instead_of_refusing(self):
        self.set_version(SCHEMA_VERSION - 1)
        db = DB(self.path)          # must NOT raise
        db.close()
        self.assertEqual(self.version(), SCHEMA_VERSION)

    def test_zero_version_database_migrates_forward(self):
        # every database created before this build has user_version = 0
        self.set_version(0)
        db = DB(self.path)
        db.close()
        self.assertEqual(self.version(), SCHEMA_VERSION)

    def test_migration_that_stops_half_way_refuses_with_one_sentence(self):
        self.set_version(SCHEMA_VERSION - 2)
        original = DB._migrate_v7_20

        def boom(self):
            raise RuntimeError("simulated crash in the middle of the migrations")

        DB._migrate_v7_20 = boom
        try:
            with self.assertRaises(SchemaMismatchError) as ctx:
                DB(self.path)
        finally:
            DB._migrate_v7_20 = original
        text = ctx.exception.sentence
        self.assertIn("التحديث مكانش كامل", text)
        self.assertIn(str(SCHEMA_VERSION), text)
        # the file still carries the old number: it was never stamped
        self.assertEqual(self.version(), SCHEMA_VERSION - 2)

    def test_main_shows_the_sentence_without_restoring_a_backup(self):
        import io
        here = os.path.dirname(os.path.abspath(__file__))
        src = io.open(os.path.join(here, "..", "main.py"), encoding="utf-8").read()
        guard = src.index("except SchemaMismatchError as exc:")
        restore = src.index("_try_restore_latest_backup()", guard)
        self.assertLess(guard, restore, "the schema guard must come before the auto-restore")
        tail = src[guard:restore]
        self.assertIn("_show_fatal_error", tail)
        self.assertIn("exc.sentence", tail)


if __name__ == "__main__":
    unittest.main()

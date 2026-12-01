# -*- coding: utf-8 -*-
"""v6.92 — شاشة الترخيص: عرض الحالة وحفظ المفتاح، من غير أي حجب.

Run: python3 tests/test_licence_v692.py
"""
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


class ApplyKeyTests(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="lic692_")
        self.addCleanup(shutil.rmtree, self.dir, True)
        self.db = database.DB(os.path.join(self.dir, "pharmacy.db"))
        self.addCleanup(self.db.close)

    def test_a_good_key_is_saved_and_shows_up_in_the_status(self):
        key = licensing.issue(SEED, "صيدلية النور", "2026-01-01", "2027-01-01")
        payload = licensing.apply_key(self.db, key, base=self.dir, pubkey_hex=PUB,
                                      allow_plain_fallback=True)
        self.assertEqual("صيدلية النور", payload["pharmacy"])
        st = licensing.status(self.db, now="2026-06-01", base=self.dir, pubkey_hex=PUB)
        self.assertEqual("valid", st["state"])
        self.assertEqual("صيدلية النور", st["pharmacy"])

    def test_a_bad_key_is_refused_and_nothing_is_saved(self):
        with self.assertRaises(ValueError):
            licensing.apply_key(self.db, "PHL1-nope-nope", base=self.dir, pubkey_hex=PUB)
        self.assertEqual("", licensing.load_key(self.dir))

    def test_the_raw_key_is_not_kept_in_the_database(self):
        key = licensing.issue(SEED, "صيدلية النور", "2026-01-01", "2027-01-01")
        licensing.apply_key(self.db, key, base=self.dir, pubkey_hex=PUB,
                            allow_plain_fallback=True)
        self.assertEqual("", self.db.get_setting(licensing.SET_KEY))
        self.assertEqual("صيدلية النور", self.db.get_setting(licensing.SET_PHARMACY))

    def test_saving_a_key_never_blocks_anything(self):
        key = licensing.issue(SEED, "صيدلية قديمة", "2020-01-01", "2020-12-31")
        licensing.apply_key(self.db, key, base=self.dir, pubkey_hex=PUB,
                            allow_plain_fallback=True)
        st = licensing.status(self.db, now="2026-06-01", base=self.dir, pubkey_hex=PUB)
        self.assertEqual("expired", st["state"])
        # ومع كده البيع شغال عادي — مفيش استثناء ولا رفض
        self.assertTrue(self.db.add_drug({"trade_en": "Panadol", "strength": "500mg",
                                          "form": "tab", "strips_per_box": 10,
                                          "tablets_per_strip": 10, "buy_price": 5,
                                          "sell_price": 8, "min_stock": 2}))


class WiringTests(unittest.TestCase):
    def test_the_card_exists_and_is_admin_only(self):
        self.assertTrue(os.path.exists(os.path.join(SRC, "licence_ui.py")))
        src = open(os.path.join(SRC, "ui_tabs_system.py"), encoding="utf-8").read()
        block = src.split("licence_ui.build_licence_card", 1)[0][-260:]
        self.assertIn("is_admin", block)

    def test_startup_records_the_trial_without_blocking(self):
        src = open(os.path.join(SRC, "main.py"), encoding="utf-8").read()
        self.assertIn("mark_trial_start(db)", src)
        self.assertIn("note_seen(db)", src)

    def test_run_all_registers_this_test(self):
        src = open(os.path.join(SRC, "tests", "run_all.py"), encoding="utf-8").read()
        self.assertIn('"test_licence_v692.py"', src)


if __name__ == "__main__":
    unittest.main(verbosity=2)

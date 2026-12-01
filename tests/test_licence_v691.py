# -*- coding: utf-8 -*-
"""v6.91 — الترخيص: مفتاح لكل صيدلية، تحقّق على الجهاز بدون إنترنت.

مفيش أي حجب في الإصدار ده: الملف ده بيتأكد من المفتاح والتجربة والعداد بس.
Run: python3 tests/test_licence_v691.py
"""
import datetime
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


def _issue(pharmacy="صيدلية النور", start="2026-01-01", end="2027-01-01", serial="001"):
    return licensing.issue(SEED, pharmacy, start, end, serial)


class KeyTests(unittest.TestCase):
    def test_a_key_round_trips(self):
        key = _issue()
        self.assertTrue(key.startswith("PHL1-"))
        payload = licensing.verify(key, PUB)
        self.assertEqual("صيدلية النور", payload["pharmacy"])
        self.assertEqual("2027-01-01", payload["end"])

    def test_a_changed_key_is_refused(self):
        key = _issue()
        parts = key.split("-")
        bad = parts[0] + "-" + parts[1][:-4] + ("AAAA" if parts[1][-4:] != "AAAA" else "BBBB") + "-" + parts[2]
        with self.assertRaises(ValueError):
            licensing.verify(bad, PUB)

    def test_a_key_signed_by_another_private_key_is_refused(self):
        other = licensing.issue(bytes(range(32, 64)), "صيدلية تانية", "2026-01-01", "2027-01-01")
        with self.assertRaises(ValueError):
            licensing.verify(other, PUB)

    def test_a_program_without_a_public_key_says_so(self):
        with self.assertRaises(ValueError) as ctx:
            licensing.verify(_issue(), "")
        self.assertIn("مفتاح الترخيص العام", str(ctx.exception))

    def test_garbage_is_refused_with_an_arabic_sentence(self):
        for bad in ("", "hello", "PHL1-xxx", "PHL2-AAA-BBB"):
            with self.assertRaises(ValueError) as ctx:
                licensing.verify(bad, PUB)
            self.assertTrue(str(ctx.exception))

    def test_end_before_start_is_refused(self):
        with self.assertRaises(ValueError):
            _issue(start="2027-01-01", end="2026-01-01")


class StatusTests(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="lic691_")
        self.addCleanup(shutil.rmtree, self.dir, True)
        self.db = database.DB(os.path.join(self.dir, "pharmacy.db"))
        self.addCleanup(self.db.close)

    def test_a_live_key_is_valid_then_expiring_then_grace_then_expired(self):
        key = _issue(start="2026-01-01", end="2026-06-30")
        st = licensing.status(self.db, now="2026-03-01", text=key, pubkey_hex=PUB)
        self.assertEqual("valid", st["state"])
        st = licensing.status(self.db, now="2026-06-25", text=key, pubkey_hex=PUB)
        self.assertEqual("expiring", st["state"])
        st = licensing.status(self.db, now="2026-07-02", text=key, pubkey_hex=PUB)
        self.assertEqual("grace", st["state"])
        st = licensing.status(self.db, now="2026-08-30", text=key, pubkey_hex=PUB)
        self.assertEqual("expired", st["state"])
        self.assertLess(st["days_left"], 0)

    def test_a_key_that_has_not_started_yet_still_works(self):
        key = _issue(start="2027-01-01", end="2028-01-01")
        st = licensing.status(self.db, now="2026-12-01", text=key, pubkey_hex=PUB)
        self.assertEqual("valid", st["state"])

    def test_the_trial_counts_from_the_first_run(self):
        licensing.mark_trial_start(self.db, now="2026-12-01")
        st = licensing.status(self.db, now="2026-12-01")
        self.assertEqual("trial", st["state"])
        self.assertEqual(30, st["days_left"])
        st = licensing.status(self.db, now="2026-12-20")
        self.assertEqual(11, st["days_left"])
        st = licensing.status(self.db, now="2027-01-15")
        self.assertEqual("trial_over", st["state"])

    def test_the_trial_start_is_written_once(self):
        licensing.mark_trial_start(self.db, now="2026-12-01")
        licensing.mark_trial_start(self.db, now="2026-12-20")
        self.assertEqual("2026-12-01", self.db.get_setting(licensing.SET_TRIAL_START))

    def test_moving_the_clock_back_does_not_extend_the_trial(self):
        licensing.mark_trial_start(self.db, now="2026-12-01")
        licensing.note_seen(self.db, now="2027-01-10")   # seen far ahead once
        st = licensing.status(self.db, now="2026-12-02")  # clock set back
        self.assertEqual("trial_over", st["state"])

    def test_an_invalid_key_is_reported_not_crashed(self):
        st = licensing.status(self.db, now="2026-12-01", text="PHL1-zzz-zzz", pubkey_hex=PUB)
        self.assertEqual("invalid", st["state"])
        self.assertTrue(st["message"])

    def test_no_key_and_no_trial_is_none(self):
        self.assertEqual("none", licensing.status(self.db, now="2026-12-01")["state"])


class StorageTests(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="lic691b_")
        self.addCleanup(shutil.rmtree, self.dir, True)

    def test_the_key_is_not_stored_in_clear_text(self):
        key = _issue()
        try:
            licensing.save_key(self.dir, key)
        except ValueError:
            # no DPAPI on this machine (not Windows) — that is the safe answer
            self.assertEqual("", licensing.load_key(self.dir))
            return
        with open(licensing.key_path(self.dir), "rb") as f:
            raw = f.read()
        self.assertNotIn(key.encode("utf-8"), raw)

    def test_the_test_fallback_round_trips(self):
        key = _issue()
        licensing.save_key(self.dir, key, allow_plain_fallback=True)
        self.assertEqual(key, licensing.load_key(self.dir))


class MessagesTests(unittest.TestCase):
    def test_every_state_has_an_arabic_sentence(self):
        for state in ("valid", "expiring", "grace", "expired", "trial",
                      "trial_over", "invalid", "none"):
            msg = licensing.message_for(state, 5)
            self.assertTrue(msg, state)
            self.assertNotIn("Error", msg)

    def test_nothing_in_this_release_blocks_a_sale(self):
        src = open(os.path.join(SRC, "licensing.py"), encoding="utf-8").read()
        self.assertIn("مفيش أي حاجة هنا بتمنع البيع", src)
        # لا توجد أي دالة بترمي استثناء من نوع منع البيع
        self.assertNotIn("raise PermissionError", src)


class WiringTests(unittest.TestCase):
    def test_the_tool_exists_and_never_ships_the_private_key(self):
        self.assertTrue(os.path.exists(os.path.join(SRC, "tools", "licence_tool.py")))
        gi = open(os.path.join(SRC, ".gitignore"), encoding="utf-8").read()
        self.assertIn("licence_private.key", gi)

    def test_run_all_registers_this_test(self):
        src = open(os.path.join(SRC, "tests", "run_all.py"), encoding="utf-8").read()
        self.assertIn('"test_licence_v691.py"', src)


if __name__ == "__main__":
    unittest.main(verbosity=2)

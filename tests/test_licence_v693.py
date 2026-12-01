# -*- coding: utf-8 -*-
"""v6.93 — بوابة الترخيص: وقف البيع الجديد بس، ومقفول افتراضياً.

Run: python3 tests/test_licence_v693.py
"""
import datetime
import os
import shutil
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import database
import delivery
import licensing
import update_signing

SRC = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SEED = bytes(range(32))
PUB = update_signing.public_key(SEED).hex()


def _day(offset):
    return (datetime.date.today() + datetime.timedelta(days=offset)).isoformat()


class GateTests(unittest.TestCase):
    def setUp(self):
        self._old_pub = licensing.LICENCE_PUBKEY_HEX
        licensing.LICENCE_PUBKEY_HEX = PUB
        self.addCleanup(setattr, licensing, "LICENCE_PUBKEY_HEX", self._old_pub)
        self.dir = tempfile.mkdtemp(prefix="lic693_")
        self.addCleanup(shutil.rmtree, self.dir, True)
        self.db = database.DB(os.path.join(self.dir, "pharmacy.db"))
        self.addCleanup(self.db.close)
        self.sup = self.db.add_supplier("مورد", "0100", "")
        self.drug = self.db.add_drug({"trade_en": "Panadol", "strength": "500mg",
                                      "form": "tab", "strips_per_box": 10,
                                      "tablets_per_strip": 10, "buy_price": 5,
                                      "sell_price": 8, "min_stock": 2})
        self.db.record_purchase(
            self.sup, "PUR-1",
            [{"drug": self.db.get_drug(self.drug), "qty_boxes": 10, "buy_price": 5.0,
              "sell_price": 8.0, "batch_no": "B1", "expiry": "2030-12-31"}],
            paid=50.0, user="t")

    # ---------- helpers ----------
    def _save_key(self, start, end):
        key = licensing.issue(SEED, "صيدلية النور", start, end)
        licensing.apply_key(self.db, key, base=self.dir, pubkey_hex=PUB,
                            allow_plain_fallback=True)
        return key

    def _sell(self, **kw):
        return self.db.create_sale("t", [{"drug": self.db.get_drug(self.drug),
                                          "pack_level": "box",
                                          "qty_display": 1}], **kw)

    def _order(self):
        return delivery.create_order(
            self.db, [{"drug_id": self.drug, "pack_level": "box",
                       "qty_display": 1, "qty_units": 10, "unit_price": 8.0,
                       "line_total": 8.0}], customer_name="عميل",
            phone="0100", address="شارع", entered_by="t")

    # ---------- the switch ----------
    def test_the_switch_is_off_by_default_on_a_fresh_database(self):
        self.assertFalse(licensing.enforce_enabled(self.db))
        self.assertEqual("off", self.db.get_setting("licence_enforce", "off"))

    def test_an_expired_licence_still_sells_while_the_switch_is_off(self):
        self._save_key(_day(-400), _day(-10))
        self.assertEqual("expired",
                         licensing.effective(self.db, base=self.dir)["state"])
        sid, no, total, change = self._sell()
        self.assertTrue(sid)
        self.assertTrue(no)
        self.assertEqual("", licensing.sale_blocked_message(self.db))

    def test_the_switch_on_blocks_a_new_sale_with_one_arabic_sentence(self):
        self._save_key(_day(-400), _day(-10))
        licensing.set_enforce(self.db, True)
        with self.assertRaises(ValueError) as ctx:
            self._sell()
        self.assertIn("متوقف", str(ctx.exception))
        # ومفيش فاتورة اتكتبت
        self.assertEqual(0, self.db.conn.execute(
            "SELECT count(*) AS n FROM sales").fetchone()["n"])

    def test_the_switch_on_does_not_block_a_valid_licence(self):
        self._save_key(_day(-10), _day(300))
        licensing.set_enforce(self.db, True)
        self.assertEqual("", licensing.sale_blocked_message(self.db))
        sid, no, total, change = self._sell()
        self.assertTrue(sid)

    def test_the_grace_days_still_sell(self):
        self._save_key(_day(-400), _day(-2))
        licensing.set_enforce(self.db, True)
        self.assertEqual("grace",
                         licensing.effective(self.db, base=self.dir)["state"])
        self.assertEqual("", licensing.sale_blocked_message(self.db))
        sid, no, total, change = self._sell()
        self.assertTrue(sid)

    def test_a_finished_trial_blocks_when_the_switch_is_on(self):
        self.db.set_setting(licensing.SET_TRIAL_START, _day(-40))
        self.db.set_setting(licensing.SET_SEEN_MAX, _day(-40))
        self.assertEqual("trial_over",
                         licensing.effective(self.db, base=self.dir)["state"])
        self.assertEqual("", licensing.sale_blocked_message(self.db))   # مقفول
        licensing.set_enforce(self.db, True)
        self.assertIn("التجربة", licensing.sale_blocked_message(self.db))
        with self.assertRaises(ValueError):
            self._sell()

    def test_a_broken_key_falls_back_to_the_trial_and_never_locks_a_paid_shop(self):
        self.db.set_setting(licensing.SET_TRIAL_START, _day(-1))
        self.db.set_setting(licensing.SET_SEEN_MAX, _day(-1))
        licensing.save_key(self.dir, "PHL1-nope-nope", allow_plain_fallback=True)
        licensing.set_enforce(self.db, True)
        self.assertEqual("trial",
                         licensing.effective(self.db, base=self.dir)["state"])
        self.assertEqual("", licensing.sale_blocked_message(self.db))
        sid, no, total, change = self._sell()
        self.assertTrue(sid)

    # ---------- only new sales and new delivery orders ----------
    def test_a_new_delivery_order_is_blocked_by_the_same_switch(self):
        self._save_key(_day(-400), _day(-10))
        self.assertEqual(1, self._order())
        licensing.set_enforce(self.db, True)
        with self.assertRaises(ValueError) as ctx:
            self._order()
        self.assertIn("متوقف", str(ctx.exception))

    def test_reads_reports_and_master_data_keep_working_when_blocked(self):
        sid, no, total, change = self._sell()
        self._save_key(_day(-400), _day(-10))
        licensing.set_enforce(self.db, True)
        # قراءة وتقارير — الفاتورة اللي اتعملت قبل الحجب لسه بتتقرا
        self.assertEqual(1, len(self.db.sales_on()))
        self.assertTrue(self.db.sale_detail(sid))
        self.assertTrue(self.db.get_drug(self.drug))
        # بيانات أساسية وإضافة صنف
        self.assertTrue(self.db.add_drug({"trade_en": "Aspirin", "strength": "81mg",
                                          "form": "tab", "strips_per_box": 10,
                                          "tablets_per_strip": 10, "buy_price": 2,
                                          "sell_price": 4, "min_stock": 1}))
        # استلام بضاعة (شراء) مش بيع
        self.db.record_purchase(
            self.sup, "PUR-2",
            [{"drug": self.db.get_drug(self.drug), "qty_boxes": 1, "buy_price": 5.0,
              "sell_price": 8.0, "batch_no": "B2", "expiry": "2030-12-31"}],
            paid=5.0, user="t")

    def test_a_retry_of_a_sale_already_created_still_returns_it(self):
        sid, no, total, change = self._sell(client_ref="ref-1")
        self._save_key(_day(-400), _day(-10))
        licensing.set_enforce(self.db, True)
        again = self._sell(client_ref="ref-1")
        self.assertEqual(sid, again[0])
        self.assertEqual(no, again[1])

    # ---------- the warning ----------
    def test_the_warning_shows_up_in_the_last_week_only(self):
        self._save_key(_day(-300), _day(3))
        self.assertIn("قرب يخلص", licensing.warning_text(self.db))
        self._save_key(_day(-300), _day(200))
        self.assertEqual("", licensing.warning_text(self.db))

    def test_the_warning_never_blocks_anything(self):
        self._save_key(_day(-400), _day(-1))
        self.assertIn("سماح", licensing.warning_text(self.db))
        sid, no, total, change = self._sell()
        self.assertTrue(sid)


class WiringTests(unittest.TestCase):
    def _src(self, *parts):
        return open(os.path.join(SRC, *parts), encoding="utf-8").read()

    def test_the_sale_gate_is_in_create_sale_only(self):
        src = self._src("database.py")
        self.assertIn("sale_blocked_message(self)", src)
        # بعد فحص client_ref — إعادة الإرسال ترجّع الفاتورة مش رفض
        self.assertLess(src.index('"SELECT * FROM sales WHERE client_ref=?"'),
                        src.index("sale_blocked_message(self)"))

    def test_the_delivery_gate_is_in_create_order(self):
        self.assertIn("sale_blocked_message(db)", self._src("delivery.py"))

    def test_editing_a_sale_is_not_gated(self):
        src = self._src("database.py")
        start = src.index("def _edit_sale_impl")
        end = src.index("def ", start + 10)
        self.assertNotIn("sale_blocked_message", src[start:end])

    def test_the_switch_is_a_tracked_admin_setting(self):
        src = self._src("database.py")
        self.assertIn('"licence_enforce"', src)
        block = src[src.index("_TRACKED_SETTINGS"):src.index("def set_setting")]
        self.assertIn("licence_enforce", block)

    def test_startup_shows_the_warning_to_the_admin_only_by_default(self):
        src = self._src("main.py")
        self.assertIn("warning_text(db)", src)
        self.assertIn("self.is_admin or", src)

    def test_the_tool_can_turn_the_switch_on_for_one_pharmacy(self):
        self.assertIn("def cmd_enforce", self._src("tools", "licence_tool.py"))

    def test_run_all_registers_this_test(self):
        self.assertIn('"test_licence_v693.py"',
                      self._src("tests", "run_all.py"))


if __name__ == "__main__":
    unittest.main(verbosity=2)

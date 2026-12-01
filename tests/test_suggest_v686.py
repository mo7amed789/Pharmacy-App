# -*- coding: utf-8 -*-
"""v6.86 — اقتراحات البحث في نافذة الطلبية."""
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import database
import delivery

SRC = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def make_db():
    d = tempfile.mkdtemp(prefix="sug686_")
    db = database.DB(path=os.path.join(d, "t.db"))
    rows = [
        ("بانادول اكسترا", "Panadol Extra", 45, 60),
        ("بانادول", "Panadol", 35, 20),
        ("اوجمنتين ١ جم", "Augmentin 1g", 120, 8),
    ]
    for ar, en, price, qty in rows:
        db.conn.execute(
            "INSERT INTO drugs (trade_ar, trade_en, sell_price, strips_per_box,"
            " tablets_per_strip, min_stock) VALUES (?,?,?,2,10,0)", (ar, en, price))
        did = db.conn.execute("SELECT last_insert_rowid() id").fetchone()["id"]
        db.conn.execute(
            "INSERT INTO batches (drug_id, batch_no, expiry, qty_units, buy_price_unit)"
            " VALUES (?,?,?,?,?)", (did, "B%d" % did, "2027-12-31", qty, price / 2))
    db.conn.execute("INSERT INTO barcodes (drug_id, barcode) VALUES (1,'6221001234567')")
    db.conn.commit()
    return db


class SuggestionTests(unittest.TestCase):
    def setUp(self):
        self.db = make_db()

    def tearDown(self):
        self.db.close()

    def test_a_partial_word_anywhere_in_the_name_matches(self):
        names = [h["name"] for h in delivery.search_suggestions(self.db, "اكسترا")]
        self.assertIn("بانادول اكسترا", names)
        self.assertNotIn("اوجمنتين ١ جم", names)

    def test_the_search_is_normalised_for_alef_and_ya(self):
        # المستخدم بيكتب من غير همزات — لازم يلاقي
        self.assertTrue(delivery.search_suggestions(self.db, "اوجمنتين"))
        self.assertTrue(delivery.search_suggestions(self.db, "أوجمنتين"))

    def test_every_suggestion_carries_price_and_stock(self):
        hits = delivery.search_suggestions(self.db, "بانادول")
        self.assertTrue(hits)
        for h in hits:
            self.assertIn("price", h)
            self.assertIn("stock", h)
            self.assertGreater(h["price"], 0)
        by_name = {h["name"]: h for h in hits}
        self.assertEqual(by_name["بانادول"]["stock"], 20)
        self.assertEqual(by_name["بانادول اكسترا"]["stock"], 60)

    def test_an_exact_barcode_is_a_single_item_and_flagged(self):
        hits = delivery.search_suggestions(self.db, "6221001234567")
        self.assertEqual(len(hits), 1)
        self.assertTrue(hits[0]["barcode"])
        self.assertEqual(hits[0]["name"], "بانادول اكسترا")

    def test_a_name_never_sets_the_barcode_flag(self):
        for h in delivery.search_suggestions(self.db, "بانادول"):
            self.assertFalse(h["barcode"])

    def test_empty_or_one_letter_returns_nothing(self):
        self.assertEqual(delivery.search_suggestions(self.db, ""), [])
        self.assertEqual(delivery.search_suggestions(self.db, "ب"), [])

    def test_the_limit_is_respected(self):
        self.assertLessEqual(len(delivery.search_suggestions(self.db, "ا", limit=2)), 2)
        self.assertLessEqual(len(delivery.search_suggestions(self.db, "بان", limit=1)), 1)


class DialogWiringTests(unittest.TestCase):
    def setUp(self):
        self.src = open(os.path.join(SRC, "ui_delivery.py"), encoding="utf-8").read()

    def test_the_list_is_wired_to_typing_and_closes_when_empty(self):
        self.assertIn("e_search.textChanged.connect", self.src)
        self.assertIn("debounce", self.src)
        self.assertIn("refresh_pop", self.src)
        self.assertIn("pop.hide()", self.src)

    def test_the_list_stays_inside_the_dialog_and_above_the_save_button(self):
        self.assertIn("def place_pop", self.src)
        self.assertIn("b_save.mapTo(win", self.src)
        self.assertIn("pop.setGeometry", self.src)

    def test_keys_move_pick_and_close(self):
        self.assertIn("Qt.Key_Down", self.src)
        self.assertIn("Qt.Key_Up", self.src)
        self.assertIn("Qt.Key_Escape", self.src)
        self.assertIn("QEvent.FocusOut", self.src)

    def test_a_barcode_does_not_open_a_list(self):
        self.assertIn('hits[0].get("barcode")', self.src)


if __name__ == "__main__":
    unittest.main(verbosity=2)

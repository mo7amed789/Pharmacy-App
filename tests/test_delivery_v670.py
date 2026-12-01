# -*- coding: utf-8 -*-
"""v6.70 — الدليفري (الدفعة ب): قراية رسالة الواتساب + مولّد الـQR.

الـQR اتقارن وقت كتابته مع مكتبة qrcode المرجعية خلية بخلية (كل النسخ
1..6 وكل الماسكات التمانية). الاختبار هنا بيقفل الناتج بالظبط عشان أي
تغيير يكسر الاختبار بدل ما يوصل للصيدلي.
"""
import hashlib
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import database
import delivery
import qr_tools


def fresh_db():
    d = tempfile.mkdtemp(prefix="dlv670_")
    db = database.DB(path=os.path.join(d, "t.db"))
    for ar, en, sci, pr in (
            ("بانادول 500 مجم", "Panadol 500", "Paracetamol", 35),
            ("فولتارين 50 مجم", "Voltaren 50", "Diclofenac", 60),
            ("أوجمنتين 1 جم", "Augmentin 1g", "Amoxicillin", 120)):
        db.conn.execute(
            "INSERT INTO drugs (trade_ar, trade_en, scientific, sell_price)"
            " VALUES (?,?,?,?)", (ar, en, sci, pr))
    db.conn.commit()
    return db


class TestWhatsAppParse(unittest.TestCase):
    MSG = """لو سمحت عايز اطلب:
2 بانادول 500
1 فولتارين 50
اوجمنتين 1 جم عدد 1
تليفون 01098765432
العنوان: شارع الجمهورية عمارة 12 الدور التالت شقة 5 المنصورة
شكرا"""

    def test_phone_and_address(self):
        db = fresh_db()
        r = delivery.parse_whatsapp(self.MSG, db)
        self.assertEqual(r["phone"], "01098765432")
        self.assertIn("شارع الجمهورية", r["address"])

    def test_items_matched_with_quantities(self):
        db = fresh_db()
        r = delivery.parse_whatsapp(self.MSG, db)
        self.assertEqual(len(r["items"]), 3)
        names = [it["suggestions"][0]["name"] for it in r["items"]]
        self.assertIn("بانادول 500 مجم", names)
        self.assertIn("فولتارين 50 مجم", names)
        self.assertIn("أوجمنتين 1 جم", names)   # بألف ممدودة في المخزن وبدونها في الرسالة
        qtys = [it["qty"] for it in r["items"]]
        self.assertEqual(qtys, [2, 1, 1])

    def test_arabic_digits(self):
        db = fresh_db()
        r = delivery.parse_whatsapp("٣ بانادول 500\nتليفون ٠١٠٩٨٧٦٥٤٣٢", db)
        self.assertEqual(r["items"][0]["qty"], 3)
        self.assertEqual(r["phone"], "01098765432")

    def test_unknown_line_is_not_invented(self):
        db = fresh_db()
        r = delivery.parse_whatsapp("حاجة مش موجودة خالص", db)
        self.assertEqual(r["items"], [])
        self.assertEqual(len(r["unmatched"]), 1)

    def test_parser_never_writes(self):
        db = fresh_db()
        before = db.conn.execute("SELECT COUNT(*) c FROM delivery_orders").fetchone()["c"]
        delivery.parse_whatsapp(self.MSG, db)
        after = db.conn.execute("SELECT COUNT(*) c FROM delivery_orders").fetchone()["c"]
        self.assertEqual(before, after)


class TestQR(unittest.TestCase):
    def _hash(self, text, **kw):
        m = qr_tools.make(text, **kw)
        flat = "".join("1" if c else "0" for row in m for c in row)
        return len(m), hashlib.sha256(flat.encode()).hexdigest()[:16]

    def test_known_matrices(self):
        # القيم دي اتأكدت ضد مكتبة qrcode المرجعية خلية بخلية.
        self.assertEqual(self._hash("DLV-20261201-0001"), (25, "081c0c4bec0cab5e"))
        self.assertEqual(self._hash("1234", mask=2), (21, "e3239e893c71d920"))
        self.assertEqual(
            self._hash("https://192.168.137.1:8443/driver?o=DLV-20261201-0001"),
            (33, "6d5beb5041835488"))

    def test_version_picked_by_length(self):
        self.assertEqual(qr_tools.pick_version(4), 1)
        self.assertEqual(qr_tools.pick_version(17), 2)
        self.assertEqual(qr_tools.pick_version(50), 4)

    def test_too_long_refused(self):
        with self.assertRaises(ValueError):
            qr_tools.make("q" * 200)

    def test_matrix_is_square_and_binary(self):
        m = qr_tools.make("DLV-20261201-0001")
        self.assertEqual(len(m), len(m[0]))
        for row in m:
            for c in row:
                self.assertIn(c, (0, 1))

    def test_finder_patterns_present(self):
        m = qr_tools.make("DLV-20261201-0001")
        n = len(m)
        for (r0, c0) in ((0, 0), (0, n - 7), (n - 7, 0)):
            self.assertEqual(m[r0][c0], 1)
            self.assertEqual(m[r0 + 6][c0 + 6], 1)
            self.assertEqual(m[r0 + 1][c0 + 1], 0)


if __name__ == "__main__":
    unittest.main(verbosity=2)

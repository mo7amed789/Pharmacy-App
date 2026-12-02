# -*- coding: utf-8 -*-
"""v7.13 — فحص سلامة ملف قاعدة البيانات عند التشغيل.

اللي الاختبارات دي بتحرسه:

1. ملف قاعدة بيانات فيه صفحة تالفة في النص بيفتح عادي، والبرنامج كان
   بيشتغل عليه ويقع بعدين في نص شغل برسالة عامة ملهاش علاقة بالسبب.
   دلوقتي الفحص بيقول من الأول: الملف تعبان (ومش بيرمي استثناء).
2. الفحص على ملف سليم لازم يقول سليم — وإلا كل تشغيل هيطلع تحذير كذاب
   والمدير هيتعلم يتجاهله.
3. الفحص مش بيغيّر أي بيانات ومش بيكتب في الملف.
4. الفحص مربوط بالتشغيل (بعد ما النافذة تطلع) والنسخة ٧.١٣ أو أحدث.

Run: python3 tests/test_health_v713.py
"""
import io
import os
import re
import shutil
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from database import DB  # noqa: E402

APP = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


class _Base(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="health713_")
        self.addCleanup(shutil.rmtree, self.dir, True)
        self.path = os.path.join(self.dir, "pharmacy.db")
        self.db = DB(path=self.path)
        self.addCleanup(self.db.close)
        self.db.set_actor("admin")

    def _drug(self, en, ar, qty=10):
        return self.db.add_drug({"trade_en": en, "trade_ar": ar, "form": "tab",
                                 "buy_price": 10.0, "sell_price": 20.0,
                                 "strips_per_box": 2, "tablets_per_strip": 10})


class TestHealthy(_Base):
    def test_healthy_file_is_ok(self):
        self._drug("Panadol", "بنادول")
        ok, detail = self.db.health_check()
        self.assertTrue(ok, "ملف سليم اتقال عنه تعبان: %r" % (detail,))
        self.assertTrue(str(detail).strip())

    def test_healthy_file_full_check_is_ok(self):
        self._drug("Augmentin", "اوجمنتين")
        ok, detail = self.db.health_check(full=True)
        self.assertTrue(ok, "integrity_check رفض ملف سليم: %r" % (detail,))

    def test_check_changes_nothing(self):
        self._drug("Cataflam", "كتافلام", qty=7)
        before = self.db.conn.execute(
            "SELECT count(*) FROM drugs").fetchone()[0]
        before_qty = self.db.conn.execute(
            "SELECT coalesce(sum(qty_units), 0) FROM batches").fetchone()[0]
        self.db.health_check()
        self.db.health_check(full=True)
        after = self.db.conn.execute(
            "SELECT count(*) FROM drugs").fetchone()[0]
        after_qty = self.db.conn.execute(
            "SELECT coalesce(sum(qty_units), 0) FROM batches").fetchone()[0]
        self.assertEqual(before, after)
        self.assertEqual(before_qty, after_qty)


class TestCorrupt(_Base):
    def db_page_size(self):
        return 4096

    def _corrupt_middle(self):
        """نكتب بايتات عشوائية في صفحة في نص الملف.

        الصفحة الأولى (اللي فيها الهيدر) بنسيبها سليمة — ده بالظبط
        الحالة اللي كانت بتعدي: الملف بيفتح، وبعدين يقع في نص شغل.
        """
        self._drug("Panadol", "بنادول")
        self.db.close()
        size = os.path.getsize(self.path)
        self.assertGreater(size, 8192 * 3, "الملف صغير أوي للاختبار")
        page = self.db_page_size()
        with open(self.path, "r+b") as f:
            f.seek(page * 2)                 # الصفحة التالتة بالكامل
            f.write(b"\xde\xad\xbe\xef" * (page // 4))
        self.db = DB(path=self.path, init=False)
        self.addCleanup(self.db.close)


    def test_corrupt_page_reported_not_raised(self):
        self._corrupt_middle()
        try:
            ok, detail = self.db.health_check()
        except Exception as exc:            # ده بالظبط اللي مش عايزينه
            self.fail("الفحص رمى استثناء بدل ما يرجّع نتيجة: %r" % (exc,))
        self.assertFalse(ok, "صفحة تالفة والفاحص قال سليم")
        self.assertTrue(str(detail).strip(), "مفيش تفاصيل تشرح المشكلة")

    def test_corrupt_page_full_check_also_catches_it(self):
        self._corrupt_middle()
        ok, detail = self.db.health_check(full=True)
        self.assertFalse(ok)
        self.assertTrue(str(detail).strip())


class TestWiring(unittest.TestCase):
    def _main(self):
        with io.open(os.path.join(APP, "main.py"), encoding="utf-8") as f:
            return f.read()

    def test_startup_calls_health_check(self):
        src = self._main()
        self.assertIn("health_check(", src,
                      "main.py مش بينادي فحص السلامة خالص")
        self.assertIn("singleShot(1500", src,
                      "الفحص مش مؤجّل لبعد ما النافذة تطلع")

    def test_banner_names_the_problem(self):
        src = self._main()
        self.assertIn("db health check FAILED", src)
        self.assertIn("health_check_failed", src)

    def test_version_at_least_7_13(self):
        m = re.search(r"صيدلية المؤسسة v(\d+)\.(\d+)", self._main())
        self.assertIsNotNone(m, "مفيش رقم نسخة في main.py")
        self.assertGreaterEqual((int(m.group(1)), int(m.group(2))), (7, 13),
                                "النسخة أقدم من ٧.١٣")


if __name__ == "__main__":
    unittest.main(verbosity=2)

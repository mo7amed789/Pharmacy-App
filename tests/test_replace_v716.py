# -*- coding: utf-8 -*-
"""v7.16 — استبدال قاعدة البيانات الشغّالة بأمان.

اللي الاختبارات دي بتحرسه (شروط ماين الستة):

1. أي فشل في أي نقطة من الاستبدال بيسيب الملف الشغّال قابل للفتح وبنفس
   الفواتير والمخزون. بنجرّب الفشل عند كل نقطة: بعد نسخة الأمان، بعد تجهيز
   الملف الجديد، بعد نسخ القديم، بعد الاستبدال الذرّي، وبعد الفحص.
2. النجاح بيحط الجديد بالظبط، ونسخة الأمان فيها القديم بالظبط.
3. نسخ الأمان مش بتتراكم: بتفضل أحدث خمسة، والتنظيف بيحصل بعد نجاح بس،
   ونسخة الاستعادة الحالية مبتتمسحش أبداً.
4. مفيش استعادة تلقائية عند التشغيل — الاستعادة قرار بني آدم.
5. الشاشة بقى فيها مسار استعادة واحد (زر واحد بينادي do_restore).

Run: python3 tests/test_replace_v716.py
"""
import io
import os
import re
import shutil
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import restore_core as rc  # noqa: E402
from database import DB  # noqa: E402

APP = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _build(path, n_sales):
    db = DB(path=path)
    db.set_actor("admin")
    did = db.add_drug({"trade_en": "Panadol", "trade_ar": "بنادول",
                       "form": "tab", "buy_price": 10.0, "sell_price": 20.0,
                       "strips_per_box": 2, "tablets_per_strip": 10})
    db.open_shift("admin", 500.0)
    db.conn.execute(
        "INSERT INTO batches (drug_id,batch_no,expiry,qty_units,buy_price_unit,"
        "created_at) VALUES (?,?,?,?,?,?)",
        (did, "B", "2027-06-30", 5000, 0.5, "2026-11-01T09:00:00"))
    db.conn.commit()
    for _ in range(n_sales):
        db.create_sale_from_items("admin", [{"drug_id": did, "unit": "box", "qty": 1}],
                                  payment_method="cash", source="pc")
    db.close()
    return did


class TestReplace(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="replace716_")
        self.addCleanup(shutil.rmtree, self.dir, True)
        self.a = os.path.join(self.dir, "A.db")
        self.b = os.path.join(self.dir, "B.db")
        _build(self.a, 1)
        _build(self.b, 3)
        self.live_dir = os.path.join(self.dir, "live")
        os.makedirs(self.live_dir)
        self.live = os.path.join(self.live_dir, "pharmacy.db")
        self.addCleanup(rc._inject_failure, None)

    def _reset_live(self):
        shutil.copyfile(self.a, self.live)
        for s in ("-wal", "-shm"):
            if os.path.exists(self.live + s):
                os.unlink(self.live + s)

    def test_every_failure_point_keeps_live_intact(self):
        a_sum = rc.summary(self.a)
        for point in ("after_safety", "after_stage", "after_old_copy",
                      "after_replace", "after_check"):
            self._reset_live()
            rc._inject_failure(point)
            with self.assertRaises(rc.RestoreError, msg=point):
                rc.replace_live(self.live, self.b, self.live_dir)
            ok, detail = rc.check_file(self.live)
            self.assertTrue(ok, "%s: الملف الشغّال مش سليم (%s)" % (point, detail))
            self.assertEqual(rc.summary(self.live), a_sum,
                             "%s: الملف الشغّال اتغيّر" % point)

    def test_success_swaps_and_safety_holds_old(self):
        self._reset_live()
        res = rc.replace_live(self.live, self.b, self.live_dir)
        self.assertEqual(rc.summary(self.live), rc.summary(self.b))
        self.assertTrue(rc.check_file(res["safety"])[0])
        self.assertEqual(rc.summary(res["safety"]), rc.summary(self.a))

    def test_corrupt_restored_file_refused_before_anything(self):
        bad = os.path.join(self.dir, "bad.db")
        open(bad, "wb").write(b"not a database at all")
        self._reset_live()
        with self.assertRaises(rc.RestoreError):
            rc.replace_live(self.live, bad, self.live_dir)
        self.assertEqual(rc.summary(self.live), rc.summary(self.a))
        self.assertEqual([f for f in os.listdir(self.live_dir)
                          if f.startswith("pharmacy.db.before-restore-")], [])

    def test_safety_copies_pruned_to_five_after_success_only(self):
        self._reset_live()
        # ست نسخ أمان قديمة صناعية
        for i in range(6):
            open(os.path.join(self.live_dir,
                              "pharmacy.db.before-restore-2026010%d_000000" % (i + 1)),
                 "wb").write(b"x")
        before = len([f for f in os.listdir(self.live_dir)
                      if f.startswith("pharmacy.db.before-restore-")])
        self.assertEqual(before, 6)
        res = rc.replace_live(self.live, self.b, self.live_dir)
        after = [f for f in os.listdir(self.live_dir)
                 if f.startswith("pharmacy.db.before-restore-")]
        self.assertLessEqual(len(after), 5)
        self.assertIn(os.path.basename(res["safety"]), after)

    def test_failure_does_not_prune(self):
        self._reset_live()
        for i in range(6):
            open(os.path.join(self.live_dir,
                              "pharmacy.db.before-restore-2026010%d_000000" % (i + 1)),
                 "wb").write(b"x")
        rc._inject_failure("after_replace")
        with self.assertRaises(rc.RestoreError):
            rc.replace_live(self.live, self.b, self.live_dir)
        kept = [f for f in os.listdir(self.live_dir)
                if f.startswith("pharmacy.db.before-restore-")]
        self.assertGreaterEqual(len(kept), 6)


class TestWiring(unittest.TestCase):
    def _src(self, name):
        with io.open(os.path.join(APP, name), encoding="utf-8") as f:
            return f.read()

    def test_no_automatic_restore_on_startup(self):
        src = self._src("main.py")
        self.assertNotIn("restore_core", src)
        self.assertNotIn("replace_live", src)
        self.assertNotIn("do_restore", src)

    def test_single_restore_path(self):
        src = self._src("ui_tabs_system.py")
        self.assertEqual(src.count("def do_restore(self):"), 1)
        self.assertIn("restore_core", src)
        self.assertNotIn("DB.verify_backup(path)", src)

    def test_restore_asks_for_passphrase_and_names_target(self):
        src = self._src("ui_tabs_system.py")
        self.assertIn("QLineEdit.Password", src)
        self.assertIn("pharmacy_name", src)
        self.assertIn("آخر فاتورة", src)
        self.assertIn("safety_dest", src)

    def test_version_at_least_7_16(self):
        m = re.search(r"صيدلية المؤسسة v(\d+)\.(\d+)", self._src("main.py"))
        self.assertIsNotNone(m)
        self.assertGreaterEqual((int(m.group(1)), int(m.group(2))), (7, 16))


if __name__ == "__main__":
    unittest.main(verbosity=2)

# -*- coding: utf-8 -*-
"""v6.62 - تنبيهات الصلاحية على درجتين (3 و6 شهور)، عتبات لكل صيدلية،
وقائمة أسبوع قابلة للطباعة. قراءة فقط: مفيش شطب أو خصم تلقائي."""
import os
import shutil
import sys
import tempfile
import unittest
from datetime import date, timedelta

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
HERE = os.path.dirname(os.path.abspath(__file__))
APP = os.path.abspath(os.path.join(HERE, ".."))
sys.path.insert(0, APP)


def _drug(db, code, days_from_today, qty=10):
    db.add_drug({
        "trade_en": "drug %s" % code, "trade_ar": "دواء %s" % code,
        "scientific": "s", "form": "Tabs", "strength": "500mg",
        "strips_per_box": 1, "tablets_per_strip": 10,
        "buy_price": 10, "sell_price": 20,
    })
    row = db.conn.execute("SELECT id FROM drugs WHERE trade_en=?", ("drug %s" % code,)).fetchone()
    exp = (date.today() + timedelta(days=days_from_today)).isoformat()
    # تشغيلة بتتكتب مباشرة: add_batch بيرفض تاريخ في الماضي، والتست محتاج تشغيلة منتهية
    db.conn.execute(
        "INSERT INTO batches (drug_id, batch_no, expiry, qty_units, buy_price_unit, created_at)"
        " VALUES (?,?,?,?,?,datetime('now'))",
        (row["id"], "B%s" % code, exp, qty, 1.0),
    )
    db.conn.commit()
    return row["id"]


class ExpiryAlertsV662(unittest.TestCase):
    def setUp(self):
        from database import DB
        self.work = tempfile.mkdtemp(prefix="v662_")
        self.db = DB(path=os.path.join(self.work, "t.db"))

    def tearDown(self):
        try:
            self.db.close()
        finally:
            shutil.rmtree(self.work, ignore_errors=True)

    def test_default_thresholds_are_three_and_six_months(self):
        self.assertEqual(self.db.expiry_alert_days(), (90, 180))

    def test_thresholds_come_from_the_pharmacy_settings(self):
        self.db.set_setting("expiry_near_days", 30)
        self.db.set_setting("expiry_far_days", 120)
        self.assertEqual(self.db.expiry_alert_days(), (30, 120))
        # البعيد مش أقل من القريب
        self.db.set_setting("expiry_near_days", 200)
        self.assertEqual(self.db.expiry_alert_days(), (200, 200))
        # قيمة غلط ترجع للافتراضي
        self.db.set_setting("expiry_near_days", "abc")
        self.assertEqual(self.db.expiry_alert_days()[0], 90)

    def test_bands_split_expired_near_and_far(self):
        _drug(self.db, 1, -5)    # منتهي
        _drug(self.db, 2, 40)    # قريب (داخل 90)
        _drug(self.db, 3, 150)   # بعيد (بين 90 و180)
        _drug(self.db, 4, 400)   # بعيد خالص — مش داخل التقرير
        r = self.db.expiry_report()
        self.assertEqual(len(r["expired"]), 1)
        self.assertEqual(len(r["near"]), 1)
        self.assertEqual(len(r["far"]), 1)
        self.assertEqual(r["near_days"], 90)
        self.assertEqual(r["far_days"], 180)

    def test_report_is_read_only(self):
        d_id = _drug(self.db, 9, 10, qty=7)
        before = self.db.conn.execute("SELECT qty_units FROM batches WHERE drug_id=?", (d_id,)).fetchall()
        self.db.expiry_report()
        after = self.db.conn.execute("SELECT qty_units FROM batches WHERE drug_id=?", (d_id,)).fetchall()
        self.assertEqual([r["qty_units"] for r in before], [7])
        self.assertEqual([r["qty_units"] for r in after], [7])

    def test_ui_has_the_two_bands_and_the_week_print(self):
        core = open(os.path.join(APP, "ui_tabs_core.py"), encoding="utf-8").read()
        sys_src = open(os.path.join(APP, "ui_tabs_system.py"), encoding="utf-8").read()
        self.assertIn("self.db.expiry_report()", core)
        self.assertIn("طباعة قائمة الأسبوع", core)
        self.assertIn("طباعة كل القائمة", core)
        self.assertIn('self.db.get_setting("expiry_near_days", "90")', sys_src)
        self.assertIn('self.db.get_setting("expiry_far_days", "180")', sys_src)


if __name__ == "__main__":
    unittest.main()

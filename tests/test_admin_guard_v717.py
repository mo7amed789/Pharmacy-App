# -*- coding: utf-8 -*-
"""v7.17 — إغلاق فجوة صلاحيات المدير (Finding 7).

اللي الاختبارات دي بتحرسه:

قبل v6.89 كان الكاشير يقدر من Python console ينادي دوال قاعدة البيانات
مباشرة ويغيّر سعر أو صنف. v6.89 حطت _guard_admin على الأصناف والأسعار
وتعديل المخزون والإعدادات والاستيراد، لكن أربع دوال فضلت مفتوحة:

  update_location، update_dosage، add_supplier، وحد الائتمان في add_customer.

الاختبارات دي بتتأكد إن الأربعة اتقفلوا، وإن اللي كان محمي فضل محمي،
وإن اللي شغل كاشير عادي (زي إنشاء عميل بحد صفر) فضل شغال.

Run: python3 tests/test_admin_guard_v717.py
"""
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
        self.dir = tempfile.mkdtemp(prefix="admin717_")
        self.addCleanup(shutil.rmtree, self.dir, True)
        self.db = DB(path=os.path.join(self.dir, "pharmacy.db"))
        self.addCleanup(self.db.close)
        try:
            self.db.create_user("cash", "CashPass123!", role="cashier")
        except Exception:
            pass
        self.db.set_actor("admin")

    def as_cashier(self):
        self.db.set_actor("cash")

    def as_admin(self):
        self.db.set_actor("admin")


class TestNewlyGuarded(_Base):
    def test_update_location_guarded(self):
        loc = self.db.add_location("رف أ")
        self.as_cashier()
        with self.assertRaises(PermissionError):
            self.db.update_location(loc, name="رف تاني")
        self.as_admin()
        self.db.update_location(loc, name="رف تاني")

    def test_update_dosage_guarded(self):
        did = self.db.add_dosage(code="A1", name_ar="جرعة", name_en="dose")
        self.as_cashier()
        with self.assertRaises(PermissionError):
            self.db.update_dosage(did, name_ar="جرعة تانية")
        self.as_admin()
        self.db.update_dosage(did, name_ar="جرعة تانية")

    def test_add_supplier_guarded(self):
        self.as_cashier()
        with self.assertRaises(PermissionError):
            self.db.add_supplier("مورد")
        self.as_admin()
        self.assertTrue(self.db.add_supplier("مورد"))

    def test_credit_limit_needs_admin(self):
        self.as_cashier()
        with self.assertRaises(PermissionError):
            self.db.add_customer("عميل آجل", credit_limit=500)
        self.as_admin()
        self.assertTrue(self.db.add_customer("عميل آجل", credit_limit=500))

    def test_customer_without_credit_stays_available(self):
        self.as_cashier()
        cid = self.db.add_customer("عميل نقدي ٢")
        self.assertTrue(cid)


class TestAlreadyGuarded(_Base):
    def test_prices_still_guarded(self):
        self.as_admin()
        did = self.db.add_drug({"trade_en": "Panadol", "trade_ar": "بنادول",
                                "form": "tab", "buy_price": 10.0,
                                "sell_price": 20.0, "strips_per_box": 2,
                                "tablets_per_strip": 10})
        self.as_cashier()
        with self.assertRaises(PermissionError):
            self.db.update_drug(did, {"sell_price": 1.0})
        with self.assertRaises(PermissionError):
            self.db.add_drug({"trade_en": "X", "trade_ar": "س", "form": "tab",
                              "buy_price": 1.0, "sell_price": 2.0,
                              "strips_per_box": 1, "tablets_per_strip": 1})
        with self.assertRaises(PermissionError):
            self.db.set_setting("pharmacy_name", "تغيير")
        with self.assertRaises(PermissionError):
            self.db.adjust_stock(did, 5, "سبب", "cash")

    def test_sales_still_work_for_cashier(self):
        self.as_admin()
        did = self.db.add_drug({"trade_en": "Panadol", "trade_ar": "بنادول",
                                "form": "tab", "buy_price": 10.0,
                                "sell_price": 20.0, "strips_per_box": 2,
                                "tablets_per_strip": 10})
        self.db.conn.execute(
            "INSERT INTO batches (drug_id,batch_no,expiry,qty_units,buy_price_unit,"
            "created_at) VALUES (?,?,?,?,?,?)",
            (did, "B", "2027-06-30", 5000, 0.5, "2026-11-01T09:00:00"))
        self.db.conn.commit()
        self.db.open_shift("cash", 100.0)
        self.as_cashier()
        sid, inv, total, change = self.db.create_sale_from_items(
            "cash", [{"drug_id": did, "unit": "box", "qty": 1}],
            payment_method="cash", source="pc")
        self.assertTrue(sid)
        self.assertEqual(round(total, 2), 20.0)

    def test_no_actor_means_no_block(self):
        # سكربت صيانة أو اختبار من غير مستخدم معروف: مفيش حاجة نقارن بيها
        self.db.actor = ""
        self.db.add_supplier("مورد بلا مستخدم")


class TestVersion(unittest.TestCase):
    def test_version_at_least_7_17(self):
        with open(os.path.join(APP, "main.py"), encoding="utf-8") as f:
            m = re.search(r"صيدلية المؤسسة v(\d+)\.(\d+)", f.read())
        self.assertIsNotNone(m)
        self.assertGreaterEqual((int(m.group(1)), int(m.group(2))), (7, 17))


if __name__ == "__main__":
    unittest.main(verbosity=2)

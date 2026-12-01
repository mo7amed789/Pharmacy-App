# -*- coding: utf-8 -*-
"""v6.82 — الدفعة الأمنية (١): الفايروول وكود السواق وصفحة السواق.

أربع حاجات متأكدة هنا:
  1. قواعد الفايروول للشبكة العامة بتتحدد بشبكة الهوت سبوت، مش localsubnet
     (شبكة كافيه أو البيت ما تبقاش مفتوحة على صفحة الدخول).
  2. كود السواق ٦ أرقام من secrets، مخزّن hash، ومبيتكتبش في أي لوج.
  3. المحاولات الغلط محدودة على الطلبية والـIP والكل، والعدّ من الداتابيز.
  4. الاستلام لطلبية «جاهزة» بس.
  5. صفحة السواق بتبني النصوص بـ textContent مش HTML.
"""
import os
import sys
import tempfile
import unittest
from datetime import datetime, timedelta

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import database
import delivery
import firewall


def make_db():
    d = tempfile.mkdtemp(prefix="sec682_")
    return database.DB(path=os.path.join(d, "t.db"))


def add_drug(db):
    db.conn.execute(
        "INSERT INTO drugs (trade_ar, trade_en, sell_price, strips_per_box,"
        " tablets_per_strip, min_stock) VALUES ('بانادول','Panadol',35,2,10,0)")
    db.conn.commit()
    did = db.conn.execute("SELECT id FROM drugs WHERE trade_en='Panadol'").fetchone()["id"]
    db.conn.execute(
        "INSERT INTO batches (drug_id, batch_no, expiry, qty_units, buy_price_unit)"
        " VALUES (?,?,?,?,?)", (did, "B1", "2027-12-31", 400, 20))
    db.conn.commit()
    return did


def add_order(db, drug_id, status="ready"):
    oid = delivery.create_order(
        db, [{"drug_id": drug_id, "qty_units": 20, "qty_display": 1,
              "unit_price": 35, "line_total": 35}],
        customer_name="أم خالد", phone="01098765432", entered_by="هبة",
        delivery_fee=0, payment_mode="cod")
    if status == "ready":
        delivery.mark_prepared(db, oid, "نورهان")
    return oid


class DriverCodeTests(unittest.TestCase):
    def setUp(self):
        self.db = make_db()

    def tearDown(self):
        self.db.close()

    def test_code_is_six_digits_and_never_stored_in_plaintext(self):
        did, code = delivery.add_driver_with_code(self.db, "محمد سيد", user="admin")
        self.assertEqual(len(code), 6)
        self.assertTrue(code.isdigit())
        row = self.db.conn.execute(
            "SELECT * FROM delivery_drivers WHERE id=?", (did,)).fetchone()
        self.assertEqual((row["code"] or ""), "", "الكود لسه متخزن كنص!")
        self.assertTrue(row["code_hash"], "مفيش hash")
        self.assertTrue(row["code_salt"], "مفيش salt")
        self.assertNotIn(code, row["code_hash"])
        self.assertNotIn(code, row["code_salt"])

    def test_the_code_is_not_written_to_audit_log(self):
        did, code = delivery.add_driver_with_code(self.db, "محمد سيد", user="admin")
        new_code = delivery.set_driver_code(self.db, did, user="admin")
        text = "\n".join(
            (r["details"] or "") for r in
            self.db.conn.execute("SELECT details FROM audit_log").fetchall())
        self.assertNotIn(code, text, "الكود القديم اتكتب في اللوج")
        self.assertNotIn(new_code, text, "الكود الجديد اتكتب في اللوج")
        self.assertIn("code", text.lower())   # بس إن كود اتعمل/اتغير

    def test_only_the_right_code_finds_the_driver(self):
        did, code = delivery.add_driver_with_code(self.db, "محمد سيد")
        self.assertIsNotNone(delivery.driver_by_code(self.db, code))
        self.assertIsNone(delivery.driver_by_code(self.db, "000000"
                                                  if code != "000000" else "111111"))
        self.assertIsNone(delivery.driver_by_code(self.db, code[:4]),
                          "كود ٤ أرقام لسه بيشتغل")

    def test_changing_the_code_kills_the_old_one(self):
        did, old = delivery.add_driver_with_code(self.db, "محمد سيد")
        new = delivery.set_driver_code(self.db, did)
        self.assertNotEqual(old, new)
        self.assertIsNone(delivery.driver_by_code(self.db, old))
        self.assertIsNotNone(delivery.driver_by_code(self.db, new))

    def test_duplicate_codes_are_refused(self):
        did, code = delivery.add_driver_with_code(self.db, "أحمد")
        with self.assertRaises(ValueError):
            delivery.add_driver_with_code(self.db, "سيد", code=code)

    def test_old_four_digit_codes_are_hashed_in_place_and_keep_working(self):
        # سواق من النسخة القديمة: كود ٤ أرقام كنص. بعد الترقية النص بيتشال
        # (ده اللي بيسدّ الثغرة) لكن الكود نفسه بيفضل شغّال — عشان كود
        # بيقف في نص شيفت بيضيّع طلبية.
        self.db.conn.execute(
            "INSERT INTO delivery_drivers (full_name, alias, phone, code, cash_float,"
            " active, notes, created_at, code_changed_at)"
            " VALUES ('سواق قديم','','','1234',0,1,'','2026-01-01','2026-01-01')")
        self.db.conn.commit()
        old_id = self.db.conn.execute(
            "SELECT id FROM delivery_drivers WHERE full_name='سواق قديم'").fetchone()["id"]
        self.db._migrate_v6_82()
        row = self.db.conn.execute(
            "SELECT * FROM delivery_drivers WHERE id=?", (old_id,)).fetchone()
        self.assertEqual((row["code"] or ""), "", "الكود القديم لسه متخزن كنص")
        self.assertTrue(row["code_hash"], "مفيش hash")
        self.assertEqual(row["code_legacy"], 1, "السواق مش معلّم إن كوده قديم")
        found = delivery.driver_by_code(self.db, "1234")
        self.assertIsNotNone(found, "الكود القديم وقف — المفروض يفضل شغّال")
        self.assertEqual(found["id"], old_id)
        self.assertIsNone(delivery.driver_by_code(self.db, "4321"))
        self.assertIn("سواق قديم", self.db.get_setting("delivery_codes_legacy", ""))
        text = "\n".join((r["details"] or "") for r in
                         self.db.conn.execute("SELECT details FROM audit_log").fetchall())
        self.assertNotIn("1234", text)
        # ولما يتعمله كود جديد ٦ أرقام، علامة «قديم» بتتشال والقديم بيقف
        new_code = delivery.set_driver_code(self.db, old_id, user="admin")
        self.assertEqual(len(new_code), 6)
        row = self.db.conn.execute(
            "SELECT * FROM delivery_drivers WHERE id=?", (old_id,)).fetchone()
        self.assertEqual(row["code_legacy"], 0)
        self.assertIsNone(delivery.driver_by_code(self.db, "1234"))


class PickupLimitTests(unittest.TestCase):
    def setUp(self):
        self.db = make_db()
        self.drug_id = add_drug(self.db)
        self.order_id = add_order(self.db, self.drug_id)
        self.order = delivery.get_order(self.db, self.order_id)

    def tearDown(self):
        self.db.close()

    def _fail(self, n, order_no=None, ip="10.0.0.5"):
        for _ in range(n):
            delivery.log_pickup_fail(self.db, order_no or self.order["order_no"],
                                     "", "bad code", ip)

    def test_five_failures_on_one_order_block_it(self):
        self.assertEqual(delivery.pickup_blocked(self.db, self.order["order_no"], "10.0.0.5"), "")
        self._fail(5)
        self.assertNotEqual(
            delivery.pickup_blocked(self.db, self.order["order_no"], "10.0.0.5"), "")

    def test_ten_failures_from_one_ip_block_that_ip(self):
        # ١٠ محاولات على ١٠ طلبيات مختلفة: حد الطلبية مش بيتعدّى، حد الـIP بيتعدّى
        for i in range(10):
            delivery.log_pickup_fail(self.db, "DLV-00000000-%04d" % i, "", "bad code",
                                     "10.0.0.9")
        self.assertNotEqual(delivery.pickup_blocked(self.db, "DLV-00000000-9999", "10.0.0.9"), "")
        self.assertEqual(delivery.pickup_blocked(self.db, "DLV-00000000-9999", "10.0.0.77"), "",
                         "IP تاني ماكانش محاولاته")

    def test_global_limit(self):
        for i in range(delivery.PICKUP_MAX_GLOBAL):
            delivery.log_pickup_fail(self.db, "DLV-00000000-%04d" % i, "", "bad code",
                                     "10.1.%d.%d" % (i // 250, i % 250))
        self.assertNotEqual(delivery.pickup_blocked(self.db, "DLV-00000000-0001", "10.9.9.9"), "")

    def test_pickup_only_for_a_prepared_order(self):
        fresh = add_order(self.db, self.drug_id, status="new")
        did, _code = delivery.add_driver_with_code(self.db, "محمد سيد")
        with self.assertRaises(ValueError):
            delivery.mark_picked(self.db, fresh, did)
        delivery.mark_prepared(self.db, fresh, "نورهان")
        delivery.mark_picked(self.db, fresh, did)     # جاهزة = مسموح
        o = delivery.get_order(self.db, fresh)
        self.assertEqual(o["status"], "out")


class FirewallScopeTests(unittest.TestCase):
    def test_public_rules_are_scoped_to_the_hotspot_not_localsubnet(self):
        public = firewall.remote_ip_for_profile("public")
        private = firewall.remote_ip_for_profile("private")
        self.assertEqual(private, "localsubnet")
        self.assertNotEqual(public, "localsubnet",
                            "القاعدة العامة لسه مفتوحة على الشبكة كلها")
        self.assertIn("/", public, "مش CIDR")

    def test_the_added_rule_uses_the_hotspot_subnet_on_public(self):
        seen = []
        orig_win, orig_run = firewall.is_windows, firewall._run_netsh
        firewall.is_windows = lambda: True
        firewall._run_netsh = lambda args, timeout=20: (seen.append(list(args)) or (True, "Ok.", ""))
        try:
            ok, _txt = firewall._add_single_rule("Pharmacy Mobile 8080 Public", 8080, "public")
            ok2, _txt2 = firewall._add_single_rule("Pharmacy Enterprise Mobile 8080", 8080, "private")
        finally:
            firewall.is_windows, firewall._run_netsh = orig_win, orig_run
        self.assertTrue(ok and ok2)
        pub = [a for a in seen[0] if a.startswith("remoteip=")][0]
        pri = [a for a in seen[1] if a.startswith("remoteip=")][0]
        self.assertEqual(pri, "remoteip=localsubnet")
        self.assertNotEqual(pub, "remoteip=localsubnet")
        self.assertIn("192.168.", pub)

    def test_every_known_rule_gets_the_right_scope(self):
        plan = firewall._rule_plan()
        canonical = [(pr, n, p) for pr, n, p in plan
                     if n == firewall.PORT_RULES[p][pr]]
        self.assertEqual(len(canonical), 4)
        for profile, name, port in plan:
            self.assertIn(profile, ("private", "public"))
            self.assertIn(port, (8080, 8443))

    def test_hotspot_subnet_is_discovered_not_hardcoded(self):
        import subprocess as sp

        class R:
            stdout = "192.168.137.1/24\n"
            returncode = 0

        orig_win, orig_run = firewall.is_windows, sp.run
        firewall.is_windows = lambda: True
        sp.run = lambda *a, **k: R()
        try:
            subs = firewall.hotspot_subnets()
        finally:
            firewall.is_windows, sp.run = orig_win, orig_run
        self.assertEqual(subs, ["192.168.137.0/24"])

    def test_falls_back_to_the_ics_subnet_when_nothing_is_found(self):
        import subprocess as sp

        class R:
            stdout = ""
            returncode = 1

        orig_win, orig_run = firewall.is_windows, sp.run
        firewall.is_windows = lambda: True
        sp.run = lambda *a, **k: R()
        try:
            subs = firewall.hotspot_subnets()
        finally:
            firewall.is_windows, sp.run = orig_win, orig_run
        self.assertEqual(subs, [firewall.HOTSPOT_FALLBACK])

    def test_a_refused_source_shows_up_on_the_drivers_screen(self):
        db = make_db()
        try:
            self.assertEqual(firewall.refusal_summary(db), "")
            firewall.record_refusal(db, "192.168.50.23", "/api/delivery/pickup")
            rows = firewall.recent_refusals(db)
            self.assertEqual(rows[0]["ip"], "192.168.50.23")
            summary = firewall.refusal_summary(db)
            self.assertIn("192.168.50.23", summary)
            self.assertIn("مرفوضة", summary)
            self.assertIn("192.168.137.0/24", summary)   # الشبكة المسموحة
        finally:
            db.close()

    def test_settings_diagnostics_show_the_allowed_subnet_and_the_refusal(self):
        """الإعدادات: الشبكة المسموحة بتبان، والرفض بيظهر مع IP المصدر."""
        db = make_db()
        try:
            lines = firewall.status_lines(db)
            self.assertTrue(any("192.168.137.0/24" in ln for ln in lines),
                            "الشبكة المسموحة مش ظاهرة في التشخيص")
            self.assertFalse(any("مرفوضة" in ln for ln in lines))
            firewall.record_refusal(db, "192.168.1.77", "/api/delivery/pickup")
            lines = firewall.status_lines(db)
            self.assertTrue(any("192.168.1.77" in ln and "مرفوضة" in ln
                                for ln in lines),
                            "الرفض مش ظاهر في التشخيص")
        finally:
            db.close()

    def test_both_screens_are_wired_to_the_refusal_display(self):
        """شاشة السواقين وشاشة الإعدادات بيتندّهوا على نفس المصدر."""
        here = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        drv = open(os.path.join(here, "ui_delivery.py"), encoding="utf-8").read()
        sys_src = open(os.path.join(here, "ui_tabs_system.py"), encoding="utf-8").read()
        self.assertIn("refusal_summary", drv)
        self.assertIn("status_lines", sys_src)

    def test_allowed_ips_are_only_the_hotspot_and_local_networks(self):
        self.assertTrue(firewall.is_allowed_ip("192.168.137.55"))
        self.assertTrue(firewall.is_allowed_ip("127.0.0.1"))
        self.assertFalse(firewall.is_allowed_ip("10.9.9.9"))
        self.assertFalse(firewall.is_allowed_ip(""))
        self.assertIn("192.168.137.0/24", firewall.allowed_subnets())

    def test_self_repair_never_raises_off_windows(self):
        ok, _msg = firewall.self_repair_on_startup()
        self.assertFalse(ok)


class DriverPageTests(unittest.TestCase):
    def test_driver_page_builds_text_with_textcontent(self):
        path = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                            "driver.html")
        with open(path, encoding="utf-8") as fh:
            html = fh.read()
        self.assertNotIn("innerHTML", html, "لسه فيه innerHTML في صفحة السواق")
        self.assertIn("textContent", html)


if __name__ == "__main__":
    unittest.main(verbosity=2)

# -*- coding: utf-8 -*-
"""v7.44 — استعادة كلمة سر المدير من غير ما حسابات الموظفين تتغير.

اللي بيتأكد هنا:
  * reset_admin_password.py بيدي المدير كلمة سر جديدة، وكل حساب تاني
    (رقمه ودوره) والورديات والفواتير زي ما هي بالظبط؛
  * كلمة السر الجديدة بتشتغل، وأول دخول بيطلب تغييرها (needs_password_change)؛
    وبعد ما تتغير العلامة بتتشال؛
  * لو فيه أكتر من حساب مدير، --user بيحدد واحد منهم بس؛
  * لو مفيش حساب مدير السكربت بيقول كده وبيخرج بكود 2؛
  * reset_admin.py بقى معاملة واحدة: لو حصل فشل في النص مفيش حساب بيتمسح.

Run: python3 tests/test_admin_reset_v744.py
Exit 0 only if ALL tests pass.
"""
import io
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest

APP = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, APP)

from database import DB, _verify_password  # noqa: E402

ADMIN_ONLY = os.path.join(APP, "reset_admin_password.py")
FULL_RESET = os.path.join(APP, "reset_admin.py")


def make_db(path, admins=("admin",), staff=("منى",)):
    """قاعدة فيها مدير/مديرين + موظفين + فاتورة ووردية للموظفة."""
    db = DB(path=path)
    db.set_actor("admin")
    for a in admins:
        if a != "admin":
            db.create_user(a, "AdminPass123", "admin", "مدير تاني")
    for s in staff:
        db.create_user(s, "StaffPass123", "cashier", s)
    # فاتورة ووردية باسم الموظفة — عشان نتأكد إنهم بيفضلوا زي ما هم
    db.conn.execute(
        "INSERT INTO sales (invoice_no, date, cashier, subtotal, discount, total, paid, "
        "payment_method, status, created_at) VALUES (?,?,?,?,?,?,?,?,?,?)",
        ("INV-TEST-1", "2026-12-04", staff[0], 100, 0, 100, 100, "cash", "completed",
         "2026-12-04T10:00:00"))
    db.conn.execute(
        "INSERT INTO shifts (cashier, opened_at, status, opening_float) VALUES (?,?,?,?)",
        (staff[0], "2026-12-04T09:00:00", "open", 100.0))
    # صيدلية مستعملة: علامة أول تشغيل اتشالت بعد أول دخول
    db.set_setting("first_run_password_pending", "0")
    db.conn.commit()
    db.close()


def snapshot(path):
    db = DB(path=path, init=False)
    try:
        users = [dict(r) for r in db.conn.execute(
            "SELECT id, username, role, full_name, password_hash FROM users ORDER BY id")]
        sales = [dict(r) for r in db.conn.execute(
            "SELECT id, invoice_no, cashier, total FROM sales ORDER BY id")]
        shifts = [dict(r) for r in db.conn.execute(
            "SELECT id, cashier, status FROM shifts ORDER BY id")]
        return users, sales, shifts
    finally:
        db.close()


def run(script, *args):
    return subprocess.run([sys.executable, script] + list(args),
                          capture_output=True, text=True, timeout=120)


class TestAdminOnlyReset(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="adminreset744_")
        self.db = os.path.join(self.dir, "pharmacy.db")
        make_db(self.db)

    def tearDown(self):
        shutil.rmtree(self.dir, ignore_errors=True)

    def _printed_password(self, out, user="admin"):
        m = re.search(r"^\s*%s:\s*(\S+)\s*$" % re.escape(user), out, re.M)
        return m.group(1) if m else ""

    def test_staff_and_invoices_survive(self):
        before = snapshot(self.db)
        res = run(ADMIN_ONLY, "--db", self.db, "--yes")
        self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
        after = snapshot(self.db)
        self.assertEqual([u["id"] for u in before[0]], [u["id"] for u in after[0]])
        self.assertEqual([u["username"] for u in before[0]], [u["username"] for u in after[0]])
        self.assertEqual([u["role"] for u in before[0]], [u["role"] for u in after[0]])
        self.assertEqual(before[1], after[1], "الفواتير اتغيرت")
        self.assertEqual(before[2], after[2], "الورديات اتغيرت")
        # كلمة سر الموظفين زي ما هي، وكلمة سر المدير اتغيرت
        old = {u["username"]: u["password_hash"] for u in before[0]}
        new = {u["username"]: u["password_hash"] for u in after[0]}
        self.assertNotEqual(old["admin"], new["admin"])
        for name in ("منى",):
            self.assertEqual(old[name], new[name])

    def test_new_password_works_and_forces_change(self):
        res = run(ADMIN_ONLY, "--db", self.db, "--yes")
        self.assertEqual(res.returncode, 0)
        pw = self._printed_password(res.stdout)
        self.assertTrue(pw, res.stdout)
        db = DB(path=self.db, init=False)
        try:
            row = db.conn.execute(
                "SELECT password_hash FROM users WHERE username='admin'").fetchone()
            self.assertTrue(_verify_password(pw, row["password_hash"]))
            self.assertTrue(db.needs_password_change("admin"))
            self.assertFalse(db.needs_password_change("منى"))
            db.set_actor("admin")
            db.change_password("admin", "MyOwnPass123")
            self.assertFalse(db.needs_password_change("admin"))
        finally:
            db.close()

    def test_backup_created(self):
        res = run(ADMIN_ONLY, "--db", self.db, "--yes")
        self.assertEqual(res.returncode, 0)
        backups = [f for f in os.listdir(self.dir) if ".before-admin-reset-" in f]
        self.assertEqual(len(backups), 1, os.listdir(self.dir))

    def test_output_says_what_stays(self):
        res = run(ADMIN_ONLY, "--db", self.db, "--yes")
        self.assertIn("زي ما هي", res.stdout)
        self.assertIn("الفواتير", res.stdout)

    def test_cancel_changes_nothing(self):
        before = snapshot(self.db)
        res = subprocess.run([sys.executable, ADMIN_ONLY, "--db", self.db],
                             input="لأ\n", capture_output=True, text=True, timeout=60)
        self.assertEqual(res.returncode, 1)
        self.assertEqual(before, snapshot(self.db))


class TestSeveralAdmins(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="adminreset744b_")
        self.db = os.path.join(self.dir, "pharmacy.db")
        make_db(self.db, admins=("admin", "admin2"))

    def tearDown(self):
        shutil.rmtree(self.dir, ignore_errors=True)

    def test_user_option_targets_one_admin(self):
        before = snapshot(self.db)
        res = run(ADMIN_ONLY, "--db", self.db, "--user", "admin2", "--yes")
        self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
        after = snapshot(self.db)
        old = {u["username"]: u["password_hash"] for u in before[0]}
        new = {u["username"]: u["password_hash"] for u in after[0]}
        self.assertNotEqual(old["admin2"], new["admin2"])
        self.assertEqual(old["admin"], new["admin"], "المدير التاني ما كانش المفروض يتغير")

    def test_lists_admins_when_ambiguous(self):
        res = subprocess.run([sys.executable, ADMIN_ONLY, "--db", self.db],
                             input="1\nنعم\n", capture_output=True, text=True, timeout=60)
        self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
        self.assertIn("admin2", res.stdout)


class TestNoAdmin(unittest.TestCase):
    def test_exit_code_2(self):
        d = tempfile.mkdtemp(prefix="adminreset744c_")
        try:
            path = os.path.join(d, "pharmacy.db")
            db = DB(path=path)
            db.set_actor("admin")
            db.create_user("منى", "StaffPass123", "cashier", "منى")
            db.conn.execute("DELETE FROM users WHERE role='admin'")
            db.conn.commit()
            db.close()
            res = run(ADMIN_ONLY, "--db", path, "--yes")
            self.assertEqual(res.returncode, 2, res.stdout)
            self.assertIn("reset_admin.py", res.stdout)
        finally:
            shutil.rmtree(d, ignore_errors=True)


class TestFullResetIsAtomic(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="adminreset744d_")
        self.db = os.path.join(self.dir, "pharmacy.db")
        make_db(self.db, staff=("منى", "أحمد"))

    def tearDown(self):
        shutil.rmtree(self.dir, ignore_errors=True)

    def test_failure_in_the_middle_rolls_back(self):
        import reset_admin
        import database
        before = snapshot(self.db)
        calls = {"n": 0}
        real = database._hash

        def boom(password):
            calls["n"] += 1
            if calls["n"] == 2:          # أول حساب اتعمل، والتاني بيفشل
                raise RuntimeError("فشل متعمد في النص")
            return real(password)

        database._hash = boom
        try:
            with self.assertRaises(RuntimeError):
                reset_admin.full_reset(self.db)
        finally:
            database._hash = real
        after = snapshot(self.db)
        self.assertEqual([u["username"] for u in before[0]],
                         [u["username"] for u in after[0]],
                         "الحسابات اتمسحت والفشل حصل — مش معاملة واحدة")
        self.assertEqual(before[0], after[0])

    def test_full_reset_end_to_end(self):
        before = snapshot(self.db)
        res = run(FULL_RESET, "--db", self.db, "--yes")
        self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
        after = snapshot(self.db)
        self.assertEqual(sorted(u["username"] for u in after[0]), ["admin", "cashier"])
        self.assertEqual(before[1], after[1], "الفواتير اتغيرت")
        self.assertIn("إعادة ضبط كاملة", res.stdout)
        self.assertIn("reset_admin_password.py", res.stdout)


class TestDocsAndWiring(unittest.TestCase):
    def test_docs_point_to_admin_only_first(self):
        for name in ("README.md", "docs/BUILD.md"):
            with io.open(os.path.join(APP, name), encoding="utf-8") as f:
                text = f.read()
            self.assertIn("reset_admin_password.py", text, name)
            self.assertLess(text.index("reset_admin_password.py"),
                            text.index("reset_admin.py"), name)

    def test_first_run_dialog_mentions_admin_only_script(self):
        import first_run
        self.assertIn("reset_admin_password.py", first_run.WARNING)

    def test_login_uses_needs_password_change(self):
        with io.open(os.path.join(APP, "ui_login.py"), encoding="utf-8") as f:
            self.assertIn("needs_password_change", f.read())


if __name__ == "__main__":
    unittest.main(verbosity=2)

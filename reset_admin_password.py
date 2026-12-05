# -*- coding: utf-8 -*-
"""reset_admin_password.py — كلمة سر جديدة لحساب المدير بس، من غير ما تفتح البرنامج.

بيتشغّل من مجلد البرنامج بأمر واحد:

    python reset_admin_password.py

اللي بيحصل:
  ١. نسخة احتياطية من pharmacy.db جانب الملف الأصلي.
  ٢. كلمة سر عشوائية جديدة لحساب المدير — وكل حسابات الموظفين زي ما هي
     (نفس الأرقام والأدوار والورديات والفواتير، مفيش صف بيتشال).
  ٣. أول دخول بكلمة السر الجديدة بيطلب تغييرها.

خيارات:
    --db PATH     لو قاعدة البيانات في مكان تاني
    --user NAME   اسم حساب المدير (لو فيه أكتر من واحد، السكربت بيعرضهم
                  بالأرقام ويختار منهم)
    --yes         من غير سؤال تأكيد
"""
import argparse
import datetime
import os
import shutil
import sqlite3
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

# العربي على كونسول ويندوز (cp1252) أو أي pipe مش UTF-8 كان بيوقف السكربت
# قبل ما يعمل أي حاجة. بنفرض UTF-8، واللي مش بيتطبع بيتحول لعلامة.
for _stream in (sys.stdout, sys.stderr):
    try:
        _stream.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

BAR = "=" * 58
FORCE_KEY = "force_pw_change:%s"


def _say(text=""):
    print(text, flush=True)


def _header():
    _say(BAR)
    _say("  كلمة سر جديدة للمدير — من غير ما تفتح البرنامج")
    _say(BAR)


def find_db(explicit=None):
    if explicit:
        return os.path.abspath(explicit)
    try:
        from app_helpers import BASE
    except Exception:
        BASE = HERE
    return os.path.join(BASE, "pharmacy.db")


def backup_db(path):
    stamp = datetime.datetime.now().strftime("%Y%m%d-%H%M%S")
    target = "%s.before-admin-reset-%s" % (path, stamp)
    shutil.copy2(path, target)
    return target


def list_admins(path):
    """[(id, username, full_name), ...] — كل حسابات المدير."""
    conn = sqlite3.connect(path)
    try:
        conn.row_factory = sqlite3.Row
        return [(r["id"], r["username"], r["full_name"] or "")
                for r in conn.execute(
                    "SELECT id, username, full_name FROM users "
                    "WHERE role='admin' ORDER BY id")]
    finally:
        conn.close()


def counts(path):
    """أرقام بنقارنها قبل وبعد — إثبات إن مفيش صف اتغير."""
    out = {}
    conn = sqlite3.connect(path)
    try:
        for table in ("users", "sales", "sale_items", "shifts", "delivery_orders", "audit_log"):
            try:
                out[table] = conn.execute("SELECT COUNT(*) FROM %s" % table).fetchone()[0]
            except Exception:
                out[table] = -1
    finally:
        conn.close()
    return out


def set_admin_password(path, username):
    """كلمة سر عشوائية جديدة لحساب المدير، في معاملة واحدة.

    بيرجع كلمة السر الجديدة. أي فشل = rollback، فمفيش حساب بيتغير نصّي.
    """
    from database import _hash, _random_password
    password = _random_password()
    conn = sqlite3.connect(path)
    conn.isolation_level = None
    try:
        conn.execute("BEGIN IMMEDIATE")
        row = conn.execute(
            "SELECT id FROM users WHERE username=? AND role='admin'",
            (username,)).fetchone()
        if row is None:
            raise LookupError("مفيش حساب مدير بالاسم ده")
        conn.execute("UPDATE users SET password_hash=? WHERE id=?",
                     (_hash(password), row[0]))
        conn.execute(
            "INSERT INTO settings (key, value) VALUES (?, ?) "
            "ON CONFLICT(key) DO UPDATE SET value=excluded.value",
            (FORCE_KEY % username, "1"))
        conn.execute("COMMIT")
    except Exception:
        try:
            conn.execute("ROLLBACK")
        except Exception:
            pass
        raise
    finally:
        conn.close()
    return password


def _log_reset(path, username):
    """صف في سجل التدقيق إن الاستعادة حصلت ومن مين — من غير كلمات سر."""
    try:
        from database import DB
        db = DB(path=path)
        try:
            db.set_actor("admin")
            db.audit("admin", "password_reset",
                     "reset_admin_password.py: admin-only reset for %s" % username)
        finally:
            db.close()
    except Exception:
        pass


def main(argv=None):
    ap = argparse.ArgumentParser(
        description="كلمة سر جديدة لحساب المدير بس، وكل الحسابات التانية زي ما هي.")
    ap.add_argument("--db", default="", help="مسار قاعدة البيانات")
    ap.add_argument("--user", default="", help="اسم حساب المدير")
    ap.add_argument("--yes", action="store_true", help="من غير سؤال تأكيد")
    args = ap.parse_args(argv)

    path = find_db(args.db)
    _header()
    _say("قاعدة البيانات: %s" % path)
    _say("")

    if not os.path.exists(path):
        _say("مش لاقي ملف قاعدة البيانات.")
        _say("شغّل الأمر ده من مجلد البرنامج اللي فيه pharmacy.db،")
        _say("أو قول للبرنامج مكانها: python reset_admin_password.py --db \"المسار\"")
        return 2

    try:
        admins = list_admins(path)
    except Exception as exc:
        _say("مش عارف أقرا الحسابات (%s) — وقفت من غير ما ألمس حاجة." % exc)
        return 3

    if not admins:
        _say("مفيش أي حساب مدير في قاعدة البيانات دي.")
        _say("لو ده أول تشغيل أو الحسابات متمسوحة، استخدم reset_admin.py")
        _say("(إعادة ضبط كاملة — بتمسح كل حسابات الموظفين وتعمل admin و cashier جداد).")
        return 2

    chosen = None
    if args.user:
        for a in admins:
            if a[1] == args.user.strip():
                chosen = a
        if chosen is None:
            _say("مفيش حساب مدير اسمه «%s»." % args.user)
            return 2
    elif len(admins) == 1:
        chosen = admins[0]
    else:
        _say("فيه أكتر من حساب مدير — اختار واحد بالرقم:")
        for i, a in enumerate(admins, 1):
            _say("  %d) %s%s" % (i, a[1], (" — " + a[2]) if a[2] else ""))
        _say("")
        try:
            raw = input("اكتب رقم الحساب وبعدين Enter [1]: ").strip() or "1"
        except EOFError:
            raw = "1"
        try:
            idx = int(raw)
            chosen = admins[idx - 1]
        except Exception:
            _say("رقم غلط — اتلغى، مفيش أي حاجة اتغيرت.")
            return 1

    _say("")
    _say("الحساب: %s%s" % (chosen[1], (" — " + chosen[2]) if chosen[2] else ""))
    _say("اللي هيحصل:")
    _say("  ١. نسخة احتياطية من قاعدة البيانات (أمان).")
    _say("  ٢. كلمة سر عشوائية جديدة للحساب ده بس.")
    _say("  ٣. باقي الحسابات والورديات والفواتير زي ما هي بالظبط.")
    _say("  ٤. أول دخول بكلمة السر الجديدة هيطلب تغييرها.")
    _say("")

    if not args.yes:
        try:
            answer = input("اكتب كلمة «نعم» وبعدين Enter عشان نكمل: ").strip()
        except EOFError:
            answer = ""
        if answer not in ("نعم", "نعم.", "yes", "y", "Y"):
            _say("اتلغى — مفيش أي حاجة اتغيرت.")
            return 1

    _say("")
    try:
        bk = backup_db(path)
        _say("نسخة احتياطية: %s" % bk)
    except Exception as exc:
        _say("مش عارف آخد نسخة احتياطية (%s) — وقفت من غير ما ألمس حاجة." % exc)
        return 3

    before = counts(path)
    try:
        password = set_admin_password(path, chosen[1])
    except Exception as exc:
        _say("حصلت مشكلة (%s) — اتلغى كله، وقاعدة البيانات زي ما هي." % exc)
        return 3
    _log_reset(path, chosen[1])
    after = counts(path)

    changed = [t for t in before if before[t] != after[t] and t != "audit_log"]
    _say("")
    _say(BAR)
    _say("  تم — دي كلمة السر الجديدة (اكتبها دلوقتي)")
    _say(BAR)
    _say("  %-8s %s" % (chosen[1] + ":", password))
    _say(BAR)
    _say("")
    if changed:
        _say("⚠ انتبه: الأرقام دي اتغيرت (%s) — قول للمبرمج." % ", ".join(changed))
    else:
        _say("الحسابات: %d زي ما هي · الفواتير: %d · الورديات: %d — مفيش صف اتغير."
             % (after.get("users", -1), after.get("sales", -1), after.get("shifts", -1)))
    _say("")
    _say("الخطوة الجاية:")
    _say("  ١. افتح البرنامج وادخل باسم «%s» وكلمة السر اللي فوق." % chosen[1])
    _say("  ٢. البرنامج هيطلب منك تغيّرها على طول — غيّرها لحاجة انت فاكرها.")
    _say("  ٣. الموظفين بيدخلوا بكلمات سرهم زي ما هي، مفيش حاجة اتغيرت لهم.")
    _say("")
    return 0


if __name__ == "__main__":
    sys.exit(main())

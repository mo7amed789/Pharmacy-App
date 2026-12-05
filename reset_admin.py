# -*- coding: utf-8 -*-
"""reset_admin.py — إعادة ضبط كاملة (زي أول تشغيل) من غير ما تفتح البرنامج.

بيتشغّل من مجلد البرنامج بأمر واحد:

    python reset_admin.py

بيراجع أول حاجة: بياخد نسخة احتياطية من قاعدة البيانات جانبها، بعدين
بيمسح حسابات الموظفين كلها، ويعمل من جديد حسابين admin و cashier بكلمات
سر عشوائية، ويطبعهم على الشاشة — كله في معاملة واحدة، فمستحيل يخلي
الصيدلية من غير حسابات.

ده آخر حل. لو انت عايز كلمة سر جديدة للمدير بس وكل الحسابات التانية
تفضل زي ما هي، استخدم reset_admin_password.py.

خيارات:
    --yes        من غير سؤال تأكيد
    --db PATH    لو قاعدة البيانات في مكان تاني

ملحوظة: الحسابات اللي كان معمولة للموظفين بتتمسح — لازم تعملها تاني من
البرنامج: الإعدادات ← «➕ مستخدم جديد». الفواتير والتقارير مش بتتأثر،
لأن اسم الموظف متسجل على الفاتورة نفسها كنص.
"""
import argparse
import datetime
import json
import os
import shutil
import sqlite3
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

# v7.43: طبع العربي على ويندوز كان بيوقع السكربت بـ UnicodeEncodeError على
# كونسول cp1252 (أو أي pipe مش UTF-8) قبل ما يعمل أي حاجة — يعني أداة
# الاستعادة نفسها كانت بتفشل. بنفرض UTF-8 على المخرجات، واللي مش بيتطبع
# بيتحول لعلامة بدل ما يوقف السكربت.
for _stream in (sys.stdout, sys.stderr):
    try:
        _stream.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

BAR = "=" * 58


def _say(text=""):
    print(text, flush=True)


def _header():
    _say(BAR)
    _say("  إعادة ضبط كاملة (زي أول تشغيل) — Pharmacy-App")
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
    target = "%s.before-reset-%s" % (path, stamp)
    shutil.copy2(path, target)
    return target


def full_reset(path):
    """إعادة ضبط كاملة في معاملة واحدة: مسح كل الحسابات وعمل admin و cashier.

    v7.44: قبل كده كان المسح بيتعمل ويتعمله commit لوحده، وبعدين القاعدة
    بتتفتح تاني عشان تعمل الحسابات. لو حصل أي فشل في النص، الصيدلية كانت
    تفضل من غير أي حساب. دلوقتي المسح والإنشاء في معاملة واحدة: يا الاتنين
    بيحصلوا، يا مفيش حاجة اتغيرت خالص.

    بيرجع {"admin": pw, "cashier": pw}.
    """
    from database import _hash, _random_password
    admin_pw = _random_password()
    cashier_pw = _random_password()
    conn = sqlite3.connect(path)
    conn.isolation_level = None
    try:
        conn.execute("BEGIN IMMEDIATE")
        conn.execute("DELETE FROM users")
        conn.execute(
            "INSERT INTO users (username, password_hash, role, full_name) VALUES (?,?,?,?)",
            ("admin", _hash(admin_pw), "admin", "المدير"))
        conn.execute(
            "INSERT INTO users (username, password_hash, role, full_name) VALUES (?,?,?,?)",
            ("cashier", _hash(cashier_pw), "cashier", "الكاشير"))
        for key, value in (("first_run_credentials",
                            json.dumps({"admin": admin_pw, "cashier": cashier_pw})),
                           ("first_run_password_pending", "1")):
            conn.execute(
                "INSERT INTO settings (key, value) VALUES (?, ?) "
                "ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                (key, value))
        conn.execute("COMMIT")
    except Exception:
        try:
            conn.execute("ROLLBACK")
        except Exception:
            pass
        raise
    finally:
        conn.close()
    return {"admin": admin_pw, "cashier": cashier_pw}


def main(argv=None):
    ap = argparse.ArgumentParser(
        description="يعمل كلمة سر جديدة للمدير من غير ما تفتح البرنامج.")
    ap.add_argument("--yes", action="store_true",
                    help="من غير سؤال تأكيد")
    ap.add_argument("--db", default="", help="مسار قاعدة البيانات")
    args = ap.parse_args(argv)

    path = find_db(args.db)
    _header()
    _say("قاعدة البيانات: %s" % path)
    _say("")

    if not os.path.exists(path):
        _say("مش لاقي ملف قاعدة البيانات.")
        _say("شغّل الأمر ده من مجلد البرنامج اللي فيه pharmacy.db،")
        _say("أو قول للبرنامج مكانها: python reset_admin.py --db \"المسار\"")
        return 2

    _say("ده مش استرجاع كلمة سر — ده إعادة ضبط كاملة زي أول تشغيل:")
    _say("اللي هيحصل:")
    _say("  ١. نسخة احتياطية من قاعدة البيانات جانب الملف الأصلي (أمان).")
    _say("  ٢. كل حسابات الموظفين بتتمسح (مش المدير بس) — admin و cashier")
    _say("     بيتعملوا من جديد في نفس اللحظة، في معاملة واحدة.")
    _say("  ٣. كلمتين سر عشوائية جداد بيتطبعوا هنا على الشاشة.")
    _say("")
    _say("مهم: أي حساب موظف انت عامله هيتشال، ولازم تعمله تاني من البرنامج.")
    _say("الفواتير والتقارير مش بتتأثر.")
    _say("")
    _say("لو انت عايز كلمة سر جديدة للمدير بس، والحسابات التانية تفضل زي ما هي:")
    _say("  python reset_admin_password.py")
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

    try:
        creds = full_reset(path)
    except Exception as exc:
        _say("حصلت مشكلة (%s) — اترجع كل حاجة، والحسابات القديمة زي ما هي." % exc)
        _say("النسخة الاحتياطية موجودة برضه لو احتجتها.")
        return 3

    if not creds:
        _say("اتمسحت الحسابات بس مفيش كلمة سر جديدة اتولدت.")
        _say("افتح البرنامج وهيعملها ويوريهالك في رسالة كبيرة.")
        return 3

    _say("")
    _say(BAR)
    _say("  تم — دي كلمات السر الجديدة (اكتبها دلوقتي)")
    _say(BAR)
    for user in ("admin", "cashier"):
        if user in creds:
            _say("  %-8s %s" % (user + ":", creds[user]))
    _say(BAR)
    _say("")
    _say("الخطوة الجاية:")
    _say("  ١. افتح البرنامج. هتلاقي نفس الكلمتين في رسالة كبيرة — اقفلها بعد")
    _say("     ما تتأكد إنك كتبتهم.")
    _say("  ٢. أول دخول هيطلب منك تغيّر كلمة السر — غيّرها لحاجة انت فاكرها.")
    _say("  ٣. أي موظف كان ليه حساب: الإعدادات ← «➕ مستخدم جديد».")
    _say("")
    return 0


if __name__ == "__main__":
    sys.exit(main())

# -*- coding: utf-8 -*-
"""reset_admin.py — كلمة سر جديدة للمدير من غير ما تفتح البرنامج.

بيتشغّل من مجلد البرنامج بأمر واحد:

    python reset_admin.py

بيراجع أول حاجة: بياخد نسخة احتياطية من قاعدة البيانات جانبها، بعدين
بيمسح حسابات الموظفين كلها، ويعمل من جديد حسابين admin و cashier بكلمات
سر عشوائية، ويطبعهم على الشاشة.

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
    _say("  كلمة سر جديدة للمدير — Pharmacy-App")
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


def wipe_users(path):
    conn = sqlite3.connect(path)
    try:
        conn.execute("DELETE FROM users")
        conn.commit()
    finally:
        conn.close()


def reseed_and_read(path):
    """بتفتح القاعدة بالبرنامج نفسه عشان يعمل الحسابات من جديد."""
    from database import DB
    db = DB(path=path)
    try:
        creds = {}
        try:
            raw = db.get_setting("first_run_credentials", "")
            if raw:
                creds = json.loads(raw) or {}
        except Exception:
            creds = {}
        if not creds:
            try:
                creds = db.rotate_first_run_passwords() or {}
            except Exception:
                creds = {}
        try:
            db.set_setting("first_run_password_pending", "1")
        except Exception:
            pass
        return {u: str(creds[u]) for u in ("admin", "cashier") if creds.get(u)}
    finally:
        db.close()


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

    _say("اللي هيحصل:")
    _say("  ١. نسخة احتياطية من قاعدة البيانات جانب الملف الأصلي (أمان).")
    _say("  ٢. حسابات الموظفين كلها بتتمسح — admin و cashier بيتعملوا من جديد.")
    _say("  ٣. كلمتين سر عشوائية جداد بيتطبعوا هنا على الشاشة.")
    _say("")
    _say("مهم: أي حساب موظف انت عامله هيتشال. الفواتير والتقارير مش بتتأثر.")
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
        wipe_users(path)
    except Exception as exc:
        _say("مش عارف أمسح الحسابات (%s) — قاعدة البيانات زي ما هي." % exc)
        return 3

    try:
        creds = reseed_and_read(path)
    except Exception as exc:
        _say("حصلت مشكلة وأنا بعمل الحسابات الجديدة: %s" % exc)
        _say("افتح البرنامج — لو فيه مشكلة قول للمبرمج، والنسخة الاحتياطية موجودة.")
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

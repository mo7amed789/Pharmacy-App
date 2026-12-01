# -*- coding: utf-8 -*-
"""v6.91 — أداة الترخيص. بتشتغل على جهاز صاحب البرنامج بس، مش جوه التطبيق.

    py tools/licence_tool.py keygen
    py tools/licence_tool.py issue "صيدلية النور" 2026-12-01 2027-12-01 [رقم]
    py tools/licence_tool.py enforce on  --base "C:\\PharmacyApp"
    py tools/licence_tool.py enforce off --base "C:\\PharmacyApp"

keygen بيعمل ملفين جانب الأداة:
    licence_private.key   المفتاح الخاص — ميتحطّش على GitHub وميتوزّعش أبداً
    licence_public.txt    المفتاح العام — ده اللي بيتحط في licensing.LICENCE_PUBKEY_HEX

issue بيطبع مفتاح سطر واحد + كارت صغير للصيدلية (وبيحفظ نسخة في
licence_cards/ جنب الأداة عشان تبعتها للصيدلية زي ما هي).

enforce بيشغّل أو يقفل «وقف البيع الجديد عند انتهاء الترخيص» في قاعدة
بيانات صيدلية معيّنة. **مقفول افتراضياً** — مفيش جهاز بيتقفل عليه البيع
إلا لما تشغّله انت للصيدلية دي بالذات. السطر ده بيتكتب في إعدادات
الصيدلية وبس، ومش بيلمس أي فاتورة ولا صنف ولا مخزون.

لو ضاع المفتاح الخاص: مش هتقدر تعمل مفاتيح تانية. خزّنه في مكانين.
لو اتسرّب: أي حد يقدر يعمل مفاتيح. سيبه على جهازك بس.
"""
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)

import io  # noqa: E402

import database  # noqa: E402
import licensing  # noqa: E402
import update_signing  # noqa: E402

PRIV = os.path.join(ROOT, "licence_private.key")
PUB = os.path.join(ROOT, "licence_public.txt")


def cmd_keygen():
    if os.path.exists(PRIV):
        print("licence_private.key موجود بالفعل — مش هكتب فوقه.")
        print("لو عايز مفتاح جديد، انقله لمكان تاني الأول.")
        return 1
    seed = os.urandom(32)
    fd = os.open(PRIV, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "wb") as f:
        f.write(seed)
    key = update_signing.public_key(seed).hex()
    with open(PUB, "w", encoding="utf-8") as f:
        f.write(key + "\n")
    print("اتعمل مفتاح الترخيص.")
    print("المفتاح العام:")
    print("  " + key)
    print()
    print("حطه في ملف %s جنب قاعدة بيانات الصيدلية" % licensing.PUBLIC_KEY_NAME)
    print("(نفس فولدر pharmacy.db) — مش محتاج تعدّل كود ولا تبني البرنامج تاني.")
    print("أو سيبه في الكود في licensing.LICENCE_PUBKEY_HEX لو بتبني نسخة للصيدلية.")
    print()
    print("licence_private.key خليه على جهازك بس، وخزّنه في مكانين.")
    return 0


def cmd_issue(pharmacy, start, end, serial=""):
    try:
        with open(PRIV, "rb") as f:
            seed = f.read()
    except FileNotFoundError:
        print("مفيش licence_private.key — شغّل: py tools/licence_tool.py keygen")
        return 1
    if len(seed) != 32:
        print("ملف المفتاح الخاص تالف (لازم 32 بايت).")
        return 1
    try:
        key = licensing.issue(seed, pharmacy, start, end, serial)
    except ValueError as e:
        print("مش هينفع: %s" % e)
        return 1
    print()
    print("=" * 60)
    print("  مفتاح ترخيص — %s" % pharmacy)
    print("  من %s إلى %s" % (start, end))
    if serial:
        print("  رقم: %s" % serial)
    print("=" * 60)
    print()
    print(key)
    print()
    print("انسخ السطر اللي فوق زي ما هو وحطه في البرنامج:")
    print("  الإعدادات ← الترخيص ← إدخال مفتاح")
    print("=" * 60)
    card = ("كارت ترخيص\n"
            "الصيدلية: %s\n"
            "من: %s\n"
            "إلى: %s\n"
            "المفتاح:\n%s\n" % (pharmacy, start, end, key))
    if serial:
        card += "رقم: %s\n" % serial
    out_dir = os.path.join(ROOT, "licence_cards")
    try:
        os.makedirs(out_dir, exist_ok=True)
        safe = "".join(c for c in str(pharmacy) if c not in '\\/:*?"<>|').strip() or "card"
        path = os.path.join(out_dir, "%s-%s.txt" % (safe, serial or start))
        with io.open(path, "w", encoding="utf-8") as f:
            f.write(card)
        print()
        print("الكارت اتحفظ هنا (ابعته للصيدلية زي ما هو):")
        print("  " + path)
    except Exception as e:
        print("مش هينفع أحفظ الكارت: %s" % e)
    return 0


def cmd_enforce(state, base):
    """يشغّل/يقفل وقف البيع الجديد في قاعدة صيدلية معيّنة."""
    on = str(state).strip().lower() in ("on", "1", "yes", "true", "تشغيل")
    if str(state).strip().lower() in ("off", "0", "no", "false", "قفل"):
        on = False
    elif not on:
        print("اكتب on أو off.")
        return 2
    base = os.path.abspath(os.path.expanduser(base))
    path = base if base.lower().endswith(".db") else os.path.join(base, database.DB_NAME)
    if not os.path.exists(path):
        print("مفيش قاعدة بيانات هنا: %s" % path)
        return 1
    db = database.DB(path, init=False)
    try:
        before = licensing.enforce_enabled(db)
        licensing.set_enforce(db, on)
        after = licensing.enforce_enabled(db)
    finally:
        try:
            db.close()
        except Exception:
            pass
    print("وقف البيع الجديد عند انتهاء الترخيص: %s → %s"
          % ("مشغّل" if before else "مقفول", "مشغّل" if after else "مقفول"))
    print("  قاعدة البيانات: %s" % path)
    return 0


def main(argv):
    if len(argv) < 2:
        print(__doc__)
        return 2
    cmd = argv[1].lower()
    if cmd == "keygen":
        return cmd_keygen()
    if cmd == "enforce":
        if len(argv) < 4:
            print('الاستخدام: py tools/licence_tool.py enforce on|off --base "مجلد البرنامج"')
            return 2
        return cmd_enforce(argv[2], argv[4] if len(argv) > 4 else ".")
    if cmd == "issue":
        if len(argv) < 5:
            print('الاستخدام: py tools/licence_tool.py issue "اسم الصيدلية" YYYY-MM-DD YYYY-MM-DD [رقم]')
            return 2
        return cmd_issue(argv[2], argv[3], argv[4], argv[5] if len(argv) > 5 else "")
    print(__doc__)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv))

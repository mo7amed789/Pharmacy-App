# -*- coding: utf-8 -*-
"""v6.91 — أداة الترخيص. بتشتغل على جهاز صاحب البرنامج بس، مش جوه التطبيق.

    py tools/licence_tool.py keygen
    py tools/licence_tool.py issue "صيدلية النور" 2026-12-01 2027-12-01 [رقم]

keygen بيعمل ملفين جانب الأداة:
    licence_private.key   المفتاح الخاص — ميتحطّش على GitHub وميتوزّعش أبداً
    licence_public.txt    المفتاح العام — ده اللي بيتحط في licensing.LICENCE_PUBKEY_HEX

issue بيطبع مفتاح سطر واحد + كارت صغير للصيدلية.

لو ضاع المفتاح الخاص: مش هتقدر تعمل مفاتيح تانية. خزّنه في مكانين.
لو اتسرّب: أي حد يقدر يعمل مفاتيح. سيبه على جهازك بس.
"""
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)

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
    print("المفتاح العام — حطّه في licensing.LICENCE_PUBKEY_HEX:")
    print("  " + key)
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
    return 0


def main(argv):
    if len(argv) < 2:
        print(__doc__)
        return 2
    cmd = argv[1].lower()
    if cmd == "keygen":
        return cmd_keygen()
    if cmd == "issue":
        if len(argv) < 5:
            print('الاستخدام: py tools/licence_tool.py issue "اسم الصيدلية" YYYY-MM-DD YYYY-MM-DD [رقم]')
            return 2
        return cmd_issue(argv[2], argv[3], argv[4], argv[5] if len(argv) > 5 else "")
    print(__doc__)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv))

# -*- coding: utf-8 -*-
"""v6.85: مفتاح توقيع التحديثات + عمل المانيفست.

بيتشغّل على جهاز صاحب الصيدلية مرة واحدة (مش جوه البرنامج):

    py tools/sign_update.py keygen            # بيعمل private.key و public.txt
    py tools/sign_update.py sign <folder>     # بيعمل update_manifest.json

private.key ميتحطّش على GitHub وميتوزّعش مع البرنامج. البرنامج عنده
المفتاح العام بس (updater.UPDATE_PUBKEY_HEX).
"""
import hashlib
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)

import update_signing  # noqa: E402

SKIP_DIRS = {"backups", ".git", "certs", "receipts", ".keys", "__pycache__",
             "node_modules", "dist", "build"}
SKIP_FILES = {"pharmacy.db", "error.log", "startup.log", "private.key"}


def _iter_files(folder):
    for dirpath, dirnames, filenames in os.walk(folder):
        dirnames[:] = [d for d in dirnames if d not in SKIP_DIRS]
        for fn in sorted(filenames):
            if fn in SKIP_FILES or fn.endswith((".db", ".db-wal", ".db-shm",
                                                ".pyc", ".log")):
                continue
            full = os.path.join(dirpath, fn)
            rel = os.path.relpath(full, folder).replace(os.sep, "/")
            yield full, rel


def cmd_keygen(out_dir="."):
    seed = os.urandom(32)
    priv = os.path.join(out_dir, "private.key")
    pub = os.path.join(out_dir, "public.txt")
    if os.path.exists(priv):
        print("private.key موجود بالفعل — مش هكتب فوقه. امسحه لو عايز مفتاح جديد.")
        return 1
    fd = os.open(priv, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "wb") as f:
        f.write(seed)
    key = update_signing.public_key(seed).hex()
    with open(pub, "w", encoding="utf-8") as f:
        f.write(key + "\n")
    print("اتعمل المفتاح.")
    print("المفتاح العام (حطّه في updater.UPDATE_PUBKEY_HEX):")
    print("  " + key)
    print("private.key خليه على جهازك بس — متحطّهوش على GitHub.")
    return 0


def cmd_sign(folder, key_path=None, sha=""):
    key_path = key_path or os.path.join(ROOT, "private.key")
    if not os.path.isdir(folder):
        print("المجلد مش موجود: %s" % folder)
        return 1
    with open(key_path, "rb") as f:
        seed = f.read()
    if len(seed) != 32:
        print("private.key غلط (لازم 32 بايت)")
        return 1
    files = {}
    for full, rel in _iter_files(folder):
        with open(full, "rb") as fh:
            files[rel] = hashlib.sha256(fh.read()).hexdigest()
    manifest = {"sha": sha or "", "files": files}
    payload = json.dumps({"sha": manifest["sha"], "files": files},
                         sort_keys=True, separators=(",", ":"),
                         ensure_ascii=False).encode("utf-8")
    manifest["signature"] = update_signing.sign(seed, payload).hex()
    out = os.path.join(folder, "update_manifest.json")
    with open(out, "w", encoding="utf-8") as f:
        json.dump(manifest, f, ensure_ascii=False, indent=1, sort_keys=True)
    print("اتكتب %s (%d ملف)." % (out, len(files)))
    print("الـsha في المانيفست: %s" % (manifest["sha"] or "(فاضي — مرّر الـsha كوسيط تالت)"))
    return 0


def main(argv):
    if len(argv) < 2:
        print(__doc__)
        return 2
    cmd = argv[1]
    if cmd == "keygen":
        return cmd_keygen(argv[2] if len(argv) > 2 else ".")
    if cmd == "sign":
        if len(argv) < 3:
            print("استخدم: py tools/sign_update.py sign <folder> [sha]")
            return 2
        return cmd_sign(argv[2], sha=(argv[3] if len(argv) > 3 else ""),
                        key_path=(argv[4] if len(argv) > 4 else None))
    print(__doc__)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv))

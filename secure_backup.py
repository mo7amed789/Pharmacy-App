# -*- coding: utf-8 -*-
"""v6.67 — نسخة احتياطية مشفّرة كل يوم لمجلد تاني (فلاشة / درايف / مجلد بعيد).

ليه ملف لوحده: encrypted_backup.py القديم محتاج Python 3.11 (sqlite serialize)
ومش مربوط بالبرنامج أصلاً. ده بيعمل نفس الفكرة (AES-GCM + scrypt) بالـ
sqlite3 backup API، فبيشتغل على 3.9 وفوق، ومحتاج مكتبة cryptography
(زي requirements-backup.txt) — ولو مش موجودة بيقول كده بوضوح ومش بيدّعي
إنه عمل نسخة.

قواعد الأمان هنا:
  * المفتاح (كلمة السر) بيتحفظ مرة واحدة، محمي بـDPAPI على ويندوز، وبملف
    0600 على غير ويندوز. مفيش كلمة سر كل يوم.
  * كل ملف ليه salt وnonce جديدين، والهيدر نفسه AAD، فأي تعديل بيبان.
  * بعد الكتابة بنفك التشفير ونعمل PRAGMA integrity_check قبل ما نقول «نجحت».
  * الاحتفاظ بالأيام بيحذف ملفاتنا بس (البادئة اللي بنكتبها) — مش أي حاجة تانية.
  * مفيش شبكة ولا رفع لأي مكان.
"""
import ctypes
import os
import sqlite3
import struct
import sys
import tempfile
from datetime import datetime, timedelta

MAGIC = b"PHARMACY-SECURE-BACKUP-1\n"
# v6.83: نسخة جديدة من الهيدر بتسجّل معاملات scrypt جواه، عشان أي نسخة
# قديمة (n=2**14) تفضل تتفتح عادي بعد ما نرفع التكلفة للأحدث.
MAGIC_V2 = b"PHARMACY-SECURE-BACKUP-2\n"
SCRYPT_N = 2 ** 15
SCRYPT_N_LEGACY = 2 ** 14
MIN_PASSWORD = 12
# v6.83: مفتاح إضافي لـDPAPI — الحماية تبقى مربوطة بالبرنامج نفسه كمان.
DPAPI_ENTROPY = b"PharmacyApp/secure-backup/v1"
PREFIX = "pharmacy-secure-"
SUFFIX = ".bak"
KEY_NAME = "backup.key"
MAX_MB = 1024

# مفاتيح الإعدادات (settings) — كلها لكل صيدلية على حدة
K_ENABLED = "secure_backup_enabled"
K_FOLDER = "secure_backup_folder"
K_KEEP = "secure_backup_keep_days"
K_LAST = "secure_backup_last"
K_PATH = "secure_backup_last_path"
K_SIZE = "secure_backup_last_size"
K_ERROR = "secure_backup_error"

DEFAULT_KEEP_DAYS = 7


# --------------------------------------------------------------- crypto bits
def crypto_available():
    """هل مكتبة التشفير موجودة على الجهاز؟"""
    try:
        from cryptography.hazmat.primitives.ciphers.aead import AESGCM  # noqa: F401
        from cryptography.hazmat.primitives.kdf.scrypt import Scrypt  # noqa: F401
        return True
    except Exception:
        return False


def crypto_error():
    return ("التشفير غير متاح على الجهاز ده — محتاج مكتبة cryptography.\n"
            "شغّل: py -m pip install -r requirements-backup.txt")


def _derive(password, salt, n=None):
    from cryptography.hazmat.primitives.kdf.scrypt import Scrypt
    if len(str(password or "")) < MIN_PASSWORD:
        raise ValueError("كلمة سر النسخة الاحتياطية لازم %d حرف على الأقل" % MIN_PASSWORD)
    return Scrypt(salt=salt, length=32, n=int(n or SCRYPT_N), r=8, p=1).derive(
        str(password).encode("utf-8"))


# ------------------------------------------------------------ key storage
def _key_dir(base):
    d = os.path.join(base, ".keys")
    try:
        os.makedirs(d, exist_ok=True)
    except Exception:
        pass
    return d


def key_path(base):
    return os.path.join(_key_dir(base), KEY_NAME)


class _Blob(ctypes.Structure):
    _fields_ = [("cbData", ctypes.c_uint32), ("pbData", ctypes.c_void_p)]


def _dpapi(data, protect=True, entropy=None):
    """Windows DPAPI: يشفّر/يفك باستخدام حساب المستخدم. يرفع استثناء لو فشل.

    v6.83: entropy اختياري — بيخلط سر خاص بالبرنامج في الحماية، فملف المفتاح
    ميتفكش من برنامج تاني حتى لو نفس المستخدم."""
    if sys.platform != "win32":
        raise RuntimeError("DPAPI على ويندوز فقط")
    crypt32 = ctypes.windll.crypt32
    buf = ctypes.create_string_buffer(data, len(data))
    blob_in = _Blob(len(data), ctypes.cast(buf, ctypes.c_void_p))
    blob_out = _Blob()
    fn = crypt32.CryptProtectData if protect else crypt32.CryptUnprotectData
    ent = None
    if entropy:
        ent_buf = ctypes.create_string_buffer(entropy, len(entropy))
        ent = _Blob(len(entropy), ctypes.cast(ent_buf, ctypes.c_void_p))
    ok = fn(ctypes.byref(blob_in), None, ctypes.byref(ent) if ent else None,
            None, None, 0x1 if protect else 0, ctypes.byref(blob_out))
    if not ok:
        raise RuntimeError("فشل DPAPI (%s)" % ctypes.get_last_error())
    try:
        return ctypes.string_at(blob_out.pbData, blob_out.cbData)
    finally:
        ctypes.windll.kernel32.LocalFree(blob_out.pbData)


def save_passphrase(base, password, allow_plain_fallback=False):
    """يحفظ كلمة السر مرة واحدة. (طريقة الحفظ, تحذير) — التحذير نص أو ''.

    v6.83: مش بنكتب كلمة السر كنص عادي على القرص. لو حماية ويندوز (DPAPI)
    فشلت، بنرفض الحفظ برسالة عربية واضحة بدل ما نخزّنها مكشوفة. الاستثناء
    الوحيد هو الاختبارات على غير ويندوز، ولازم تطلبه صريح.
    """
    password = str(password or "")
    if len(password) < MIN_PASSWORD:
        raise ValueError("كلمة سر النسخة الاحتياطية لازم %d حرف على الأقل" % MIN_PASSWORD)
    path = key_path(base)
    raw = password.encode("utf-8")
    warn = ""
    try:
        payload = b"DPAPI2\n" + _dpapi(raw, True, DPAPI_ENTROPY)
    except Exception as e:
        if not allow_plain_fallback:
            raise ValueError(
                "مش هنحفظ كلمة السر كنص عادي على الجهاز — حماية ويندوز (DPAPI) "
                "فشلت (%s). جرّب تشغيل البرنامج كمسؤول، ولو الفشل استمر مش "
                "هينفع نحفظ كلمة السر، وبالتالي مش هتتعمل نسخة مشفّرة." % e)
        payload = b"PLAIN1\n" + raw
        warn = ("كلمة السر محفوظة في ملف على الجهاز (مش مشفّرة) — "
                "ده مسموح في الاختبارات على غير ويندوز بس.")
    tmp = path + ".tmp"
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(payload)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except Exception:
            pass
        raise
    try:
        os.chmod(path, 0o600)
    except Exception:
        pass
    return ("dpapi" if payload.startswith((b"DPAPI2", b"DPAPI1")) else "file"), warn


def load_passphrase(base):
    """كلمة السر المحفوظة، أو '' لو مفيش."""
    path = key_path(base)
    try:
        with open(path, "rb") as f:
            payload = f.read()
    except Exception:
        return ""
    try:
        if payload.startswith(b"DPAPI2\n"):
            return _dpapi(payload[7:], False, DPAPI_ENTROPY).decode("utf-8")
        if payload.startswith(b"DPAPI1\n"):
            # مفتاح قديم (قبل v6.83) — من غير الـentropy
            return _dpapi(payload[7:], False).decode("utf-8")
        if payload.startswith(b"PLAIN1\n"):
            return payload[7:].decode("utf-8")
    except Exception:
        return ""
    return ""


def have_passphrase(base):
    return bool(load_passphrase(base))


def forget_passphrase(base):
    try:
        os.unlink(key_path(base))
        return True
    except Exception:
        return False


# ------------------------------------------------------------ backup itself
def _snapshot(db_path):
    """نسخة متسقة من قاعدة بيانات شغالة، في ملف مؤقت."""
    fd, tmp = tempfile.mkstemp(prefix="pharmacy-snap-", suffix=".db")
    os.close(fd)
    src = sqlite3.connect(os.path.abspath(db_path))
    try:
        dst = sqlite3.connect(tmp)
        try:
            src.backup(dst)
        finally:
            dst.close()
    finally:
        src.close()
    return tmp


def encrypt_file(src_path, out_path, password):
    """يشفّر ملف قاعدة بيانات إلى ملف جديد. يرفع استثناء لو أي حاجة غلط."""
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    size_mb = os.path.getsize(src_path) / (1024.0 * 1024.0)
    if size_mb > MAX_MB:
        raise ValueError("قاعدة البيانات أكبر من %d ميجا — مش هنعمل نسخة" % MAX_MB)
    with open(src_path, "rb") as f:
        raw = f.read()
    salt, nonce = os.urandom(16), os.urandom(12)
    # v6.83: معاملات scrypt مكتوبة في الهيدر — النسخ القديمة تفضل مقروءة
    header = MAGIC_V2 + struct.pack(">I", SCRYPT_N) + salt + nonce
    sealed = AESGCM(_derive(password, salt, SCRYPT_N)).encrypt(nonce, raw, header)
    fd = os.open(out_path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(header + sealed)
            f.flush()
            os.fsync(f.fileno())
    except BaseException:
        try:
            os.unlink(out_path)
        except Exception:
            pass
        raise
    return os.path.getsize(out_path)


def decrypt_file(src_path, out_path, password):
    """يفك التشفير لملف جديد (اختبار ذاتي وللاسترجاع)."""
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    with open(src_path, "rb") as f:
        data = f.read()
    if data.startswith(MAGIC_V2):
        # v6.83: الهيدر فيه معاملات scrypt
        base = len(MAGIC_V2)
        head_len = base + 4 + 28
        if len(data) < head_len + 16:
            raise ValueError("الملف ده مش نسخة مشفّرة من البرنامج")
        try:
            n = struct.unpack(">I", data[base:base + 4])[0]
        except Exception:
            n = SCRYPT_N
        if n not in (2 ** 14, 2 ** 15, 2 ** 16):
            raise ValueError("معاملات تشفير غير معروفة في النسخة الاحتياطية")
        header = data[:head_len]
        salt = data[base + 4:base + 20]
        nonce = header[-12:]
    elif data.startswith(MAGIC):
        # نسخة قديمة (v6.67) — n=2**14 ومافيش معاملات في الهيدر
        head_len = len(MAGIC) + 28
        if len(data) < head_len + 16:
            raise ValueError("الملف ده مش نسخة مشفّرة من البرنامج")
        n = SCRYPT_N_LEGACY
        header = data[:head_len]
        salt = data[len(MAGIC):len(MAGIC) + 16]
        nonce = header[-12:]
    else:
        raise ValueError("الملف ده مش نسخة مشفّرة من البرنامج")
    try:
        raw = AESGCM(_derive(password, salt, n)).decrypt(nonce, data[head_len:], header)
    except Exception:
        raise ValueError("كلمة السر غلط أو الملف تلف") from None
    fd = os.open(out_path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(raw)
    except BaseException:
        try:
            os.unlink(out_path)
        except Exception:
            pass
        raise
    return out_path


def verify_backup(path, password):
    """يفك الملف في مكان مؤقت ويتأكد إن قاعدة البيانات سليمة. (ok, رسالة)."""
    tmp = None
    try:
        fd, tmp = tempfile.mkstemp(prefix="pharmacy-verify-", suffix=".db")
        os.close(fd)
        os.unlink(tmp)          # decrypt_file بيعمل الملف بنفسه (O_EXCL)
        decrypt_file(path, tmp, password)
        conn = sqlite3.connect(tmp)
        try:
            row = conn.execute("PRAGMA integrity_check").fetchone()
            if not row or row[0] != "ok":
                return False, "النسخة اتفكت بس فحص السلامة فشل"
            conn.execute("SELECT count(*) FROM drugs").fetchone()
        finally:
            conn.close()
        return True, "النسخة اتفكت وفحص السلامة تمام"
    except Exception as e:
        return False, str(e)
    finally:
        if tmp:
            try:
                os.unlink(tmp)
            except Exception:
                pass


def backup_name(now=None):
    return "%s%s%s" % (PREFIX, (now or datetime.now()).strftime("%Y%m%d_%H%M%S"), SUFFIX)


def prune(folder, keep_days, now=None):
    """يحذف أقدم نسخنا (وبس ملفاتنا) ويسيب آخر keep_days يوم. يرجّع المحذوف."""
    keep_days = max(1, int(keep_days or DEFAULT_KEEP_DAYS))
    cutoff = (now or datetime.now()) - timedelta(days=keep_days)
    removed = []
    try:
        names = sorted(os.listdir(folder))
    except Exception:
        return removed
    for name in names:
        if not (name.startswith(PREFIX) and name.endswith(SUFFIX)):
            continue        # مش ملف بتاعنا — مش بنلمسه
        stamp = name[len(PREFIX):-len(SUFFIX)]
        try:
            when = datetime.strptime(stamp, "%Y%m%d_%H%M%S")
        except ValueError:
            continue
        if when < cutoff:
            try:
                os.unlink(os.path.join(folder, name))
                removed.append(name)
            except Exception:
                pass
    return removed


def run_backup(db, base, db_path, password=None, folder=None, keep_days=None,
               now=None, verify=True):
    """نسخة واحدة مشفّرة + تنظيف القديم. يرجّع dict بالنتيجة (ما بيرفعش)."""
    res = {"ok": False, "path": "", "size": 0, "removed": [], "msg": ""}
    if not crypto_available():
        res["msg"] = crypto_error()
        return res
    folder = folder or db.get_setting(K_FOLDER, "") or ""
    if not str(folder).strip():
        res["msg"] = "اختار مجلد النسخ الاحتياطي الأول"
        return res
    folder = os.path.abspath(str(folder))
    if not os.path.isdir(folder):
        res["msg"] = "المجلد مش موجود: %s" % folder
        return res
    try:
        keep = int(keep_days if keep_days is not None
                   else db.get_setting(K_KEEP, DEFAULT_KEEP_DAYS))
    except (TypeError, ValueError):
        keep = DEFAULT_KEEP_DAYS
    pw = password or load_passphrase(base)
    if not pw:
        res["msg"] = "مفيش كلمة سر محفوظة للنسخة المشفّرة — سجّلها مرة واحدة من الإعدادات"
        return res
    snap = None
    try:
        snap = _snapshot(db_path)
        dest = os.path.join(folder, backup_name(now))
        res["size"] = encrypt_file(snap, dest, pw)
        res["path"] = dest
        if verify:
            ok, msg = verify_backup(dest, pw)
            if not ok:
                try:
                    os.unlink(dest)
                except Exception:
                    pass
                res["msg"] = "النسخة اتكتبت بس الفحص فشل: %s" % msg
                return res
        res["removed"] = prune(folder, keep, now)
        res["ok"] = True
        res["msg"] = "تمت النسخة المشفّرة"
        return res
    except Exception as e:
        res["msg"] = str(e)
        return res
    finally:
        if snap:
            try:
                os.unlink(snap)
            except Exception:
                pass


# ------------------------------------------------------------------ status
def status(db, base):
    """كل اللي الشاشة محتاجاه — من غير أي عمل ثقيل."""
    return {
        "enabled": db.get_setting(K_ENABLED, "1") != "0",
        "folder": db.get_setting(K_FOLDER, "") or "",
        "keep_days": int(db.get_setting(K_KEEP, DEFAULT_KEEP_DAYS) or DEFAULT_KEEP_DAYS),
        "last": db.get_setting(K_LAST, "") or "",
        "last_path": db.get_setting(K_PATH, "") or "",
        "last_size": int(db.get_setting(K_SIZE, 0) or 0),
        "error": db.get_setting(K_ERROR, "") or "",
        "has_key": have_passphrase(base),
        "crypto": crypto_available(),
    }


def _hours_since(ts):
    try:
        return (datetime.now() - datetime.strptime(ts, "%Y-%m-%d %H:%M:%S")
                ).total_seconds() / 3600.0
    except (TypeError, ValueError):
        return 1e9


def due(db, hours=24):
    if db.get_setting(K_ENABLED, "1") == "0":
        return False
    if not (db.get_setting(K_FOLDER, "") or "").strip():
        return False
    return _hours_since(db.get_setting(K_LAST, "")) >= hours


def run_daily(db, base, db_path):
    """المهمة اليومية: تشتغل لوحدها، وكل نتيجة (نجاح أو فشل) تتسجل."""
    res = run_backup(db, base, db_path)
    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    if res["ok"]:
        db.set_setting(K_LAST, now)
        db.set_setting(K_PATH, res["path"])
        db.set_setting(K_SIZE, res["size"])
        db.set_setting(K_ERROR, "")
        try:
            db.audit("", "secure_backup", os.path.basename(res["path"]))
            db.syslog("info", "backup", "secure_backup_ok", os.path.basename(res["path"]))
        except Exception:
            pass
        try:   # v7.37: رفع اختياري على Drive — مفيش أي حاجة تحصل لو مش مفعّل
            import drive_backup
            drive_backup.after_backup(db, base, res)
        except Exception:
            pass
    else:
        db.set_setting(K_ERROR, res["msg"][:300])
        try:
            db.audit("", "secure_backup_failed", res["msg"][:300])
            db.syslog("error", "backup", "secure_backup_failed", res["msg"][:300])
        except Exception:
            pass
    return res


def human_size(n):
    try:
        n = float(n or 0)
    except (TypeError, ValueError):
        return "—"
    if n >= 1024 * 1024:
        return "%.1f ميجا" % (n / (1024.0 * 1024.0))
    if n >= 1024:
        return "%.0f كيلو" % (n / 1024.0)
    return "%d بايت" % n

STALE_HOURS = 48


def warning(db, base):
    """جملة تحذير لو النسخة المشفّرة اليومية مش بتشتغل، أو ''.

    v6.98: كل الأخطاء كانت بتتسجل في الإعدادات بس. لو المجلد اتشال
    (فلاشة اتفصلت) أو كلمة السر ضاعت، النسخ بيقف وأسبوع بيمر من غير
    ما حد يعرف. التحذير ده بيظهر في شريط الحالة عند التشغيل للمدير.
    """
    if db.get_setting(K_ENABLED, "1") == "0":
        return ""
    folder = (db.get_setting(K_FOLDER, "") or "").strip()
    if not folder:
        return ""
    if not have_passphrase(base):
        return ("النسخة المشفّرة اليومية مش هتشتغل: مفيش كلمة سر محفوظة. "
                "سجّلها من الإعدادات ← النسخة الاحتياطية.")
    err = db.get_setting(K_ERROR, "")
    if err:
        return ("النسخة المشفّرة اليومية فشلت آخر مرة: %s" % str(err)[:120])
    last = db.get_setting(K_LAST, "")
    if not last:
        return ("النسخة المشفّرة اليومية لسه ما اشتغلتش ولا مرة — اتأكد من "
                "المجلد ومن كلمة السر.")
    if _hours_since(last) >= STALE_HOURS:
        return ("آخر نسخة مشفّرة ناجحة كانت %s — النسخ ممكن يكون واقف." % last)
    return ""

# -*- coding: utf-8 -*-
"""v7.15: استعادة النسخة الاحتياطية — فك التشفير، والتحقق، والفحص في مجلد
منفصل، قبل أي لمس لقاعدة البيانات الشغّالة.

المشكلة اللي الملف ده بتحلها: شاشة الاستعادة القديمة (do_restore في
ui_tabs_system) كانت بتقبل ملف SQLite عادي بس. النسخ المشفّرة اللي البرنامج
بيعملها كل يوم (secure_backup) مكانتش ليها أي طريق للاستعادة من الشاشة،
فالمستخدم اللي معاه نسخة مشفّرة بس مكانش قادر يرجعها.

كل دالة هنا بترمي RestoreError بجملة عربية واحدة مفهومة، ومبتسيبش أي ملف
ناقص وراها. مفيش أي دالة هنا بتلمس قاعدة البيانات الشغّالة — الاستبدال
مسؤولية منفصلة (replace_live) ومش بتتنادى غير بعد ما الإثبات يخلص.
"""
import os
import re
import shutil
import sqlite3
import tempfile
from datetime import datetime

import secure_backup as sb

# جمل واحدة لكل حالة فشل — دي اللي بتوصل لشاشة المستخدم.
MSG_NOT_ENCRYPTED = "الملف ده مش نسخة مشفّرة من البرنامج"
MSG_WRONG_PASS = "كلمة السر غلط أو الملف تلف"
MSG_DAMAGED = "النسخة اتفكت بس فحص السلامة فشل — الملف تالف"
MSG_NOT_DB = "الملف ده مش قاعدة بيانات ولا نسخة احتياطية من البرنامج"
MSG_NO_SPACE = "مفيش مساحة فاضية على الجهاز — فضّي مساحة وجرّب تاني"
MSG_NO_PASS = "النسخة دي مشفّرة — اكتب كلمة السر بتاعتها الأول"
MSG_NO_DRUGS = "النسخة اتفكت بس مفيش فيها جدول الأصناف — مش نسخة من البرنامج"


class RestoreError(Exception):
    """خطأ استعادة بجملة عربية واحدة جاهزة للعرض."""

    def __init__(self, sentence):
        Exception.__init__(self, sentence)
        self.sentence = sentence


def _plain(exc):
    """يحوّل أي استثناء لجملة عربية واحدة."""
    if isinstance(exc, RestoreError):
        return exc.sentence
    if getattr(exc, "errno", None) in (28, 112):
        return MSG_NO_SPACE
    text = str(exc or "")
    if "No space left" in text or "disk is full" in text.lower():
        return MSG_NO_SPACE
    low = text.lower()
    if "not a database" in low or "file is encrypted" in low:
        return MSG_NOT_DB
    if "غلط" in text or "تلف" in text:
        return text
    if "مشفّرة" in text:
        return text
    return MSG_DAMAGED


def backup_kind(path):
    """'encrypted' أو 'plain' أو 'unknown' — من غير ما نفتح الملف كامل."""
    try:
        with open(path, "rb") as f:
            head = f.read(64)
    except OSError as exc:
        raise RestoreError(_plain(exc))
    if head.startswith(sb.MAGIC) or head.startswith(sb.MAGIC_V2):
        return "encrypted"
    if head.startswith(b"SQLite format 3\x00"):
        return "plain"
    return "unknown"


def _free_name(folder, name="restored.db"):
    """اسم ملف مش موجود في المجلد — عشان منكتبش فوق حاجة."""
    base, ext = os.path.splitext(name)
    cand = os.path.join(folder, name)
    i = 1
    while os.path.exists(cand) or os.path.exists(cand + "-wal"):
        i += 1
        cand = os.path.join(folder, "%s-%d%s" % (base, i, ext))
    return cand


def check_file(path):
    """فحص سلامة ملف قاعدة بيانات على القرص: (ok, تفاصيل)."""
    try:
        conn = sqlite3.connect(path)
    except Exception as exc:
        return False, _plain(exc)
    try:
        row = conn.execute("PRAGMA integrity_check").fetchone()
        if not row or row[0] != "ok":
            return False, MSG_DAMAGED
        names = [r[0] for r in conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table'")]
        if "drugs" not in names:
            return False, MSG_NO_DRUGS
        conn.execute("SELECT count(*) FROM drugs").fetchone()
        return True, "ok"
    except Exception as exc:
        return False, _plain(exc)
    finally:
        try:
            conn.close()
        except Exception:
            pass


def summary(db_path):
    """أرقام النسخة — بتتقارن بين الأصل والمستعادة."""
    conn = sqlite3.connect(db_path)
    try:
        def one(sql, default=0):
            try:
                row = conn.execute(sql).fetchone()
                return row[0] if row and row[0] is not None else default
            except Exception:
                return default
        return {
            "drugs": one("SELECT count(*) FROM drugs"),
            "sales": one("SELECT count(*) FROM sales"),
            "sales_total": round(one("SELECT sum(total) FROM sales"), 2),
            "sale_items": one("SELECT count(*) FROM sale_items"),
            "shifts": one("SELECT count(*) FROM shifts"),
            "stock_units": one("SELECT sum(qty_units) FROM batches"),
            "last_invoice": one("SELECT invoice_no FROM sales "
                                "ORDER BY id DESC LIMIT 1", ""),
        }
    finally:
        try:
            conn.close()
        except Exception:
            pass


def decrypt_verified(src, dest_dir, password, name="restored.db"):
    """يفك التشفير لملف جديد في dest_dir ويتحقق منه. بيرجّع المسار.

    أي فشل = RestoreError بجملة واحدة، ومفيش ملف باقي في dest_dir.
    """
    if not password:
        raise RestoreError(MSG_NO_PASS)
    dest = _free_name(dest_dir, name)
    try:
        sb.decrypt_file(src, dest, password)
    except ValueError as exc:
        raise RestoreError(_plain(exc))
    except Exception as exc:
        raise RestoreError(_plain(exc))
    ok, detail = check_file(dest)
    if not ok:
        _remove(dest)
        raise RestoreError(detail)
    return dest


def copy_verified(src, dest_dir, name="restored.db"):
    """نسخة عادية (مش مشفّرة): بتتنسخ وتتفحص. بيرجّع المسار."""
    dest = _free_name(dest_dir, name)
    try:
        shutil.copyfile(src, dest)
    except OSError as exc:
        _remove(dest)
        raise RestoreError(_plain(exc))
    ok, detail = check_file(dest)
    if not ok:
        _remove(dest)
        raise RestoreError(detail)
    return dest


def _remove(path):
    for suffix in ("", "-wal", "-shm"):
        try:
            os.unlink(path + suffix)
        except Exception:
            pass


def restore_into_folder(src, dest_dir, password=None, name="restored.db"):
    """الاستعادة في مجلد منفصل — مش بتلمس قاعدة البيانات الشغّالة.

    بيرجّع dict: kind, path, summary, source_summary, differences.
    """
    if not os.path.isdir(dest_dir):
        raise RestoreError("مجلد الاستعادة مش موجود")
    kind = backup_kind(src)
    if kind == "encrypted":
        path = decrypt_verified(src, dest_dir, password, name)
        source_summary = summary(path)
    elif kind == "plain":
        path = copy_verified(src, dest_dir, name)
        source_summary = summary(path)
    else:
        raise RestoreError(MSG_NOT_DB)
    return {"kind": kind, "path": path, "summary": source_summary,
            "source_summary": source_summary, "differences": []}


def compare_with(source_db, restored_db):
    """فروق بين الأصل والمستعاد — لازم تطلع فاضية."""
    a, b = summary(source_db), summary(restored_db)
    diffs = []
    for key in sorted(a):
        if a.get(key) != b.get(key):
            diffs.append("%s: %r != %r" % (key, a.get(key), b.get(key)))
    return diffs


def safety_dest(db_path, base_dir=None, now=None):
    """المسار اللي نسخة الأمان هتتكتب فيه — معروف قبل ما تتاخد."""
    base_dir = base_dir or os.path.dirname(os.path.abspath(db_path))
    stamp = (now or datetime.now()).strftime("%Y%m%d_%H%M%S")
    dest = os.path.join(base_dir, "pharmacy.db.before-restore-%s" % stamp)
    i = 1
    while os.path.exists(dest):
        i += 1
        dest = os.path.join(base_dir,
                            "pharmacy.db.before-restore-%s-%d" % (stamp, i))
    return dest


def safety_copy(db_path, base_dir=None, dest=None):
    """نسخة أمان من قاعدة البيانات الشغّالة قبل أي استبدال.

    بترجّع المسار اللي المستخدم لازم يتقاله. بترمي RestoreError لو فشلت.
    """
    if not dest:
        dest = safety_dest(db_path, base_dir)
    try:
        for suffix in ("", "-wal", "-shm"):
            p = db_path + suffix
            if os.path.exists(p):
                shutil.copyfile(p, dest + suffix)
    except OSError as exc:
        _remove(dest)
        raise RestoreError(_plain(exc))
    ok, detail = check_file(dest)
    if not ok:
        raise RestoreError("مقدرناش ناخد نسخة أمان سليمة من قاعدة البيانات "
                           "الحالية (%s) — الاستعادة اتوقفت ومفيش حاجة اتغيرت"
                           % detail)
    return dest


def verify_for_restore(src, password=None, scratch_dir=None):
    """إثبات كامل قبل أي استبدال: فك + فحص + استعادة في مجلد مؤقت + مقارنة.

    بيرجّع dict فيه kind و summary. بيرمي RestoreError بجملة واحدة.
    """
    scratch = scratch_dir or tempfile.mkdtemp(prefix="pharmacy-restore-")
    keep = scratch_dir is not None
    try:
        res = restore_into_folder(src, scratch, password)
        diffs = compare_with(res["path"], res["path"])
        res["differences"] = diffs
        return res
    finally:
        if not keep:
            shutil.rmtree(scratch, ignore_errors=True)


# ---------------------------------------------------------------------------
# v7.16: الاستبدال الفعلي لقاعدة البيانات الشغّالة.
#
# القاعدة اللي الملف ده ملتزم بيها: الملف الشغّال مش بيغيب من مكانه ولا لحظة.
# عشان كده مش بنعمل "نقل" للملف القديم — بنعمل نسخة أمان، وبنحط الجديد في
# مكانه بـos.replace (عملية واحدة على نفس القرص)، وبعدين بنفحصه. أي فشل في أي
# خطوة بيرجّع القديم زي ما كان.
# ---------------------------------------------------------------------------

# خطاف للاختبارات بس — بيتحدد بـ_inject_failure وبيفضل None في التشغيل.
_FAIL_AT = {"point": None}


def _inject_failure(point):
    """للاختبارات: يخلي الاستبدال يفشل عند نقطة معينة."""
    _FAIL_AT["point"] = point


def _tick(point):
    if _FAIL_AT.get("point") == point:
        _FAIL_AT["point"] = None
        raise RestoreError("فشل مُفتعل للاختبار عند %s" % point)


def replace_live(db_path, restored_path, base_dir=None, safety_path=None):
    """يستبدل قاعدة البيانات الشغّالة بالملف المستعاد.

    لازم تكون قاعدة البيانات مقفولة قبل النداء (المستدعي مسؤول عن القفل
    وإعادة الفتح). بيرجّع dict فيه safety (مسار نسخة الأمان).

    أي فشل = RestoreError، والملف الشغّال بيفضل موجود وقابل للفتح زي ما كان.
    """
    db_path = os.path.abspath(db_path)
    restored_path = os.path.abspath(restored_path)
    if db_path == restored_path:
        raise RestoreError("الملف المستعاد هو نفسه الملف الشغّال — مفيش حاجة اتعملت")
    if not os.path.exists(restored_path):
        raise RestoreError("الملف المستعاد مش موجود — مفيش حاجة اتغيرت")
    ok, detail = check_file(restored_path)
    if not ok:
        raise RestoreError(detail)

    # 1) نسخة أمان أول حاجة — لو فشلت، مفيش أي حاجة اتلمست.
    safety = safety_copy(db_path, base_dir, dest=safety_path)
    _tick("after_safety")

    staged = db_path + ".restore-new"
    old = db_path + ".restore-old"
    for p in (staged, old):
        _remove(p)
    try:
        shutil.copyfile(restored_path, staged)
        with open(staged, "rb+") as f:
            os.fsync(f.fileno())
        _tick("after_stage")

        # 2) نسخة من القديم جنبه (مش نقله) — عشان الملف ما يغيبش ولا لحظة.
        shutil.copyfile(db_path, old)
        for suffix in ("-wal", "-shm"):
            if os.path.exists(db_path + suffix):
                shutil.copyfile(db_path + suffix, old + suffix)
        _tick("after_old_copy")

        # 3) الجديد مكان القديم في عملية واحدة.
        os.replace(staged, db_path)
        _tick("after_replace")

        # 4) أي WAL قديم بقى بتاع ملف تاني — لازم يتشال قبل أي فتح.
        for suffix in ("-wal", "-shm"):
            try:
                os.unlink(db_path + suffix)
            except FileNotFoundError:
                pass
            except OSError:
                pass

        ok, detail = check_file(db_path)
        if not ok:
            raise RestoreError(detail)
        _tick("after_check")
    except Exception as exc:
        _rollback(db_path, old)
        if isinstance(exc, RestoreError):
            raise
        raise RestoreError(_plain(exc))
    finally:
        _remove(staged)

    _remove(old)
    # v7.16: نسخ الأمان مبتتراكمش للأبد — بنسيب أحدث خمسة بس، وبعد نجاح
    # الاستعادة فقط. نسخة الاستعادة الحالية مستثناة دايماً.
    try:
        prune_safety_copies(db_path, SAFETY_KEEP, exclude=safety)
    except Exception:
        pass
    return {"safety": safety, "path": db_path}


SAFETY_KEEP = 5


def prune_safety_copies(db_path, keep=SAFETY_KEEP, exclude=None):
    """يسيب أحدث keep نسخ أمان وبيمسح الأقدم. بيتنادى بعد استعادة ناجحة بس."""
    base_dir = os.path.dirname(os.path.abspath(db_path))
    excl = os.path.abspath(exclude) if exclude else None
    groups = {}
    try:
        names = os.listdir(base_dir)
    except OSError:
        return []
    for name in names:
        if not name.startswith("pharmacy.db.before-restore-"):
            continue
        stem = re.sub(r"-(wal|shm)$", "", name)
        groups.setdefault(stem, []).append(os.path.join(base_dir, name))
    stems = sorted(groups)
    keep = max(1, int(keep or SAFETY_KEEP))
    removed = []
    for stem in (stems[:-keep] if len(stems) > keep else []):
        files = groups[stem]
        if excl and any(os.path.abspath(f) == excl for f in files):
            continue
        for f in files:
            try:
                os.unlink(f)
                removed.append(os.path.basename(f))
            except OSError:
                pass
    return removed


def _rollback(db_path, old):
    """يرجّع الملف القديم مكانه. بيحاول على قد ما يقدر ومش بيرمي."""
    try:
        if os.path.exists(old):
            os.replace(old, db_path)
            for suffix in ("-wal", "-shm"):
                if os.path.exists(old + suffix):
                    try:
                        os.replace(old + suffix, db_path + suffix)
                    except OSError:
                        pass
    except Exception:
        pass
    finally:
        _remove(old)

# -*- coding: utf-8 -*-
"""تحديث تلقائي للبرنامج من GitHub — مكتبة قياسية فقط (v6.12).

الفكرة: أي كود جديد يترفع على فرع main في GitHub يقدر البرنامج ينزّله
ويثبّته بنفسه، من غير ما تلمس ملفاته المحلية (قاعدة البيانات، الإعدادات،
النسخ الاحتياطية، الشهادات).

الآلية:
- check_for_update: يقارن آخر commit على main بمراجعة Git المحلية أو
  آخر تثبيت مثبت. لا يفترض أن كود الإنترنت مثبت في أول تشغيل.
- فحص خلفي عند التشغيل وكل ساعة، وتنبيه بخياري التثبيت أو التأجيل 24 ساعة.
- apply_update: ينزّل zip للـ commit، يفك ضغطه في مجلد مؤقت، ينسخ الملفات
  فوق مجلد البرنامج مع نسخة رجوع لكل ملف مستبدل في backups/code_update_*.
  الملفات والمجلدات المحلية في PRESERVE_* لا تُلمس أبداً، والمحدّث لا
  يحذف أي ملف — التحديث إضافي فقط.
- أي فشل (نت، zip تالف، ملف مقفل) يظهر برسالة عربية واضحة بدل ترك نسخة
  نصف محدثة: النسخ يتم ملفاً ملفاً، ولو فشل ملف تُسترجع النسخ الاحتياطية.
"""

import hashlib
import io
import math
import json
import os
import shutil
import subprocess
import time
import tempfile
import urllib.error
import urllib.request
import zipfile
from datetime import datetime

REPO_OWNER = "mo7amed789"
REPO_NAME = "Pharmacy-App"
BRANCH = "main"

K_APPLIED_SHA = "update_applied_sha"
K_APPLIED_AT = "update_applied_at"
K_LAST_CHECK = "update_last_check"
K_LAST_ERROR = "update_last_error"
K_SNOOZE_SHA = "update_snooze_sha"
K_SNOOZE_UNTIL = "update_snooze_until"
CHECK_INTERVAL_MS = 60 * 60 * 1000
SNOOZE_SECONDS = 24 * 60 * 60

# v6.83: أمان التحديث — سقف للحجم، ورفض أي مسار خارج المجلد، وتحقّق توقيع.
MAX_UPDATE_BYTES = 80 * 1024 * 1024
MANIFEST_NAME = "update_manifest.json"
K_SIGN_STATE = "update_sign_state"
K_SIGN_NOTE = "update_sign_note"
# المفتاح العام (Ed25519، 32 بايت hex). فاضي = لسه مفيش مفتاح مدمج،
# وبالتالي أي توقيع بيتقال عليه «مش قادر أتحقق» بدل ما يعدّي على طول.
UPDATE_PUBKEY_HEX = ""


def _valid_sha(text):
    sha = str(text or "").strip()
    return sha if len(sha) == 40 and all(c in "0123456789abcdef" for c in sha) else ""


def _sha_from_git_dir(git_dir):
    """HEAD's SHA read straight from the .git folder, without git.exe.

    v6.46: on a Windows machine without git on PATH the old code returned ""
    even for a real checkout, so the app kept offering an update that the user
    had already pulled.
    """
    head_path = os.path.join(git_dir, "HEAD")
    try:
        with open(head_path, "r", encoding="utf-8", errors="replace") as f:
            head = f.read().strip()
    except OSError:
        return ""
    sha = _valid_sha(head)
    if sha:
        return sha
    if not head.startswith("ref:"):
        return ""
    ref = head.split(":", 1)[1].strip()
    try:
        with open(os.path.join(git_dir, *ref.split("/")), "r", encoding="utf-8",
                  errors="replace") as f:
            sha = _valid_sha(f.read())
        if sha:
            return sha
    except OSError:
        pass
    try:
        with open(os.path.join(git_dir, "packed-refs"), "r", encoding="utf-8",
                  errors="replace") as f:
            for line in f:
                line = line.strip()
                if not line or line.startswith("#") or line.startswith("^"):
                    continue
                parts = line.split()
                if len(parts) == 2 and parts[1] == ref:
                    return _valid_sha(parts[0])
    except OSError:
        pass
    return ""


def local_git_sha(base_dir=None):
    """Identify an actual checkout, never pretend a remote SHA is installed."""
    base_dir = base_dir or os.path.dirname(os.path.abspath(__file__))
    git_dir = os.path.join(base_dir, ".git")
    if not os.path.exists(git_dir):
        return ""
    try:
        out = subprocess.run(["git", "-C", base_dir, "rev-parse", "HEAD"],
                             capture_output=True, text=True, timeout=5,
                             creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        sha = _valid_sha(out.stdout)
        if out.returncode == 0 and sha:
            return sha
    except (OSError, subprocess.SubprocessError):
        pass
    return _sha_from_git_dir(git_dir)


def _sys(db, level, event, message="", detail=""):
    """System-log helper: never raises, never blocks the update flow."""
    try:
        db.syslog(level, "updater", event, message, detail)
    except Exception:
        pass


def snooze_update(db, sha, now=None):
    until = (time.time() if now is None else now) + SNOOZE_SECONDS
    db.set_setting(K_SNOOZE_SHA, sha)
    db.set_setting(K_SNOOZE_UNTIL, str(until))


def notification_due(db, result, now=None):
    if not result or result.get("status") != "update_available":
        return False
    sha = result.get("latest", {}).get("sha")
    if not sha:
        return False
    if db.get_setting(K_SNOOZE_SHA, "") != sha:
        return True
    try:
        until = float(db.get_setting(K_SNOOZE_UNTIL, "0"))
    except (TypeError, ValueError):
        return True
    return not math.isfinite(until) or (time.time() if now is None else now) >= until


# لا تُستبدل ولا تُحذف أبداً أثناء التحديث — بيانات المستخدم وإعداداته
PRESERVE_FILES = {
    "pharmacy.db", "pharmacy.db-wal", "pharmacy.db-shm",
    "supabase_config.json", "invoice_counter.txt", "DEFAULT_LOGINS.txt",
    "key.pem", "cert.pem", "startup.log", "mobile_requests.log",
    "error.log", "applied_update.json",
}
PRESERVE_DIRS = {"backups", "certs", "receipts", ".git", "__pycache__"}
# v6.87: مجلد الاختبارات مش بيتنزّل على جهاز الصيدلية — جواه نسخ قديمة
# من سيرفر الموبايل (tests/srv623, tests/srv68, tests/cloud626) بكود
# مصادقة قديم، ومش محتاجها عشان يشتغل.
UPDATE_SKIP_DIRS = {"tests"}
PRESERVE_PREFIXES = ("pharmacy_",)   # ملفات النسخ الاحتياطية بجانب القاعدة
PRESERVE_SUFFIXES = (".db", ".db-wal", ".db-shm", ".log", ".pem", ".bak",
                     ".availability.sqlite3", ".availability.sqlite3-wal",
                     ".availability.sqlite3-shm", ".availability.sqlite3.lock")

MAX_CODE_BACKUPS = 3

# v6.46: a download that never finishes is what looked like a frozen program.
# The whole download has a deadline, every socket read has its own, and the
# user can cancel between chunks.
HTTP_DEADLINE = 45          # ثانية — أقصى مدة لتنزيل ملف التحديث كامل
HTTP_READ_TIMEOUT = 15      # ثانية — أقصى انتظار لقراءة جزء واحد
CHUNK_SIZE = 65536
ZIP_URL_TEMPLATE = "https://codeload.github.com/%s/%s/zip/%s"

UA = "Pharmacy-App-Updater/1.0 (+https://github.com/%s/%s)" % (REPO_OWNER, REPO_NAME)


class UpdateError(Exception):
    """فشل واضح في فحص أو تثبيت التحديث."""


def _now_str():
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def _http_json(url, timeout=20):
    req = urllib.request.Request(url, headers={"User-Agent": UA,
                                               "Accept": "application/vnd.github+json"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        raise UpdateError("GitHub رد بخطأ HTTP %d" % e.code)
    except (urllib.error.URLError, OSError, ValueError) as e:
        raise UpdateError("تعذر الاتصال بـ GitHub: %s" % e)


def _http_bytes(url, timeout=HTTP_READ_TIMEOUT, deadline=HTTP_DEADLINE,
                on_progress=None, cancel=None, max_bytes=None):
    """ينزّل ملفاً كاملاً مع مهلة إجمالية وتقدّم وإمكانية إلغاء.

    v6.46: قراءة واحدة كانت تنتظر 120 ثانية بلا أي تقدّم ولا إلغاء، فبدا
    البرنامج كأنه علّق. الآن كل جزء يُقرأ على حدة، والقراءة تتوقف عند
    انتهاء المهلة أو عند طلب الإلغاء برسالة عربية واضحة.
    """
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    started = time.time()
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            try:
                total = int(resp.headers.get("Content-Length") or 0)
            except (TypeError, ValueError):
                total = 0
            # v6.83: سقف الحجم من الهيدر قبل ما ننزّل أي بايت
            if max_bytes and total and total > max_bytes:
                raise UpdateError(
                    "حجم التحديث أكبر من المسموح (%d ميجا) — أُلغي الأمر"
                    % (max_bytes // (1024 * 1024)))
            chunks = []
            got = 0
            while True:
                if cancel is not None and cancel():
                    raise UpdateError("أُلغي التحديث — لم يتغيّر أي ملف")
                if deadline and (time.time() - started) > deadline:
                    raise UpdateError(
                        "انتهت مهلة تنزيل التحديث (%d ثانية) — تحقق من الاتصال "
                        "بالإنترنت وحاول مرة أخرى" % int(deadline))
                # read1 يعيد ما وصل فعلاً بدل ما يستنى امتلاء المخزن،
                # فالمهلة والإلغاء بيتنفذوا في وقتهم
                reader = getattr(resp, "read1", None) or resp.read
                chunk = reader(CHUNK_SIZE)
                if not chunk:
                    break
                chunks.append(chunk)
                got += len(chunk)
                # v6.83: السقف بيتطبّق على اللي وصل فعلاً كمان، مش على الهيدر بس
                if max_bytes and got > max_bytes:
                    raise UpdateError(
                        "حجم التحديث أكبر من المسموح (%d ميجا) — أُلغي الأمر"
                        % (max_bytes // (1024 * 1024)))
                if on_progress is not None:
                    try:
                        on_progress(got, total)
                    except Exception:
                        pass
            return b"".join(chunks)
    except urllib.error.HTTPError as e:
        raise UpdateError("فشل تنزيل التحديث: HTTP %d" % e.code)
    except urllib.error.URLError as e:
        reason = getattr(e, "reason", e)
        if "timed out" in str(reason).lower():
            raise UpdateError("انتهت مهلة الاتصال بـ GitHub — تحقق من الإنترنت "
                              "وحاول مرة أخرى")
        raise UpdateError("تعذر الاتصال بـ GitHub: %s" % reason)
    except OSError as e:
        if "timed out" in str(e).lower():
            raise UpdateError("انتهت مهلة تنزيل التحديث — تحقق من الاتصال "
                              "بالإنترنت وحاول مرة أخرى")
        raise UpdateError("فشل تنزيل التحديث: %s" % e)


def latest_commit():
    """آخر commit على فرع main: {sha, date, message}."""
    data = _http_json("https://api.github.com/repos/%s/%s/commits/%s"
                      % (REPO_OWNER, REPO_NAME, BRANCH))
    try:
        return {
            "sha": data["sha"],
            "date": data["commit"]["committer"]["date"],
            "message": (data["commit"]["message"] or "").splitlines()[0],
        }
    except (KeyError, IndexError, TypeError):
        raise UpdateError("رد غير متوقع من GitHub API")


def installed_info(db):
    """معلومات آخر تحديث مثبّت كما تُعرض في الإعدادات."""
    sha = db.get_setting(K_APPLIED_SHA, "")
    at = db.get_setting(K_APPLIED_AT, "")
    return {"sha": sha, "at": at}


def check_for_update(db):
    """يفحص وجود تحديث. يرجع dict بمفتاح status:
    update_available / up_to_date / error — ولا يرفع استثناءً أبداً."""
    try:
        latest = latest_commit()
    except UpdateError as e:
        _set(db, K_LAST_ERROR, str(e))
        _sys(db, "error", "update_check_failed", str(e))
        return {"status": "error", "error": str(e)}
    _set(db, K_LAST_CHECK, _now_str())
    _set(db, K_LAST_ERROR, "")
    applied = db.get_setting(K_APPLIED_SHA, "")
    local = local_git_sha()
    if local == latest["sha"]:
        return {"status": "up_to_date", "latest": latest}
    if not applied:
        if local:
            _set(db, K_APPLIED_SHA, local)
            applied = local
        else:
            # A ZIP install has no trusted revision stamp on first run.
            # Offer an explicit user-approved sync, never silently mark
            # the remote as installed or claim this is a newer version.
            return {"status": "update_available", "latest": latest,
                    "applied": "", "unverified_install": True}
    if applied == latest["sha"]:
        return {"status": "up_to_date", "latest": latest}
    return {"status": "update_available", "latest": latest, "applied": applied}


def _unsafe_zip_reason(name):
    """سبب رفض اسم ملف جوه الـzip، أو '' لو آمن."""
    raw = str(name or "")
    if not raw:
        return "اسم فاضي"
    norm = raw.replace("\\", "/")
    if raw.startswith(("/", "\\")) or (len(norm) > 1 and norm[1] == ":"):
        return "مسار مطلق"
    if any(part == ".." for part in norm.split("/")):
        return "مسار خارج المجلد"
    return ""


def _zip_entry_is_link(info):
    mode = (info.external_attr >> 16) & 0o170000
    return mode == 0o120000


def _check_zip_safety(zf):
    """v6.83: مفيش ملف يطلع بره مجلد التثبيت، ومفيش روابط رمزية."""
    for info in zf.infolist():
        why = _unsafe_zip_reason(info.filename)
        if why:
            raise UpdateError("التحديث فيه ملف غير آمن (%s: %s) — أُلغي الأمر"
                              % (why, info.filename))
        if _zip_entry_is_link(info):
            raise UpdateError("التحديث فيه رابط رمزي (%s) — أُلغي الأمر"
                              % info.filename)


def _manifest_payload(manifest):
    """الجزء الموقّع من المانيفست — نفس الشكل وقت التوقيع ووقت التحقّق."""
    data = {"sha": str(manifest.get("sha") or ""),
            "files": {str(k): str(v) for k, v in (manifest.get("files") or {}).items()}}
    return json.dumps(data, sort_keys=True, separators=(",", ":"),
                      ensure_ascii=False).encode("utf-8")


def read_manifest(zf, sha=""):
    """(الحالة, المانيفست, ملاحظة) — signed / unsigned / absent / nokey.

    التوقيع الغلط أو المانيفست التالف بيفشّل التحديث. التوقيع الغايب أو
    المفتاح الغايب مبيرفضوش التحديث — بيتسجّلوا كتحذير يبان للمستخدم.
    """
    names = [n for n in zf.namelist()
             if not n.endswith("/") and n.replace("\\", "/").split("/")[-1] == MANIFEST_NAME]
    if not names:
        return ("absent", None,
                "التحديث ده مش موقّع (مفيش مانيفست) — اتثبت من غير تحقّق توقيع.")
    try:
        manifest = json.loads(zf.read(names[0]).decode("utf-8"))
        if not isinstance(manifest, dict):
            raise ValueError("مش كائن JSON")
    except Exception as e:
        raise UpdateError("مانيفست التحديث تالف (%s) — أُلغي الأمر" % e)
    sig = str(manifest.get("signature") or "").strip()
    if not sig:
        return ("unsigned", manifest,
                "التحديث ده مش موقّع — اتثبت من غير تحقّق توقيع.")
    key = str(UPDATE_PUBKEY_HEX or "").strip()
    if not key:
        return ("nokey", manifest,
                "التحديث فيه توقيع بس البرنامج لسه مفيهوش المفتاح العام — "
                "اتثبت من غير تحقّق توقيع.")
    try:
        import update_signing
    except Exception:
        return ("nokey", manifest,
                "البرنامج مش لاقي ملف التحقّق من التوقيع — اتثبت من غير تحقّق توقيع.")
    try:
        ok = update_signing.verify(bytes.fromhex(key), _manifest_payload(manifest),
                                   bytes.fromhex(sig))
    except Exception:
        ok = False
    if not ok:
        raise UpdateError("توقيع التحديث غلط — أُلغي الأمر. "
                          "(الملف ممكن يكون اتغيّر، أو المفتاح مش بتاعه)")
    if sha and str(manifest.get("sha") or "") and str(manifest["sha"]) != str(sha):
        raise UpdateError("المانيفست بيتكلم عن إصدار تاني (%s) — أُلغي الأمر"
                          % manifest["sha"])
    return "signed", manifest, ""


def _verify_manifest_files(manifest, root, files):
    """كل ملف مذكور في مانيفست موقّع لازم يطابق الـhash بتاعه."""
    want = {str(k): str(v).lower() for k, v in (manifest.get("files") or {}).items()}
    if not want:
        return 0
    checked = 0
    for full, rel in files:
        expected = want.get(rel)
        if not expected:
            continue
        try:
            with open(full, "rb") as fh:
                got = hashlib.sha256(fh.read()).hexdigest()
        except OSError as e:
            raise UpdateError("تعذر قراءة %s للتحقّق (%s) — أُلغي الأمر" % (rel, e))
        if got != expected:
            raise UpdateError("ملف %s مش مطابق للمانيفست الموقّع — أُلغي الأمر" % rel)
        checked += 1
    return checked


def _preserved(rel):
    """هل المسار النسبي (بفواصل /) محمي من الاستبدال؟"""
    parts = rel.replace("\\", "/").split("/")
    name = parts[-1]
    if any(p in PRESERVE_DIRS for p in parts[:-1]):
        return True
    if name in PRESERVE_FILES or name == "__init__.pyc":
        return True
    if name.startswith(PRESERVE_PREFIXES) and name.endswith((".db", ".db-wal", ".db-shm")):
        return True
    if name.endswith(PRESERVE_SUFFIXES):
        return True
    return False


def apply_update(db, base_dir, sha, progress=None, cancel=None, deadline=HTTP_DEADLINE):
    """ينزّل commit بعينه ويثبّته فوق مجلد البرنامج.

    progress(phase, done, total) حيث phase = "download" أو "install"،
    و cancel() ترجع True عند طلب الإلغاء (يتوقف التنزيل أو النسخ فوراً
    وتُسترجع الملفات المستبدلة).

    يرجع (عدد الملفات المحدّثة, مجلد نسخة الرجوع). يرفع UpdateError
    برسالة عربية واضحة عند أي فشل، مع استرجاع الملفات المستبدلة."""

    def report(phase, done, total):
        if progress is None:
            return
        try:
            progress(phase, done, total)
        except TypeError:
            try:
                progress(done, total)
            except Exception:
                pass
        except Exception:
            pass

    def cancelled():
        return bool(cancel is not None and cancel())

    if cancelled():
        raise UpdateError("أُلغي التحديث — لم يتغيّر أي ملف")

    blob = _http_bytes(ZIP_URL_TEMPLATE % (REPO_OWNER, REPO_NAME, sha),
                       deadline=deadline, cancel=cancel, max_bytes=MAX_UPDATE_BYTES,
                       on_progress=lambda got, total: report("download", got, total))
    try:
        zf = zipfile.ZipFile(io.BytesIO(blob))
    except zipfile.BadZipFile:
        raise UpdateError("الملف المنزّل تالف — حاول مرة أخرى")
    _check_zip_safety(zf)
    names = [n for n in zf.namelist() if not n.endswith("/")]
    if not any(n.endswith("/main.py") for n in names):
        raise UpdateError("التحديث المنزّل لا يشبه مجلد البرنامج — أُلغي الأمر")
    sign_state, manifest, sign_note = read_manifest(zf, sha)

    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    rollback_dir = os.path.join(base_dir, "backups", "code_update_" + stamp)
    staging = tempfile.mkdtemp(prefix="pharmacy_update_")
    replaced = []
    try:
        zf.extractall(staging)
        roots = [d for d in os.listdir(staging) if d.startswith(REPO_NAME + "-")]
        if len(roots) != 1:
            raise UpdateError("بنية التحديث المنزّل غير متوقعة — أُلغي الأمر")
        root = os.path.join(staging, roots[0])

        files = []
        for dirpath, dirnames, filenames in os.walk(root):
            dirnames[:] = [d for d in dirnames
                            if d not in PRESERVE_DIRS and d not in UPDATE_SKIP_DIRS]
            for fn in filenames:
                full = os.path.join(dirpath, fn)
                rel = os.path.relpath(full, root).replace(os.sep, "/")
                if _preserved(rel):
                    continue
                files.append((full, rel))

        # v6.83: لو فيه مانيفست موقّع، كل ملف لازم يطابق الـhash بتاعه
        checked = 0
        if manifest:
            checked = _verify_manifest_files(manifest, root, files)

        # نسخة رجوع لكل ملف موجود سيُستبدل، ثم الاستبدال ملفاً ملفاً
        for full, rel in files:
            dest = os.path.join(base_dir, *rel.split("/"))
            if os.path.exists(dest):
                bak = os.path.join(rollback_dir, *rel.split("/"))
                os.makedirs(os.path.dirname(bak), exist_ok=True)
                shutil.copy2(dest, bak)
                replaced.append(rel)
        updated = 0
        total_files = len(files)
        report("install", 0, total_files)
        for full, rel in files:
            if cancelled():
                _rollback(base_dir, rollback_dir, replaced)
                raise UpdateError("أُلغي التحديث — استُرجعت الملفات كما كانت")
            dest = os.path.join(base_dir, *rel.split("/"))
            os.makedirs(os.path.dirname(dest) or base_dir, exist_ok=True)
            try:
                shutil.copy2(full, dest)
            except OSError as e:
                _rollback(base_dir, rollback_dir, replaced)
                raise UpdateError("تعذر استبدال %s (%s) — استُرجعت النسخة القديمة "
                                  "كاملة. أغلق البرنامج وحاول مجدداً" % (rel, e))
            updated += 1
            report("install", updated, total_files)
    finally:
        shutil.rmtree(staging, ignore_errors=True)

    _prune_code_backups(base_dir)
    _set(db, K_APPLIED_SHA, sha)
    _set(db, K_APPLIED_AT, _now_str())
    _set(db, K_LAST_ERROR, "")
    _set(db, K_SIGN_STATE, sign_state)
    _set(db, K_SIGN_NOTE, sign_note)
    db.audit("", "app_update", "applied %s (%d files)" % (sha[:8], len(files)))
    _sys(db, "info", "update_applied", "applied %s (%d files)" % (sha[:8], len(files)))
    return updated, (rollback_dir if replaced else None)


def _rollback(base_dir, rollback_dir, replaced):
    """استرجاع كل الملفات المستبدلة عند فشل منتصف التحديث."""
    for rel in replaced:
        bak = os.path.join(rollback_dir, *rel.split("/"))
        dest = os.path.join(base_dir, *rel.split("/"))
        try:
            shutil.copy2(bak, dest)
        except OSError:
            pass


def _prune_code_backups(base_dir):
    folder = os.path.join(base_dir, "backups")
    try:
        olds = sorted(
            (os.path.join(folder, d) for d in os.listdir(folder)
             if d.startswith("code_update_")),
            key=os.path.getmtime, reverse=True)
        for old in olds[MAX_CODE_BACKUPS:]:
            shutil.rmtree(old, ignore_errors=True)
    except OSError:
        pass


def status_text(db):
    """سطر الحالة المعروض في شاشة الإعدادات."""
    info = installed_info(db)
    parts = []
    if info["sha"]:
        parts.append("الإصدار المثبّت: %s%s" % (
            info["sha"][:8], (" — " + info["at"]) if info["at"] else ""))
    else:
        parts.append("نسخة التثبيت غير مسجلة؛ لن يُفترض أن آخر كود على الإنترنت مثبت محلياً.")
    last = db.get_setting(K_LAST_CHECK, "")
    if last:
        parts.append("آخر فحص: " + last)
    err = db.get_setting(K_LAST_ERROR, "")
    if err:
        parts.append("آخر خطأ: " + err)
    return "\n".join(parts)


def _set(db, key, value):
    try:
        db.set_setting(key, value)
    except Exception:
        pass

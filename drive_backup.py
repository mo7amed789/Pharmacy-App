# -*- coding: utf-8 -*-
"""v7.37: رفع النسخة الاحتياطية المشفّرة على Google Drive — اختياري لكل صيدلية.

مطفي افتراضياً. مفيش أي اتصال بالنت ولا رفع قبل ما المالك يفعّله من
الإعدادات ويربط حساب Google. Standard library only.

القواعد:
  * ربط الحساب: OAuth «installed app» مع PKCE (S256) وعنوان رجوع على
    127.0.0.1، ونطاق drive.file بس (البرنامج يشوف الملفات اللي هو عملها فقط).
  * client ID وclient secret بتوع كل تركيب بيتحطوا من الإعدادات. الـsecret
    والـrefresh token محميين بـDPAPI (نفس طريقة كلمة سر النسخة)، من غير أي
    حفظ نصي، ومبيتكتبوش في أي سجل.
  * بيترفع الملف المشفّر اللي secure_backup عمله بس. لو مفيش كلمة سر للنسخة
    أو الملف مش مشفّر (مفيش الهيدر بتاعنا) بنرفض.
  * الاحتفاظ بالأيام بيتكرر على Drive: بنحذف بس ملفات النسخ اللي البرنامج
    رفعها (اسم بادئته pharmacy-secure- + علامة appProperties بتاعتنا)،
    وبنسيب آخر نسخة دايماً.
  * الرفع بيشتغل في thread لوحده (مش على الشاشة)، مع إعادة محاولة بتأخير
    متزايد، ورسايل فشل بالعربي بسيط.
  * الشبكة بتعدّي من transport واحد قابل للاستبدال، فالاختبارات مبتتصلش
    بالنت أبداً.
"""
import base64
import hashlib
import json
import os
import re
import secrets
import ssl
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timedelta
from http.server import BaseHTTPRequestHandler, HTTPServer

import secure_backup as sb

AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"
TOKEN_URL = "https://oauth2.googleapis.com/token"
REVOKE_URL = "https://oauth2.googleapis.com/revoke"
FILES_URL = "https://www.googleapis.com/drive/v3/files"
UPLOAD_URL = "https://www.googleapis.com/upload/drive/v3/files"
SCOPE = "https://www.googleapis.com/auth/drive.file"
FOLDER_NAME = "Pharmacy App Backups"
APP_PROP = {"pharmacyApp": "secure-backup"}
CHUNK = 8 * 1024 * 1024            # مضاعف 256 KiB كما Drive بيطلب
CRED_NAME = "drive.cred"
DPAPI_ENTROPY = b"PharmacyApp/drive-backup/v1"

K_ENABLED = "drive_backup_enabled"
K_CLIENT_ID = "drive_client_id"
K_FOLDER_ID = "drive_folder_id"
K_LAST = "drive_backup_last"
K_LAST_NAME = "drive_backup_last_name"
K_ERROR = "drive_backup_error"

_ALLOW_PLAIN = False                # الاختبارات على غير ويندوز بس بتفتحه
RETRY_DELAYS = (30, 120)           # ثواني بين المحاولات (3 محاولات)


class DriveError(Exception):
    """رسالة عربية بسيطة تتعرض للمالك. kind: auth/config/network/quota/refused/other."""

    def __init__(self, msg, kind="other"):
        super().__init__(msg)
        self.kind = kind


# ------------------------------------------------------------------ transport
class Resp:
    def __init__(self, status, headers=None, body=b""):
        self.status, self.headers, self.body = status, headers or {}, body or b""

    def json(self):
        try:
            return json.loads(self.body.decode("utf-8") or "{}")
        except ValueError:
            return {}


class UrlTransport:
    """الشبكة الحقيقية: HTTPS بشهادة متحقَّق منها. مبتتخلقش غير وقت الاستخدام."""

    def request(self, method, url, headers=None, data=None, timeout=60):
        if not url.startswith("https://"):
            raise DriveError("الاتصال لازم يكون مشفّر (HTTPS)", "config")
        req = urllib.request.Request(url, data=data, method=method, headers=headers or {})
        ctx = ssl.create_default_context()
        try:
            with urllib.request.urlopen(req, timeout=timeout, context=ctx) as r:
                return Resp(r.status, {k.lower(): v for k, v in r.headers.items()}, r.read())
        except urllib.error.HTTPError as e:
            return Resp(e.code, {k.lower(): v for k, v in (e.headers or {}).items()}, e.read() or b"")
        except (urllib.error.URLError, ssl.SSLError, OSError, TimeoutError) as e:
            raise DriveError("مفيش اتصال بالإنترنت دلوقتي — هنعيد المحاولة تلقائياً", "network")


_transport = None


def set_transport(t):
    """للاختبارات: استبدال الشبكة. None يرجّع الحقيقية."""
    global _transport
    _transport = t


def transport():
    return _transport or UrlTransport()


# ------------------------------------------------------------ secret storage
def cred_path(base):
    return os.path.join(base, CRED_NAME)


def _load_cred(base):
    try:
        with open(cred_path(base), "rb") as f:
            payload = f.read()
        if payload.startswith(b"DPAPI\n"):
            raw = sb._dpapi(payload[6:], False, DPAPI_ENTROPY)
        elif payload.startswith(b"PLAIN\n"):
            raw = payload[6:]
        else:
            return {}
        d = json.loads(raw.decode("utf-8"))
        return d if isinstance(d, dict) else {}
    except Exception:
        return {}


def _save_cred(base, d, allow_plain_fallback=False):
    raw = json.dumps(d).encode("utf-8")
    try:
        payload = b"DPAPI\n" + sb._dpapi(raw, True, DPAPI_ENTROPY)
    except Exception as e:
        if not allow_plain_fallback:
            raise DriveError("مش هنحفظ بيانات الربط كنص عادي — حماية ويندوز (DPAPI) فشلت.", "config")
        payload = b"PLAIN\n" + raw     # اختبارات على غير ويندوز بس
    path = cred_path(base)
    tmp = path + ".tmp"
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "wb") as f:
        f.write(payload)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, path)
    try:
        os.chmod(path, 0o600)
    except Exception:
        pass


def set_client(db, base, client_id, client_secret, allow_plain_fallback=False):
    """بيانات الربط الخاصة بالتركيب ده: الـID في الإعدادات، والـsecret مشفّر."""
    client_id, client_secret = (client_id or "").strip(), (client_secret or "").strip()
    if not client_id or not client_secret:
        raise DriveError("لازم تكتب الـClient ID والـClient secret الاتنين", "config")
    cred = _load_cred(base)
    cred["client_secret"] = client_secret
    _save_cred(base, cred, allow_plain_fallback)
    db.set_setting(K_CLIENT_ID, client_id)


def has_client(db, base):
    return bool((db.get_setting(K_CLIENT_ID, "") or "").strip()) and bool(_load_cred(base).get("client_secret"))


def is_connected(base):
    return bool(_load_cred(base).get("refresh_token"))


def is_enabled(db):
    return db.get_setting(K_ENABLED, "0") == "1"


def set_enabled(db, on):
    db.set_setting(K_ENABLED, "1" if on else "0")


# --------------------------------------------------------------------- OAuth
def _pkce():
    verifier = base64.urlsafe_b64encode(secrets.token_bytes(48)).decode("ascii").rstrip("=")
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode("ascii")).digest()).decode("ascii").rstrip("=")
    return verifier, challenge


def build_auth_url(client_id, redirect_uri, state, challenge):
    q = {"client_id": client_id, "redirect_uri": redirect_uri, "response_type": "code", "scope": SCOPE,
         "state": state, "code_challenge": challenge, "code_challenge_method": "S256",
         "access_type": "offline", "prompt": "consent"}
    return AUTH_URL + "?" + urllib.parse.urlencode(q)


def _oauth_error(resp):
    err = (resp.json().get("error") or "")
    if err == "invalid_grant":
        return DriveError("ربط Google انتهى أو اتلغى — اضغط «اربط حساب Google» تاني.", "auth")
    if err in ("invalid_client", "unauthorized_client"):
        return DriveError("الـClient ID أو الـsecret مش مظبوطين — راجعهم من «بيانات الربط».", "config")
    return DriveError("Google رفض الربط (%s). جرّب تاني." % (err or resp.status), "auth")


def exchange_code(db, base, code, verifier, redirect_uri, http=None):
    http = http or transport()
    cred = _load_cred(base)
    body = urllib.parse.urlencode({
        "code": code, "client_id": db.get_setting(K_CLIENT_ID, ""), "client_secret": cred.get("client_secret", ""),
        "redirect_uri": redirect_uri, "grant_type": "authorization_code", "code_verifier": verifier}).encode()
    r = http.request("POST", TOKEN_URL, {"Content-Type": "application/x-www-form-urlencoded"}, body)
    if r.status != 200:
        raise _oauth_error(r)
    rt = r.json().get("refresh_token")
    if not rt:
        raise DriveError("Google مرجّعش إذن دائم — اضغط «اربط حساب Google» تاني ووافق على كل الطلبات.", "auth")
    cred["refresh_token"] = rt
    _save_cred(base, cred, allow_plain_fallback=_ALLOW_PLAIN)
    return True


class _Catcher(BaseHTTPRequestHandler):
    result = {}

    def do_GET(self):
        q = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query)
        type(self).result = {k: v[0] for k, v in q.items()}
        ok = "code" in q
        page = ("<html dir='rtl'><meta charset='utf-8'><body style='font-family:sans-serif'>"
                "<h3>%s</h3></body></html>" % ("تم الربط. ارجع لبرنامج الصيدلية." if ok else "لم يتم الربط. ارجع للبرنامج وجرّب تاني."))
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.end_headers()
        self.wfile.write(page.encode("utf-8"))

    def log_message(self, *a):
        pass


def connect(db, base, open_browser=None, http=None, timeout=180):
    """يفتح متصفح المالك لموافقة Google، ويستنى الرد على 127.0.0.1، ويحفظ الإذن.
    بيشتغل في thread (بيستنى المستخدم). يرفع DriveError برسالة عربية."""
    if not has_client(db, base):
        raise DriveError("اكتب «بيانات الربط» (Client ID وSecret) الأول", "config")
    open_browser = open_browser or __import__("webbrowser").open
    verifier, challenge = _pkce()
    state = secrets.token_urlsafe(24)
    handler = type("H", (_Catcher,), {"result": {}})
    srv = HTTPServer(("127.0.0.1", 0), handler)
    srv.timeout = timeout
    redirect = "http://127.0.0.1:%d" % srv.server_address[1]
    try:
        url = build_auth_url(db.get_setting(K_CLIENT_ID, ""), redirect, state, challenge)
        open_browser(url)
        srv.handle_request()
    finally:
        srv.server_close()
    res = handler.result
    if not res:
        raise DriveError("الربط اتأخر ومحصلش — جرّب تاني.", "auth")
    if res.get("state") != state:
        raise DriveError("رد Google مش مطابق للطلب، اتلغى الربط لأمانك.", "auth")
    if "code" not in res:
        raise DriveError("الربط اتلغى من جهة Google.", "auth")
    exchange_code(db, base, res["code"], verifier, redirect, http)
    return True


def disconnect(db, base, http=None):
    """يفصل الحساب: يلغي الإذن عند Google (best effort) ويمسح الإذن المحلي ويوقف الرفع."""
    cred = _load_cred(base)
    rt = cred.get("refresh_token")
    if rt:
        try:
            (http or transport()).request("POST", REVOKE_URL, {"Content-Type": "application/x-www-form-urlencoded"},
                                          urllib.parse.urlencode({"token": rt}).encode())
        except Exception:
            pass
    cred.pop("refresh_token", None)
    try:
        if cred.get("client_secret"):
            _save_cred(base, cred, allow_plain_fallback=_ALLOW_PLAIN)
        else:
            os.unlink(cred_path(base))
    except Exception:
        pass
    db.set_setting(K_FOLDER_ID, "")
    set_enabled(db, False)


def _access_token(db, base, http):
    cred = _load_cred(base)
    if not cred.get("refresh_token"):
        raise DriveError("حساب Google مش مربوط — اضغط «اربط حساب Google».", "auth")
    body = urllib.parse.urlencode({
        "client_id": db.get_setting(K_CLIENT_ID, ""), "client_secret": cred.get("client_secret", ""),
        "refresh_token": cred["refresh_token"], "grant_type": "refresh_token"}).encode()
    r = http.request("POST", TOKEN_URL, {"Content-Type": "application/x-www-form-urlencoded"}, body)
    if r.status != 200:
        if r.status >= 500 or r.status == 429:
            raise DriveError("Google مشغول دلوقتي — هنعيد المحاولة.", "network")
        raise _oauth_error(r)
    tok = r.json().get("access_token")
    if not tok:
        raise DriveError("Google مرجّعش إذن دخول — هنعيد المحاولة.", "network")
    return tok


# --------------------------------------------------------------------- Drive
def _api(http, tok, method, url, body=None, headers=None):
    h = {"Authorization": "Bearer " + tok}
    data = None
    if body is not None:
        h["Content-Type"] = "application/json; charset=UTF-8"
        data = json.dumps(body).encode("utf-8")
    h.update(headers or {})
    r = http.request(method, url, h, data)
    if r.status in (429, 500, 502, 503, 504):
        raise DriveError("Google مشغول دلوقتي — هنعيد المحاولة.", "network")
    if r.status == 401:
        raise DriveError("ربط Google انتهى — اضغط «اربط حساب Google» تاني.", "auth")
    if r.status == 403:
        reason = json.dumps(r.json()).lower()
        if "quota" in reason or "storage" in reason:
            raise DriveError("مساحة Google Drive ممتلئة — فضّي مساحة وهنعيد المحاولة.", "quota")
        if "ratelimit" in reason:
            raise DriveError("Google مشغول دلوقتي — هنعيد المحاولة.", "network")
        raise DriveError("Google مش مدّي البرنامج صلاحية الرفع — اربط الحساب تاني.", "auth")
    return r


def ensure_folder(db, http, tok):
    fid = (db.get_setting(K_FOLDER_ID, "") or "").strip()
    if fid:
        r = _api(http, tok, "GET", "%s/%s?fields=id,trashed" % (FILES_URL, urllib.parse.quote(fid)))
        if r.status == 200 and not r.json().get("trashed"):
            return fid
    r = _api(http, tok, "POST", FILES_URL + "?fields=id", {
        "name": FOLDER_NAME, "mimeType": "application/vnd.google-apps.folder", "appProperties": APP_PROP})
    if r.status not in (200, 201) or not r.json().get("id"):
        raise DriveError("مقدرناش نعمل فولدر النسخ على Drive (كود %s)." % r.status, "other")
    fid = r.json()["id"]
    db.set_setting(K_FOLDER_ID, fid)
    return fid


def _check_encrypted(db, base, path):
    """بنرفع الملف المشفّر بتاعنا بس، وبشرط إن كلمة سر النسخة محفوظة."""
    if not sb.have_passphrase(base):
        raise DriveError("مفيش كلمة سر للنسخة المشفّرة — سجّلها من الإعدادات الأول. مش هنرفع نسخة غير مشفّرة.", "refused")
    name = os.path.basename(path or "")
    if not (name.startswith(sb.PREFIX) and name.endswith(sb.SUFFIX)) or not os.path.isfile(path):
        raise DriveError("الملف ده مش نسخة مشفّرة من البرنامج، فمش هنرفعه.", "refused")
    with open(path, "rb") as f:
        head = f.read(len(sb.MAGIC_V2))
    if not (head.startswith(sb.MAGIC_V2) or head.startswith(sb.MAGIC)):
        raise DriveError("الملف مش مشفّر بالطريقة بتاعتنا، فمش هنرفعه.", "refused")


def _upload(http, tok, folder_id, path):
    name = os.path.basename(path)
    size = os.path.getsize(path)
    meta = {"name": name, "parents": [folder_id], "appProperties": APP_PROP}
    r = _api(http, tok, "POST", UPLOAD_URL + "?uploadType=resumable&fields=id,name", meta,
             {"X-Upload-Content-Type": "application/octet-stream", "X-Upload-Content-Length": str(size)})
    loc = r.headers.get("location")
    if r.status != 200 or not loc:
        raise DriveError("Drive مرضيش يبدأ الرفع (كود %s)." % r.status, "other")
    sent = 0
    with open(path, "rb") as f:
        while True:
            chunk = f.read(CHUNK)
            if not chunk and sent:
                break
            end = sent + len(chunk) - 1
            rng = "bytes %d-%d/%d" % (sent, end, size) if chunk else "bytes */%d" % size
            r = http.request("PUT", loc, {"Authorization": "Bearer " + tok, "Content-Range": rng,
                                          "Content-Type": "application/octet-stream"}, chunk)
            if r.status in (200, 201):
                return r.json().get("id", "")
            if r.status == 308:
                got = re.search(r"bytes=0-(\d+)", r.headers.get("range", ""))
                sent = int(got.group(1)) + 1 if got else sent + len(chunk)
                if sent >= size:
                    break
                f.seek(sent)
                continue
            if r.status in (429, 500, 502, 503, 504):
                raise DriveError("Google مشغول دلوقتي — هنعيد المحاولة.", "network")
            raise DriveError("الرفع فشل (كود %s)." % r.status, "other")
    raise DriveError("الرفع ماكملش — هنعيد المحاولة.", "network")


def _our_files(http, tok, folder_id):
    q = "'%s' in parents and trashed=false and appProperties has { key='pharmacyApp' and value='secure-backup' }" % folder_id
    out, page = [], ""
    while True:
        url = "%s?q=%s&fields=nextPageToken,files(id,name)&pageSize=100%s" % (
            FILES_URL, urllib.parse.quote(q), ("&pageToken=" + urllib.parse.quote(page)) if page else "")
        r = _api(http, tok, "GET", url)
        if r.status != 200:
            raise DriveError("مقدرناش نقرا قايمة النسخ على Drive (كود %s)." % r.status, "other")
        j = r.json()
        out += j.get("files", [])
        page = j.get("nextPageToken") or ""
        if not page:
            return out


def prune_remote(http, tok, folder_id, keep_days, now=None, keep_id=None):
    """يحذف من Drive نسخنا الأقدم من keep_days بس (ملفاتنا: بادئة + علامة). آخر نسخة بتفضل دايماً."""
    keep_days = max(1, int(keep_days or sb.DEFAULT_KEEP_DAYS))
    cutoff = (now or datetime.now()) - timedelta(days=keep_days)
    mine = []
    for f in _our_files(http, tok, folder_id):
        n = f.get("name", "")
        if not (n.startswith(sb.PREFIX) and n.endswith(sb.SUFFIX)):
            continue
        try:
            when = datetime.strptime(n[len(sb.PREFIX):-len(sb.SUFFIX)], "%Y%m%d_%H%M%S")
        except ValueError:
            continue
        mine.append((when, f["id"], n))
    mine.sort()
    removed = []
    newest = mine[-1][1] if mine else None
    for when, fid, n in mine:
        if when >= cutoff or fid in (newest, keep_id):
            continue
        r = _api(http, tok, "DELETE", "%s/%s" % (FILES_URL, urllib.parse.quote(fid)))
        if r.status in (200, 204):
            removed.append(n)
    return removed


# ----------------------------------------------------------------- the job
def upload_now(db, base, path, http=None, sleep=time.sleep, now=None):
    """يرفع نسخة واحدة + يطبّق الاحتفاظ. 3 محاولات بتأخير متزايد على أخطاء الشبكة.
    بيرجع dict {ok, msg, name, removed}. مبيرفعش لو مش مفعّل أو مش مربوط."""
    res = {"ok": False, "msg": "", "name": "", "removed": []}
    if not is_enabled(db):
        res["msg"] = "الرفع على Drive مش مفعّل"
        return res
    http = http or transport()
    attempt = 0
    while True:
        try:
            _check_encrypted(db, base, path)
            tok = _access_token(db, base, http)
            fid = ensure_folder(db, http, tok)
            new_id = _upload(http, tok, fid, path)
            try:
                keep = int(db.get_setting(sb.K_KEEP, sb.DEFAULT_KEEP_DAYS) or sb.DEFAULT_KEEP_DAYS)
                res["removed"] = prune_remote(http, tok, fid, keep, now, keep_id=new_id)
            except DriveError:
                pass      # الرفع نجح؛ التنظيف هيتعاد في النسخة الجاية
            res.update(ok=True, name=os.path.basename(path), msg="اترفعت النسخة على Drive")
            break
        except DriveError as e:
            if e.kind == "network" and attempt < len(RETRY_DELAYS):
                sleep(RETRY_DELAYS[attempt])
                attempt += 1
                continue
            res["msg"] = str(e)
            break
        except Exception as e:           # أي حاجة غير متوقعة: رسالة بسيطة، مفيش تفاصيل تقنية
            res["msg"] = "حصلت مشكلة غير متوقعة في الرفع على Drive."
            break
    stamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    if res["ok"]:
        db.set_setting(K_LAST, stamp)
        db.set_setting(K_LAST_NAME, res["name"])
        db.set_setting(K_ERROR, "")
        try:
            db.audit("", "drive_backup", res["name"])
            db.syslog("info", "backup", "drive_backup_ok", res["name"])
        except Exception:
            pass
    else:
        db.set_setting(K_ERROR, res["msg"][:300])
        try:
            db.audit("", "drive_backup_failed", res["msg"][:300])
            db.syslog("error", "backup", "drive_backup_failed", res["msg"][:300])
        except Exception:
            pass
    return res


def after_backup(db, base, backup_result, http=None, sleep=time.sleep):
    """بتتنادى بعد كل نسخة مشفّرة ناجحة. لو الرفع مش مفعّل: مبتعملش أي حاجة ومفيش اتصال.
    لو مفعّل: بتبدأ thread خلفي (مش بتعطّل الشاشة) وبترجّعه."""
    try:
        if not (backup_result or {}).get("ok") or not is_enabled(db):
            return None
        path = backup_result.get("path") or ""
        # اتصال قاعدة البيانات الأصلي اتعمل على الـ main thread، وsqlite بيرفض استخدامه
        # من thread تاني — فالـ thread الخلفي بيفتح اتصال خاص بيه ويقفله لما يخلص.
        db_path = db.path
        def _run():
            from database import DB as _DB
            db2 = None
            try:
                db2 = _DB(db_path)
                upload_now(db2, base, path, http, sleep)
            finally:
                try:
                    if db2 is not None:
                        db2.close()
                except Exception:
                    pass
        t = threading.Thread(target=_run, daemon=True, name="drive-backup-upload")
        t.start()
        return t
    except Exception:
        return None


def status(db, base):
    return {
        "enabled": is_enabled(db), "has_client": has_client(db, base), "connected": is_connected(base),
        "last": db.get_setting(K_LAST, "") or "", "last_name": db.get_setting(K_LAST_NAME, "") or "",
        "error": db.get_setting(K_ERROR, "") or "",
        "keep_days": int(db.get_setting(sb.K_KEEP, sb.DEFAULT_KEEP_DAYS) or sb.DEFAULT_KEEP_DAYS),
    }


def status_text(db, base):
    st = status(db, base)
    if not st["has_client"]:
        return "مش متظبط — اكتب «بيانات الربط» الأول (Client ID وSecret من Google Cloud)."
    if not st["connected"]:
        return "بيانات الربط محفوظة، لكن حساب Google مش مربوط — اضغط «اربط حساب Google»."
    parts = ["الحساب مربوط. الرفع %s." % ("مفعّل" if st["enabled"] else "مطفي")]
    if st["last"]:
        parts.append("آخر رفع ناجح: %s (%s)." % (st["last"], st["last_name"]))
    if st["error"]:
        parts.append("⚠️ " + st["error"])
    parts.append("بيحتفظ بآخر %d يوم على Drive." % st["keep_days"])
    return " ".join(parts)

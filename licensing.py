# -*- coding: utf-8 -*-
"""v6.91 — الترخيص (Licence) للبرنامج: مفتاح لكل صيدلية، بدون إنترنت.

ليه الملف ده موجود: البرنامج بقى بيتنزّل على صيدليات تانية، وكل صيدلية
لازم يبقى ليها مفتاح باسمها وتاريخ بداية ونهاية. التحقّق كله بيحصل على
الجهاز: مفيش سيرفر، مفيش اتصال، مفيش تليفون بيتبعت لحد.

الشكل: مفتاح نصّي واحد على سطر واحد

    PHL1-<base32(payload)>-<base32(signature)>

payload = JSON مرتّب: {"v":1,"pharmacy":"...","start":"YYYY-MM-DD",
                       "end":"YYYY-MM-DD","serial":"..."}
signature = Ed25519 على نفس البايتات، بمفتاح خاص معاه هو بس (صاحب البرنامج).
البرنامج عنده المفتاح العام بس، وميقدرش يعمل مفتاح جديد.

v6.91 ده الإصدار الأول: التحقّق والتجربة والعداد — ومفيش أي حاجة بتقفل
البيع. الحجب نفسه هييجي في إصدار بعده، وبعد ما يجرّبه على جهازه.
"""
import base64
import datetime
import hashlib
import io
import json
import os
import sys

import secure_backup
import update_signing

PREFIX = "PHL1"
# المفتاح العام بيتحط هنا (أو في الملف اللي جانبه) بواسطة tools/licence_tool.py keygen
LICENCE_PUBKEY_HEX = ""
PUBLIC_KEY_NAME = "licence_public.txt"
LICENCE_ENTROPY = b"PharmacyApp/licence/v1"
TRIAL_DAYS = 30
GRACE_DAYS = 3
WARN_DAYS = 7

SET_TRIAL_START = "licence_trial_start"
SET_SEEN_MAX = "licence_seen_max"
SET_KEY = "licence_key"
SET_PHARMACY = "licence_pharmacy"
SET_END = "licence_end"
SET_ENFORCE = "licence_enforce"


# ---------------------------------------------------------------- المفتاح
def _b32(raw):
    return base64.b32encode(raw).decode("ascii").rstrip("=")


def _unb32(text):
    pad = "=" * (-len(text) % 8)
    return base64.b32decode(text + pad, casefold=True)


def _today(now=None):
    if now is None:
        return datetime.date.today()
    if isinstance(now, datetime.datetime):
        return now.date()
    if isinstance(now, datetime.date):
        return now
    return datetime.date.fromisoformat(str(now)[:10])


def _iso(d):
    return _today(d).isoformat()


def payload_bytes(payload):
    """البايتات اللي بتتوقّع — نفس الشكل وقت الإصدار ووقت التحقّق."""
    data = {"v": int(payload.get("v") or 1),
            "pharmacy": str(payload.get("pharmacy") or ""),
            "start": str(payload.get("start") or ""),
            "end": str(payload.get("end") or ""),
            "serial": str(payload.get("serial") or "")}
    return json.dumps(data, sort_keys=True, separators=(",", ":"),
                      ensure_ascii=False).encode("utf-8")


def issue(seed, pharmacy, start, end, serial=""):
    """يعمل مفتاح. seed = 32 بايت (المفتاح الخاص) — على جهازه هو بس."""
    payload = {"v": 1, "pharmacy": str(pharmacy).strip(),
               "start": _iso(start), "end": _iso(end),
               "serial": str(serial).strip()}
    if _today(payload["end"]) < _today(payload["start"]):
        raise ValueError("تاريخ النهاية قبل البداية")
    body = payload_bytes(payload)
    sig = update_signing.sign(seed, body)
    return "%s-%s-%s" % (PREFIX, _b32(body), _b32(sig))


def parse(text):
    """(payload, signature) أو ValueError برسالة عربية."""
    raw = str(text or "").strip().replace("\n", "").replace(" ", "")
    if not raw:
        raise ValueError("مفيش مفتاح")
    parts = raw.split("-")
    if len(parts) != 3 or parts[0].upper() != PREFIX:
        raise ValueError("شكل المفتاح غير صحيح")
    try:
        body = _unb32(parts[1])
        sig = _unb32(parts[2])
    except Exception:
        raise ValueError("شكل المفتاح غير صحيح")
    try:
        payload = json.loads(body.decode("utf-8"))
        if not isinstance(payload, dict):
            raise ValueError
    except Exception:
        raise ValueError("المفتاح تالف")
    return payload, sig


def public_key_file(base=None):
    """مكان ملف المفتاح العام — جنب قاعدة البيانات، مش جوه الكود."""
    return os.path.join(base_for(None, base), PUBLIC_KEY_NAME)


def load_public_key(base=None):
    """المفتاح العام: من licence_public.txt جنب البرنامج، وإلا اللي في الكود.

    v6.96: قبل كده كان لازم حد يعدّل الكود ويحط المفتاح في
    LICENCE_PUBKEY_HEX. دلوقتي ملف واحد جنب البرنامج بيكفي — من غير
    أي تعديل في الكود ولا إعادة بناء.
    """
    try:
        with open(public_key_file(base), "r", encoding="utf-8") as f:
            txt = f.read().strip()
    except Exception:
        return LICENCE_PUBKEY_HEX
    txt = txt.replace("\n", "").replace(" ", "")
    try:
        if len(txt) >= 64 and len(txt) % 2 == 0:
            bytes.fromhex(txt)
            return txt
    except Exception:
        pass
    return LICENCE_PUBKEY_HEX


def verify(text, pubkey_hex=None, base=None):
    """payload لو التوقيع صح — وإلا ValueError. مفيش اتصال بأي حاجة."""
    payload, sig = parse(text)
    if pubkey_hex is not None:
        key = str(pubkey_hex).strip()
    else:
        key = load_public_key(base) or ""
    if not key:
        raise ValueError("البرنامج لسه مفيهوش مفتاح الترخيص العام")
    try:
        ok = update_signing.verify(bytes.fromhex(key), payload_bytes(payload), sig)
    except Exception:
        ok = False
    if not ok:
        raise ValueError("المفتاح مش بتاع البرنامج ده أو اتغيّر")
    if not payload.get("pharmacy") or not payload.get("end"):
        raise ValueError("المفتاح ناقص بيانات")
    return payload


# ---------------------------------------------------------------- التخزين
def key_path(base):
    return os.path.join(base, ".keys", "licence.key")


def save_key(base, text, allow_plain_fallback=False):
    """يحفظ المفتاح مشفّر على الجهاز. (طريقة الحفظ) — أو يرفع استثناء."""
    text = str(text or "").strip()
    if not text:
        raise ValueError("مفيش مفتاح")
    path = key_path(base)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    raw = text.encode("utf-8")
    try:
        payload = b"DPAPI4\n" + secure_backup._dpapi(raw, True, LICENCE_ENTROPY)
        how = "dpapi"
    except Exception as e:
        if not allow_plain_fallback:
            raise ValueError(
                "مش هنحفظ مفتاح الترخيص من غير تشفير حماية ويندوز (DPAPI) — %s" % e)
        payload = b"PLAIN4\n" + raw
        how = "file"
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
    return how


def load_key(base):
    """نص المفتاح المحفوظ، أو '' لو مفيش."""
    path = key_path(base)
    try:
        with open(path, "rb") as f:
            payload = f.read()
    except Exception:
        return ""
    try:
        if payload.startswith(b"DPAPI4\n"):
            return secure_backup._dpapi(payload[7:], False, LICENCE_ENTROPY).decode("utf-8")
        if payload.startswith(b"PLAIN4\n"):
            return payload[7:].decode("utf-8")
    except Exception:
        return ""
    return ""


# ---------------------------------------------------------------- الحالة
def _get(db, key, default=""):
    try:
        return db.get_setting(key, default)
    except Exception:
        return default


def _set(db, key, value):
    try:
        db.set_setting(key, value)
    except Exception:
        pass


def mark_trial_start(db, now=None):
    """أول تشغيل: تاريخ بداية التجربة — مرة واحدة، ومش بيتغيّر."""
    start = _get(db, SET_TRIAL_START, "")
    if start:
        return start
    start = _iso(now)
    _set(db, SET_TRIAL_START, start)
    return start


def note_seen(db, now=None):
    """أعلى تاريخ شافه البرنامج — عشان تغيير ساعة الجهاز لورا ميضحّكش علينا."""
    today = _iso(now)
    seen = _get(db, SET_SEEN_MAX, "")
    if not seen or _today(today) > _today(seen):
        _set(db, SET_SEEN_MAX, today)
        return today
    return seen


def status(db=None, now=None, text=None, base=None, pubkey_hex=None):
    """حالة الترخيص. dict: state, days_left, pharmacy, start, end, message.

    الحالات: valid / expiring / grace / expired / trial / trial_over /
    invalid / none. مفيش أي حاجة هنا بتمنع البيع — ده قرار الشاشة بعدين.
    """
    today = _today(now)
    out = {"state": "none", "days_left": None, "pharmacy": "", "start": "",
           "end": "", "message": ""}
    raw = text
    if raw is None:
        # v6.93: كان بيقرا المفتاح من المجلد اللي بيتبعت بس؛ الكارت بينادي
        # من غير base فكان بيرجع للتجربة حتى بعد حفظ مفتاح سليم.
        raw = load_key(base_for(db, base))
    if raw is None and db is not None:
        raw = _get(db, SET_KEY, "")
    payload = None
    if raw:
        try:
            payload = verify(raw, pubkey_hex, base=base_for(db, base))
        except ValueError as e:
            out["state"] = "invalid"
            out["message"] = str(e)
            return out
    if payload:
        end = _today(payload.get("end"))
        start = _today(payload.get("start")) if payload.get("start") else today
        out.update({"pharmacy": payload.get("pharmacy", ""),
                    "start": _iso(start), "end": _iso(end)})
        out["days_left"] = (end - today).days
        if today < start:
            out["state"] = "valid"          # لسه ما بدأش — بيشتغل عادي
        elif today > end + datetime.timedelta(days=GRACE_DAYS):
            out["state"] = "expired"
        elif today > end:
            out["state"] = "grace"
        elif (end - today).days <= WARN_DAYS:
            out["state"] = "expiring"
        else:
            out["state"] = "valid"
        return out
    if db is None:
        return out
    start_txt = _get(db, SET_TRIAL_START, "")
    if not start_txt:
        return out
    seen = _get(db, SET_SEEN_MAX, "")
    ref = today
    if seen and _today(seen) > ref:
        ref = _today(seen)
    left = TRIAL_DAYS - (ref - _today(start_txt)).days
    out["start"] = _iso(start_txt)
    out["days_left"] = left
    if left < 0:
        out["state"] = "trial_over"
    else:
        out["state"] = "trial"
    return out


def message_for(state, days_left=None, pharmacy=""):
    """جملة عربية واحدة لكل حالة — للشاشة بعدين."""
    d = "" if days_left is None else str(days_left)
    return {
        "valid": "الترخيص سليم%s." % ((" — باقي %s يوم" % d) if d else ""),
        "expiring": "الترخيص قرب يخلص — باقي %s يوم. جدّده قبل ما ينتهي." % d,
        "grace": "الترخيص خلص — باقي %s يوم سماح." % d,
        "expired": "الترخيص خلص. اتصل بالصيدلي المسؤول لتجديده.",
        "trial": "نسخة تجريبية — باقي %s يوم." % d,
        "trial_over": "التجربة خلصت. محتاج مفتاح ترخيص عشان تكمّل.",
        "invalid": "مفتاح الترخيص مش مقبول — اتأكد إنه مكتوب صح.",
        "none": "مفيش ترخيص على الجهاز ده.",
    }.get(state, "")

def default_base():
    """مجلد البرنامج — نفس القاعدة اللي database.py بيستخدمها."""
    if getattr(sys, "frozen", False):
        return os.path.dirname(os.path.abspath(sys.executable))
    return os.path.dirname(os.path.abspath(__file__))


def apply_key(db, text, base=None, pubkey_hex=None, allow_plain_fallback=False):
    """يتحقّق من المفتاح، يحفظه مشفّر، ويسجّل اسم الصيدلية وتاريخ النهاية.

    بيرجع payload. بيرفع ValueError بجملة عربية لو المفتاح مش مقبول.
    مفيش أي حجب هنا — الحفظ بس.
    """
    base = base_for(db, base)
    payload = verify(text, pubkey_hex, base=base)
    save_key(base, text, allow_plain_fallback=allow_plain_fallback)
    _set(db, SET_PHARMACY, payload.get("pharmacy", ""))
    _set(db, SET_END, payload.get("end", ""))
    _set(db, SET_KEY, "")      # مش بنسيب نسخة نصية في قاعدة البيانات
    try:
        db.audit(db.actor or "", "licence_saved",
                 "%s (%s -> %s)" % (payload.get("pharmacy", ""),
                                    payload.get("start", ""), payload.get("end", "")))
    except Exception:
        pass
    return payload

# ---------------------------------------------------------------- الحجب (v6.93)
def base_for(db, base=None):
    """مجلد البرنامج اللي فيه قاعدة البيانات والمفتاح — مش مجلد الكود."""
    if base:
        return base
    p = getattr(db, "path", "") if db is not None else ""
    if p:
        return os.path.dirname(os.path.abspath(p))
    return default_base()


def enforce_enabled(db):
    """مفتاح وقف البيع عند انتهاء الترخيص. مقفول افتراضياً على أي جهاز."""
    return str(_get(db, SET_ENFORCE, "off")).strip().lower() in ("on", "1", "yes", "true")


def set_enforce(db, on):
    """يشغّل/يقفل وقف البيع (من شاشة المدير أو من tools/licence_tool.py)."""
    _set(db, SET_ENFORCE, "on" if on else "off")
    try:
        db.audit(getattr(db, "actor", "") or "", "licence_enforce",
                 "on" if on else "off")
    except Exception:
        pass
    return bool(on)


def effective(db, now=None, base=None):
    """الحالة اللي بتتحاسب عليها البوابة.

    لو المفتاح تالف أو ناقص، بنرجع لخط زمن التجربة: مفتاح غلط أو مفتاح
    البرنامج العام لسه مش متسجّل مايقفلش صيدلية شغالة — التجربة بس هي
    اللي بتخلص في ميعادها.
    """
    st = status(db, now=now, base=base)
    if st["state"] == "invalid":
        alt = status(db, now=now, text="", base=base)
        if alt["state"] in ("trial", "trial_over"):
            alt["message"] = st.get("message", "")
            return alt
    return st


def sale_blocked_message(db, now=None, base=None):
    """'' يعني البيع ماشي. جملة عربية واحدة يعني البيع الجديد متوقف.

    البوابة بتتنادى من مكان واحد بس في كل مسار بيع (create_sale)، وكتير
    من create_order للدليفري. القراءة والتقارير والنسخ والمرتجعات
    والتعديل والطباعة مفتوحين دايماً — مفيش حجب عليهم.
    """
    if not enforce_enabled(db):
        return ""
    st = effective(db, now=now, base=base)
    if st["state"] == "expired":
        return ("الترخيص خلص — البيع الجديد متوقف على الجهاز ده. "
                "اتصل بالصيدلي المسؤول لتجديده.")
    if st["state"] == "trial_over":
        return ("التجربة خلصت — البيع الجديد متوقف على الجهاز ده. "
                "محتاج مفتاح ترخيص عشان تكمّل.")
    return ""


def warning_text(db, now=None, base=None):
    """جملة تحذير واحدة قبل الانتهاء أو بعده، أو ''. مفيش حجب هنا."""
    st = effective(db, now=now, base=base)
    state, left = st["state"], st["days_left"]
    if state in ("expiring", "grace", "expired", "trial_over"):
        return message_for(state, left, st.get("pharmacy", ""))
    if state == "trial" and left is not None and left <= WARN_DAYS:
        return message_for("trial", left)
    return ""

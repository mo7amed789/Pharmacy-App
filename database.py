# -*- coding: utf-8 -*-
"""
Pharmacy Enterprise v1 — database layer (stdlib only: sqlite3, hashlib, csv, shutil).
Offline-first: pharmacy.db lives in the app folder next to main.py.
Money is stored as REAL rounded to 2 decimals (EGP).
Stock is stored in SMALLEST UNITS (tablet / capsule / piece).
  units_per_box = strips_per_box * tablets_per_strip
  (for syrups / creams / inhalers: strips=1, tablets=1, so 1 box = 1 unit)
Price math:
  box_price  = drug.sell_price
  strip_price = box_price / strips_per_box
  pill_price  = strip_price / tablets_per_strip
Barcode:
  A barcode (GTIN / EAN-13) is ONLY an identifier. It contains NO price.
  Lookup: barcode -> barcodes table -> drug -> price from drugs table.
  GS1 2D DataMatrix (Phase 3): a square code can also carry batch +
  expiry + serial for one box. v1 only reads the GTIN part; if a 2D
  code is scanned, the GTIN is extracted from it when possible.
FEFO: sales always take from the batch with the nearest expiry first.
"""
import csv
import functools
import hashlib
import json
import hmac
import math
import os
import re
import secrets
import shutil
import sqlite3
import sys
import time
import threading
from datetime import date, datetime, timedelta

DB_NAME = "pharmacy.db"
# v7.21: رقم إصدار الشكل اللي البرنامج ده بيفهمه. بيتكتب في ملف القاعدة
# نفسه (PRAGMA user_version) آخر ما الترحيلات تخلص. لو الرقم اللي في الملف
# أعلى من الرقم ده، يبقى القاعدة دي اتعملت بنسخة أحدث من البرنامج.
SCHEMA_VERSION = 20


class SchemaMismatchError(RuntimeError):
    """القاعدة والبرنامج مش متفقين على رقم الإصدار — البرنامج بيقف بدل
    ما يشتغل على شجرة نصّها متحدّث."""

    def __init__(self, sentence, found=None, needed=None):
        super().__init__(sentence)
        self.sentence = sentence
        self.found = found
        self.needed = needed
# v6.0 FINAL — FULL EMPTY install: True = this build ships with NO sample data.
# On a fresh database it creates the schema + the two default users ONLY
# (admin / cashier) and skips seeding the 60 sample drugs, the opening
# stock batches, the default supplier and the walk-in customer.
# seed_data.py is NOT shipped in this zip, so seeding cannot run at all.
# On an EXISTING database this flag changes nothing (seed_if_empty only
# acts when the drugs table is empty, and a real DB is never empty).
EMPTY_INSTALL = True
# v5.0: PBKDF2-HMAC-SHA256, 600k iterations (stdlib only, no new deps).
_PBKDF2_ITERATIONS = 600000


def _hash(password):
    """v5.0 password hash: pbkdf2_sha256$iterations$salt_hex$hash_hex.
    Legacy rows are bare 64-hex SHA-256 strings — see _verify_password."""
    salt = secrets.token_bytes(16)
    dk = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, _PBKDF2_ITERATIONS)
    return "pbkdf2_sha256$%d$%s$%s" % (_PBKDF2_ITERATIONS, salt.hex(), dk.hex())


# v6.88: كلمة سر أول تشغيل بتتولّد عشوائي — مش admin123/cashier123.
_PW_ALPHABET = "abcdefghijkmnopqrstuvwxyzABCDEFGHJKLMNPQRSTUVWXYZ23456789"


def _random_password(length=12):
    """كلمة سر عشوائية من حروف وأرقام من غير اللي بتتلخبط (0/O, 1/l/I)."""
    return "".join(secrets.choice(_PW_ALPHABET) for _ in range(length))


def _is_legacy_hash(stored):
    return isinstance(stored, str) and len(stored) == 64 and all(
        ch in "0123456789abcdef" for ch in stored.lower())


def _verify_password(password, stored):
    """True if password matches stored hash (PBKDF2 or legacy SHA-256)."""
    if not stored:
        return False
    if _is_legacy_hash(stored):
        return hmac.compare_digest(
            stored.lower(), hashlib.sha256(password.encode("utf-8")).hexdigest())
    try:
        scheme, iters, salt_hex, hash_hex = stored.split("$")
        if scheme != "pbkdf2_sha256":
            return False
        dk = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"),
                                 bytes.fromhex(salt_hex), int(iters))
        return hmac.compare_digest(dk.hex(), hash_hex)
    except Exception:
        return False


# ---------- owner activity log + system log helpers ----------
_AUTO = object()


def _is_auto(value):
    """v6.64: هل القيمة دي «سيبها للكود يحددها» بدل معرّف حقيقي؟

    معرّف الفرع/الوردية لازم يكون رقم أو None. المقارنة بـ`is _AUTO` كانت
    بتتكسر لو الموديول اتعمله importlib.reload (بيبقى فيه كائن حارس قديم
    في الـdefault arguments وكائن جديد في الجلوبالز)، وساعتها بيتحاول
    يكتب الكائن نفسه في قاعدة البيانات فتفشل العملية كلها. المقارنة بالنوع
    مش بتتأثر بالـreload."""
    return value is not None and not isinstance(value, int)
_SENSITIVE_KEY = re.compile(r"(pass(word)?|hash|pin|token|secret|api[-_]?key|apikey|authorization|bearer|"
                            r"service[-_]?role|anon[-_]?key|jwt|cookie|credential|card)", re.I)
_SECRET_TEXT = [
    (re.compile(r"(?i)bearer\s+[A-Za-z0-9._~+/=-]+"), "Bearer [redacted]"),
    (re.compile(r"eyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}(\.[A-Za-z0-9_-]*)?"), "[redacted-jwt]"),
    (re.compile(r"(?i)\b(pass(?:word)?|pwd|pin|token|secret|api[-_]?key|apikey|key|authorization|cookie)\b\s*[=:]\s*[^\s,;&\"']+"),
     r"\1=[redacted]"),
    (re.compile(r"(?i)([?&](?:key|apikey|token|access_token|pin)=)[^&\s]+"), r"\1[redacted]"),
    (re.compile(r"\b(?:sk|sb|pk|rk)[-_][A-Za-z0-9_-]{16,}"), "[redacted-key]"),
    (re.compile(r"\b[A-Fa-f0-9]{40,}\b"), "[redacted-hex]"),
    (re.compile(r"\b[A-Za-z0-9+/_-]{48,}={0,2}"), "[redacted-long]"),
]


def redact_text(text, limit=2000):
    """Never let a password, PIN, token or API key reach a log row."""
    t = "" if text is None else str(text)
    for rx, sub in _SECRET_TEXT:
        t = rx.sub(sub, t)
    return t[:limit]


def _clean_obj(o, depth=0):
    if depth > 4:
        return "..."
    if isinstance(o, dict):
        return {str(k): ("[redacted]" if _SENSITIVE_KEY.search(str(k)) else _clean_obj(v, depth + 1))
                for k, v in list(o.items())[:60]}
    if isinstance(o, (list, tuple)):
        return [_clean_obj(v, depth + 1) for v in list(o)[:60]]
    if isinstance(o, (int, float)) or o is None or isinstance(o, bool):
        return o
    return redact_text(o, 300)


def _jdump(o):
    if o is None:
        return ""
    import json as _json
    try:
        return _json.dumps(_clean_obj(o), ensure_ascii=False)[:4000]
    except Exception:
        return ""


def _atomic(fn):
    """Decorator: any exception inside a multi-statement write rolls
    the whole transaction back, so a failed sale/purchase/return can
    never leave a half-written record that a later commit would
    silently persist (v5.0 fix for the missing rollback)."""
    @functools.wraps(fn)
    def wrapper(self, *a, **kw):
        try:
            return fn(self, *a, **kw)
        except Exception:
            try:
                self.conn.rollback()
            except Exception:
                pass
            raise
    return wrapper


def _cash_refund(sale):
    """Cash actually handed back when a sale is returned: cash sales
    refund paid-minus-change, credit sales refund only the cash part
    already received, card sales refund nothing from the drawer.
    STEP2 (2B) — shared by return_sale() and the backfill so both
    compute the same number."""
    m = sale["payment_method"]
    if m == "cash":
        return _round(float(sale["paid"] or 0) - float(sale["change_amount"] or 0))
    if m == "credit":
        return _round(float(sale["paid"] or 0))
    return 0.0


def _clean_fee(value):
    """v7.01: رسوم توصيل صالحة — صفر أو رقم موجب منتهي. البند ده بيتسجل
    على الفاتورة باسمه (sales.delivery_fee) ومش بيتدغدغ في سعر أي صنف."""
    try:
        fee = float(value or 0)
    except (TypeError, ValueError):
        raise ValueError("رسوم توصيل غير صالحة")
    if not math.isfinite(fee) or fee < 0:
        raise ValueError("رسوم التوصيل لا يمكن أن تكون سالبة")
    return _round(fee)


def _today():
    return date.today().isoformat()


def _now():
    return datetime.now().isoformat(timespec="seconds")


_AR_GLOB_CLASSES = {
    "ا": "[اأإآٱ]", "أ": "[اأإآٱ]", "إ": "[اأإآٱ]", "آ": "[اأإآٱ]", "ٱ": "[اأإآٱ]",
    "ي": "[يىئ]", "ى": "[يىئ]", "ئ": "[يىئ]",
    "ه": "[هة]", "ة": "[هة]",
    "و": "[وؤ]", "ؤ": "[وؤ]",
    "ك": "[كک]", "ک": "[كک]",
}


def _ar_glob(text):
    """v7.12: نمط GLOB بيعتبر كل أشكال الحرف العربي نفس الحرف.

    «اموكسيل» و«أموكسيل» و«إموكسيل» بيدّوا نفس النمط، وكذلك ي/ى/ئ و
    ه/ة و و/ؤ. الحروف الخاصة بـ GLOB بتتقفل في فئة عشان تتعامل حرفياً."""
    out = ["*"]
    for ch in str(text or ""):
        cls = _AR_GLOB_CLASSES.get(ch)
        if cls:
            out.append(cls)
        elif ch in "*?[":
            out.append("[" + ch + "]")
        elif ch == "]":
            out.append("[]]")
        else:
            out.append(ch)
    out.append("*")
    return "".join(out)


def _round(x):
    return round(float(x) + 1e-9, 2)


def _validate_day(day):
    """v5.7: a report/sales query with a bad date used to silently return
    empty zeros. Raise a clear Arabic error instead."""
    try:
        _d = date.fromisoformat(str(day).strip()[:10])
    except Exception:
        raise ValueError("تاريخ غير صالح — استخدم الصيغة YYYY-MM-DD")
    return str(day).strip()[:10]


def _parse_expiry(value):
    """v5.7: expiry must be '' (unknown) or a valid YYYY-MM-DD date.
    Garbage strings used to be stored verbatim and sorted oddly in FEFO."""
    v = (value or "").strip()
    if not v:
        return ""
    try:
        date.fromisoformat(v[:10])
    except Exception:
        raise ValueError("تاريخ صلاحية غير صالح — استخدم الصيغة YYYY-MM-DD")
    return v[:10]


def units_per_box(drug):
    """drug is a dict/row with strips_per_box and tablets_per_strip."""
    strips = int(drug["strips_per_box"] or 1)
    tabs = int(drug["tablets_per_strip"] or 1)
    return max(1, strips * tabs)


UNIT_LABELS = {"box": "علبة", "strip": "شريط", "pill": "حبة"}


def custom_units(drug):
    """v6.42: the drug's own sale units (large / middle / small), each with
    its own conversion factor and its own sell price. Empty for every drug
    that keeps the legacy box / strip / pill split, so nothing changes for
    a drug that has none."""
    try:
        return list(drug["units"] or [])
    except (KeyError, TypeError, IndexError):
        return []


def _find_unit(drug, pack_level):
    """Resolve a "u:<id>" pack level to the drug's own unit row."""
    if not isinstance(pack_level, str) or not pack_level.startswith("u:"):
        return None
    try:
        uid = int(pack_level[2:])
    except ValueError:
        return None
    for u in custom_units(drug):
        if int(u.get("id") or 0) == uid:
            return u
    return None


def unit_label(drug, pack_level):
    """Arabic label for a pack level, including the drug's own units."""
    u = _find_unit(drug, pack_level)
    if u:
        return u.get("name") or ("وحدة #%s" % u.get("id"))
    return UNIT_LABELS.get(pack_level, pack_level or "")


def unit_price(drug, pack_level):
    """Price of ONE unit of the given pack level (box/strip/pill), or of one
    of the drug's own units ("u:<id>") at ITS own sell price. A unit with no
    price of its own falls back to the box price divided by the units in the
    box, times its factor — never free."""
    u = _find_unit(drug, pack_level)
    if u:
        price = float(u.get("sell_price") or 0)
        if price > 0:
            return _round(price)
        per_box = units_per_box(drug)
        factor = max(1, int(u.get("factor") or 1))
        return _round(float(drug["sell_price"] or 0) / per_box * factor)
    box = float(drug["sell_price"])
    strips = int(drug["strips_per_box"] or 1)
    tabs = int(drug["tablets_per_strip"] or 1)
    if pack_level == "box":
        return _round(box)
    if pack_level == "strip":
        return _round(box / strips)
    return _round(box / strips / tabs)  # pill / single unit


def _form_units(drug):
    """The sale units a drug's pharmaceutical form allows (legacy split).

    Blank or unclassified forms keep the legacy box/strip/pill behaviour.
    Single-piece forms use ``pill`` for one suppository or sachet because
    that is the existing unit key used by the sale and stock code.
    """
    try:
        form = str(drug["form"] or "").strip().lower()
    except (KeyError, TypeError, IndexError):
        form = ""
    if re.search(
        r"cream|ointment|gel|paste|lotion|syrup|suspension|solution|"
        r"drops?|spray|shampoo|injection|ampoule|vial|كريم|مرهم|جل|"
        r"معجون|لوشن|شراب|معلق|محلول|نقط|قطرة|بخاخ|شامبو|حقن|أمبول|فيال|"
        # personal-care single-piece forms (v6.26): sold whole, never by strip/pill
        r"hair mask|serum|oil|soap|toothpaste|mouthwash|wash|deodorant|razor|foam|powder|"
        r"wipes|diapers?|pads|cotton|jelly|sunscreen|conditioner|toothbrush|"
        r"floss|shower|tissues|intimate|زيت|صابون|بلسم|مزيل|شفرات|رغوة|"
        r"بودرة|مناديل|حفاض|فوط|قطن|فازلين|واقي|فرشاة|شاور",
        form,
    ):
        return ["box"]
    if re.search(r"suppositor|pessar|ovule|sachet|تحميلة|تحاميل|لبوس|لبوسة|ظرف|أكياس|كيس", form):
        return ["box", "pill"]
    return ["box", "strip", "pill"]


def allowed_units(drug):
    """Every unit this drug may be sold in: the ones its pharmaceutical form
    allows, plus its own units (v6.42) when it has any."""
    base = _form_units(drug)
    extra = ["u:%d" % int(u["id"]) for u in custom_units(drug) if u.get("id")]
    return base + extra


def units_for_qty(drug, pack_level, qty):
    """Convert a displayed qty (boxes/strips/pills, or one of the drug's own
    units) to smallest units."""
    u = _find_unit(drug, pack_level)
    if u:
        return int(qty) * max(1, int(u.get("factor") or 1))
    if pack_level == "box":
        return int(qty) * units_per_box(drug)
    if pack_level == "strip":
        return int(qty) * int(drug["tablets_per_strip"] or 1)
    return int(qty)


def extract_gtin(code):
    """If a GS1 2D string was scanned, try to pull the GTIN (AI 01, 14 digits).
    Otherwise return the code as typed/scanned, digits only."""
    code = (code or "").strip()
    if "(01)" in code:
        # v5.7: take the 13- or 14-digit GTIN after (01) — the old
        # [:14] kept a trailing '(' from the next AI, and a 13-digit
        # EAN fell through to a digits-only mash, so 2D scans never matched.
        m = re.search(r"\(01\)(\d{13,14})", code)
        if m:
            return m.group(1)
    # GS1 DataMatrix often starts with ]d2 and contains 01 + 14 digits
    digits = "".join(ch for ch in code if ch.isdigit())
    return digits


# ---------------------------------------------------------------- EAN-13
# v6.3: real EAN-13 barcode support (internal pharmacy barcodes +
# label printing). Standard GS1 tables — no invented patterns.
_EAN_L = ("0001101", "0011001", "0010011", "0111101", "0100011",
          "0110001", "0101111", "0111011", "0111001", "0001011")
_EAN_G = ("0100111", "0110011", "0011011", "0100001", "0011101",
          "0111001", "0000101", "0010001", "0001001", "0010111")
_EAN_R = ("1110010", "1100110", "1101100", "1000010", "1011100",
          "1001110", "1010000", "1000100", "1001000", "1110100")
_EAN_PARITY = ("LLLLLL", "LLGLGG", "LLGGLG", "LLGGGL", "LGLLGG",
               "LGGLLG", "LGGGLL", "LGLGLG", "LGLGGL", "LGGLGL")


def ean13_check_digit(first12):
    """GS1 check digit for the first 12 digits of an EAN-13 code."""
    d = [int(ch) for ch in str(first12).strip() if ch.isdigit()]
    if len(d) != 12:
        raise ValueError("باركود EAN-13 يحتاج 12 رقماً قبل رقم التحقق")
    total = sum(x * (3 if i % 2 else 1) for i, x in enumerate(d))
    return (10 - (total % 10)) % 10


def ean13_complete(first12):
    return str(first12) + str(ean13_check_digit(first12))


def ean13_is_valid(code):
    """True only for a 13-digit code whose check digit is correct."""
    digits = "".join(ch for ch in str(code or "") if ch.isdigit())
    if len(digits) != 13:
        return False
    return ean13_check_digit(digits[:12]) == int(digits[12])


def ean13_pattern(code13):
    """95-module bit string for a valid EAN-13 code (start 101, six
    left digits, middle 01010, six right digits, end 101)."""
    digits = "".join(ch for ch in str(code13 or "") if ch.isdigit())
    if not ean13_is_valid(digits):
        raise ValueError("باركود EAN-13 غير صالح (رقم التحقق خاطئ)")
    first = int(digits[0])
    parity = _EAN_PARITY[first]
    bits = "101"
    for i, ch in enumerate(digits[1:7]):
        table = _EAN_L if parity[i] == "L" else _EAN_G
        bits += table[int(ch)]
    bits += "01010"
    for ch in digits[7:13]:
        bits += _EAN_R[int(ch)]
    bits += "101"
    assert len(bits) == 95, len(bits)
    return bits


def ean13_decode_pattern(bits):
    """Decode a 95-module EAN-13 bit string back to its 13 digits.
    Used by the tests to prove the encoder is real and scannable,
    not a hand-drawn pattern."""
    bits = "".join(ch for ch in str(bits or "") if ch in "01")
    if len(bits) != 95 or not bits.startswith("101") or not bits.endswith("101"):
        raise ValueError("نمط باركود غير صالح")
    if bits[45:50] != "01010":
        raise ValueError("نمط باركود غير صالح (الوسط)")
    left = bits[3:45]
    right = bits[50:92]
    rev_l = {v: str(i) for i, v in enumerate(_EAN_L)}
    rev_g = {v: str(i) for i, v in enumerate(_EAN_G)}
    rev_r = {v: str(i) for i, v in enumerate(_EAN_R)}
    digits = ""
    parity = ""
    for i in range(6):
        chunk = left[i * 7:(i + 1) * 7]
        if chunk in rev_l:
            digits += rev_l[chunk]
            parity += "L"
        elif chunk in rev_g:
            digits += rev_g[chunk]
            parity += "G"
        else:
            raise ValueError("رقم يسار غير معروف في الباركود")
    first = _EAN_PARITY.index(parity)
    out = str(first) + digits
    for i in range(6):
        chunk = right[i * 7:(i + 1) * 7]
        if chunk not in rev_r:
            raise ValueError("رقم يمين غير معروف في الباركود")
        out += rev_r[chunk]
    if not ean13_is_valid(out):
        raise ValueError("رقم التحقق لا يطابق بعد فك الباركود")
    return out


def ean13_png_bytes(code13, scale=3, height=60, quiet=10):
    """Render an EAN-13 code as PNG bytes (pure stdlib: zlib + struct).
    Bars are drawn from ean13_pattern(); the number is NOT drawn in
    the image — callers print it as text under the bars.

    v6.66: العَرْض كان بيتحسب بالـscale بس الصفوف كانت بتترسم من غير
    ما تتكرر، فالـIDAT كان أقصر من الـIHDR والملف مش صورة صالحة أصلاً
    (Qt وباقي العارضات كانوا بيرفضوه). دلوقتي كل موديول بيتكرر scale
    مرة أفقيًا، وارتفاع الصورة هو height بالظبط.
    """
    import struct
    import zlib
    bits = ean13_pattern(code13)
    try:
        scale = max(1, int(scale or 1))
    except (TypeError, ValueError):
        scale = 1
    try:
        height = max(1, int(height or 1))
    except (TypeError, ValueError):
        height = 1
    try:
        quiet = max(0, int(quiet or 0))
    except (TypeError, ValueError):
        quiet = 0
    modules = "0" * quiet + bits + "0" * quiet
    w = len(modules) * scale
    row = bytearray(b"\x00")          # filter type 0 (None) لكل صف
    for ch in modules:
        row.extend((b"\x00\x00\x00" if ch == "1" else b"\xff\xff\xff") * scale)
    raw = bytes(row) * height

    def chunk(tag, data):
        c = struct.pack(">I", len(data)) + tag + data
        return c + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)

    png = b"\x89PNG\r\n\x1a\n"
    png += chunk(b"IHDR", struct.pack(">IIBBBBB", w, height, 8, 2, 0, 0, 0))
    png += chunk(b"IDAT", zlib.compress(raw, 9))
    png += chunk(b"IEND", b"")
    return png


def drug_default_line_discount(drug, unit_price_value, qty):
    """v6.3: the drug's own default discount, as a TOTAL amount for
    this line. percent -> % of the line total; amount -> fixed EGP
    per unit (so it scales with qty). Returns 0.0 when the drug has
    no discount. Never more than the line total."""
    try:
        dtype = (drug.get("discount_type") or "none").strip().lower()
        val = float(drug.get("discount_value") or 0)
        up = float(unit_price_value or 0)
        q = float(qty or 0)
    except (TypeError, ValueError):
        return 0.0
    if val <= 0 or up <= 0 or q <= 0:
        return 0.0
    if dtype == "percent":
        return _round(up * q * min(val, 100.0) / 100.0)
    if dtype == "amount":
        return _round(min(val, up) * q)
    return 0.0


def discount_label(drug):
    """Arabic display of a drug's default discount, e.g. '10%' or
    '5.00 ج.م/وحدة' or '' when there is none."""
    dtype = (drug.get("discount_type") or "none").strip().lower()
    try:
        val = float(drug.get("discount_value") or 0)
    except (TypeError, ValueError):
        return ""
    if dtype == "percent" and val > 0:
        return "%g%%" % val
    if dtype == "amount" and val > 0:
        return "%s ج.م/وحدة" % _round(val)
    return ""


def _audit_hash(prev, user, action, details, created, source, role, entity,
                entity_id, branch_id, shift_id, before_json, after_json):
    """v7.18: بصمة صف سجل النشاط — مربوطة بالصف اللي قبله."""
    raw = "\x1f".join([
        str(prev or ""), str(user or ""), str(action or ""), str(details or ""),
        str(created or ""), str(source or ""), str(role or ""), str(entity or ""),
        str(entity_id or ""), "" if branch_id is None else str(branch_id),
        "" if shift_id is None else str(shift_id),
        str(before_json or ""), str(after_json or "")])
    return hashlib.sha256(raw.encode("utf-8", "replace")).hexdigest()


class DB:
    # v6.2: per-process record of DB files whose one-time init
    # (schema + migrations + seed) already ran. A second process
    # (PC app vs standalone mobile server) has its own set and
    # inits once at ITS startup — that is correct and harmless,
    # because every migration below is idempotent.
    _INIT_LOCK = threading.Lock()
    _INIT_DONE = set()

    def __init__(self, path=None, init=True):
        """init=True (default): full one-time setup — schema,
        migrations, audit prune, seed — exactly as before, so every
        existing caller is unaffected. init=False: lightweight
        connection only (PRAGMAs, no schema/migration/seed work);
        use ONLY after DB.ensure_initialized(path) has run once in
        this process, e.g. the mobile server's per-request _db()."""
        base = (os.path.dirname(os.path.abspath(sys.executable))
                if getattr(sys, "frozen", False)
                else os.path.dirname(os.path.abspath(__file__)))
        self.path = path or os.path.join(base, DB_NAME)
        # v6.88: هل الملف ده لسه بيتولد دلوقتي؟ (قاعدة موجودة = مش أول تشغيل)
        try:
            self.fresh_database = not os.path.exists(self.path)
        except Exception:
            self.fresh_database = False
        # v5.0: 15s busy timeout + WAL so the PC app and the mobile
        # server (different connections) stop raising "database is locked"
        # on concurrent writes; they wait briefly instead.
        self.conn = sqlite3.connect(self.path, timeout=15)
        self.conn.row_factory = sqlite3.Row
        self.conn.execute("PRAGMA foreign_keys = ON")
        self.conn.execute("PRAGMA journal_mode = WAL")
        self.conn.execute("PRAGMA busy_timeout = 15000")
        self.conn.execute("PRAGMA synchronous = NORMAL")
        self.conn.execute("PRAGMA temp_store = MEMORY")
        self.conn.execute("PRAGMA cache_size = -32000")
        try:
            self.conn.execute("PRAGMA mmap_size = 67108864")
        except Exception:
            pass
        # v7.18: المستخدم المحصور (الكاشير) بيتقرأ من الدالة دي وقت التنفيذ
        # — قيمته بتوصل لـSQLite كقيمة مش كنص ملزوق في الاستعلام.
        try:
            self.conn.create_function("scope_user", 0, self._scope_user_value)
        except Exception:
            pass
        self._drugs_ver = 0
        # v6.36: the search index is built on a worker thread (55k drugs ≈2.7s
        # of text normalisation); searches keep using the previous index, or
        # the SQL LIKE path, until the new one is ready.
        self._sidx = None
        self._sidx_building = False
        if not init:
            return
        self.init_schema()
        try:
            self._run_migrations()
        except SchemaMismatchError:
            raise
        except Exception as exc:
            # v7.21: الترحيل وقع في النص — القاعدة وقفت على رقم قديم والبرنامج
            # محتاج أحدث. بنقف هنا بدل ما نشتغل على شجرة نصّها متحدّث.
            found = self._read_schema_version()
            if found < SCHEMA_VERSION:
                raise SchemaMismatchError(
                    "التحديث مكانش كامل: القاعدة وقفت على إصدار %d والبرنامج محتاج إصدار %d — "
                    "استرجع النسخة الاحتياطية اللي قبل التحديث أو أعد تشغيل التحديث."
                    % (found, SCHEMA_VERSION), found, SCHEMA_VERSION)
            raise
        self._prune_audit_log()
        self.seed_if_empty()
        with DB._INIT_LOCK:
            DB._INIT_DONE.add(os.path.abspath(self.path))

    def _run_migrations(self):
        """كل الترحيلات بالترتيب، وبعدها التحقق من رقم الإصدار (v7.21)."""
        self._migrate_v5()
        self._migrate_v5_5()
        self._migrate_v5_7()
        self._migrate_v6_2()
        self._migrate_step2()
        self._migrate_v6_3()
        self._migrate_roles_branches()
        self._migrate_v6_41()
        self._migrate_v6_42()
        self._migrate_v6_65()
        self._migrate_v6_74()
        self._migrate_v6_82()
        self._migrate_v7_1()
        self._migrate_v7_3()
        self._migrate_v7_4()
        self._migrate_v7_18()
        self._migrate_v7_20()
        self._migrate_v7_38()
        self._migrate_v7_40()
        self._migrate_v7_41()
        self._check_schema_version()

    def _read_schema_version(self):
        try:
            row = self.conn.execute("PRAGMA user_version").fetchone()
            return int(row[0] or 0)
        except Exception:
            return 0

    def _check_schema_version(self):
        """v7.21: القاعدة والبرنامج لازم يتفقوا.

        قاعدة أحدث من البرنامج = رجوع لنسخة قديمة بعد تحديث — بنقف بجملة
        واحدة بتقول اللي اتلقى واللي محتاج. قاعدة أقدم من البرنامج =
        التحديث العادي، فبنسيب الترحيلات تمشي وبنسجّل الرقم الجديد.
        """
        found = self._read_schema_version()
        if found > SCHEMA_VERSION:
            raise SchemaMismatchError(
                "قاعدة البيانات دي أحدث من البرنامج (القاعدة إصدار %d والبرنامج بيفهم لحد إصدار %d) — "
                "نصّب النسخة الأحدث من البرنامج أو استرجع النسخة الاحتياطية اللي قبل التحديث."
                % (found, SCHEMA_VERSION), found, SCHEMA_VERSION)
        if found < SCHEMA_VERSION:
            try:
                self.conn.execute("PRAGMA user_version=%d" % SCHEMA_VERSION)
                self.conn.commit()
            except Exception as exc:
                raise SchemaMismatchError(
                    "التحديث مكانش كامل: القاعدة على إصدار %d والبرنامج محتاج إصدار %d (%s) — "
                    "استرجع النسخة الاحتياطية اللي قبل التحديث." % (found, SCHEMA_VERSION, exc),
                    found, SCHEMA_VERSION)
            if self._read_schema_version() != SCHEMA_VERSION:
                raise SchemaMismatchError(
                    "التحديث مكانش كامل: القاعدة وقفت على إصدار %d والبرنامج محتاج إصدار %d — "
                    "استرجع النسخة الاحتياطية اللي قبل التحديث."
                    % (self._read_schema_version(), SCHEMA_VERSION),
                    self._read_schema_version(), SCHEMA_VERSION)

    @classmethod
    def ensure_initialized(cls, path=None):
        """Run the one-time schema init / migrations / seed for a DB
        file, at most once per process. Later calls are a lock +
        set lookup (~microseconds). Raises if the init itself fails,
        so a broken DB fails loudly at startup instead of serving
        half-initialised requests."""
        base = (os.path.dirname(os.path.abspath(sys.executable))
                if getattr(sys, "frozen", False)
                else os.path.dirname(os.path.abspath(__file__)))
        resolved = os.path.abspath(path or os.path.join(base, DB_NAME))
        with cls._INIT_LOCK:
            if resolved in cls._INIT_DONE:
                return
        db = cls(path=resolved)  # full init; records the path on success
        db.close()

    # ---------- schema ----------
    def init_schema(self):
        c = self.conn.cursor()
        c.executescript("""
        CREATE TABLE IF NOT EXISTS drugs (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            trade_en TEXT NOT NULL, trade_ar TEXT DEFAULT '',
            scientific TEXT DEFAULT '', company TEXT DEFAULT '',
            form TEXT DEFAULT '', strength TEXT DEFAULT '',
            category TEXT DEFAULT '', strips_per_box INTEGER DEFAULT 1,
            tablets_per_strip INTEGER DEFAULT 1,
            buy_price REAL DEFAULT 0, sell_price REAL DEFAULT 0,
            min_stock INTEGER DEFAULT 5, active INTEGER DEFAULT 1,
            created_at TEXT DEFAULT ''
        );
        CREATE TABLE IF NOT EXISTS barcodes (
            barcode TEXT PRIMARY KEY, drug_id INTEGER NOT NULL,
            pack_level TEXT DEFAULT 'box',
            FOREIGN KEY(drug_id) REFERENCES drugs(id)
        );
        CREATE TABLE IF NOT EXISTS batches (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            drug_id INTEGER NOT NULL, batch_no TEXT DEFAULT '',
            expiry TEXT DEFAULT '', qty_units INTEGER DEFAULT 0,
            buy_price_unit REAL DEFAULT 0, supplier_id INTEGER,
            created_at TEXT DEFAULT '',
            FOREIGN KEY(drug_id) REFERENCES drugs(id)
        );
        CREATE TABLE IF NOT EXISTS stock_movements (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            drug_id INTEGER NOT NULL, batch_id INTEGER, qty_units INTEGER NOT NULL,
            kind TEXT DEFAULT '', ref TEXT DEFAULT '', user TEXT DEFAULT '',
            created_at TEXT DEFAULT ''
        );
        CREATE TABLE IF NOT EXISTS suppliers (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL, phone TEXT DEFAULT '', address TEXT DEFAULT '',
            balance REAL DEFAULT 0, created_at TEXT DEFAULT ''
        );
        CREATE TABLE IF NOT EXISTS purchases (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            supplier_id INTEGER, invoice_no TEXT DEFAULT '',
            date TEXT DEFAULT '', total REAL DEFAULT 0, paid REAL DEFAULT 0,
            user TEXT DEFAULT '', created_at TEXT DEFAULT ''
        );
        CREATE TABLE IF NOT EXISTS purchase_items (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            purchase_id INTEGER NOT NULL, drug_id INTEGER NOT NULL,
            batch_id INTEGER, qty_boxes REAL DEFAULT 0, qty_units INTEGER DEFAULT 0,
            buy_price REAL DEFAULT 0, line_total REAL DEFAULT 0
        );
        CREATE TABLE IF NOT EXISTS customers (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL, phone TEXT DEFAULT '', address TEXT DEFAULT '',
            credit_limit REAL DEFAULT 0, balance REAL DEFAULT 0,
            notes TEXT DEFAULT '', created_at TEXT DEFAULT ''
        );
        CREATE TABLE IF NOT EXISTS sales (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            invoice_no TEXT DEFAULT '', date TEXT DEFAULT '',
            cashier TEXT DEFAULT '', customer_id INTEGER,
            subtotal REAL DEFAULT 0, discount REAL DEFAULT 0,
            total REAL DEFAULT 0, paid REAL DEFAULT 0, change_amount REAL DEFAULT 0,
            payment_method TEXT DEFAULT 'cash', status TEXT DEFAULT 'completed',
            shift_id INTEGER, created_at TEXT DEFAULT ''
        );
        CREATE TABLE IF NOT EXISTS sale_items (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            sale_id INTEGER NOT NULL, drug_id INTEGER NOT NULL,
            batch_id INTEGER, pack_level TEXT DEFAULT 'box',
            qty_display REAL DEFAULT 0, qty_units INTEGER DEFAULT 0,
            unit_price REAL DEFAULT 0, buy_price_unit REAL DEFAULT 0,
            line_total REAL DEFAULT 0
        );
        CREATE TABLE IF NOT EXISTS users (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            username TEXT UNIQUE NOT NULL, password_hash TEXT NOT NULL,
            role TEXT DEFAULT 'cashier', full_name TEXT DEFAULT ''
        );
        CREATE TABLE IF NOT EXISTS shifts (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            cashier TEXT DEFAULT '', opened_at TEXT DEFAULT '',
            closed_at TEXT DEFAULT '', opening_float REAL DEFAULT 0,
            cash_total REAL DEFAULT 0, card_total REAL DEFAULT 0,
            credit_total REAL DEFAULT 0, status TEXT DEFAULT 'open'
        );
        CREATE TABLE IF NOT EXISTS expenses (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            date TEXT DEFAULT '', kind TEXT DEFAULT '', amount REAL DEFAULT 0,
            notes TEXT DEFAULT '', user TEXT DEFAULT ''
        );
        CREATE TABLE IF NOT EXISTS audit_log (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user TEXT DEFAULT '', action TEXT DEFAULT '',
            details TEXT DEFAULT '', created_at TEXT DEFAULT ''
        );
        CREATE TABLE IF NOT EXISTS settings (
            key TEXT PRIMARY KEY, value TEXT DEFAULT ''
        );
        -- v5.7: a real payments ledger. Customer payments used to
        -- live only as free text in audit_log, so customer history
        -- showed sales but never the money the customer actually paid.
        CREATE TABLE IF NOT EXISTS customer_payments (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            customer_id INTEGER NOT NULL, amount REAL DEFAULT 0,
            user TEXT DEFAULT '', created_at TEXT DEFAULT '',
            FOREIGN KEY(customer_id) REFERENCES customers(id)
        );
        -- STEP2 (2B): one row per sale return — which shift took the
        -- goods back and paid the refund. The sale keeps its ORIGINAL
        -- shift_id; the refund is attributed to the RETURNING shift.
        CREATE TABLE IF NOT EXISTS sale_returns (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            sale_id INTEGER NOT NULL, invoice_no TEXT DEFAULT '',
            return_shift_id INTEGER, cashier TEXT DEFAULT '',
            returned_at TEXT DEFAULT '', refund_method TEXT DEFAULT '',
            total_refunded REAL DEFAULT 0, reason TEXT DEFAULT ''
        );
        -- STEP2 (2C): stock returned to a supplier (expired / damaged /
        -- near-expiry). batch_id is NULL when FEFO took units from
        -- several batches; unit is the unit the qty was entered in.
        CREATE TABLE IF NOT EXISTS purchase_returns (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            supplier_id INTEGER NOT NULL, drug_id INTEGER NOT NULL,
            batch_id INTEGER, qty_units INTEGER NOT NULL,
            unit TEXT DEFAULT 'pill', buy_price REAL DEFAULT 0,
            total REAL DEFAULT 0, reason TEXT DEFAULT '',
            returned_at TEXT DEFAULT '', cashier TEXT DEFAULT ''
        );
        -- v6.69 (الدليفري): جداول جديدة بالكامل. مفيش جدول قديم اتغير،
        -- ومفيش أي صف قديم اتمسح. الطلبية بتتسجل بمين دخلها ومين حضرها
        -- ومين سلمها، وكل واحد بوقته.
        CREATE TABLE IF NOT EXISTS delivery_drivers (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            full_name TEXT NOT NULL, alias TEXT DEFAULT '',
            phone TEXT DEFAULT '', code TEXT DEFAULT '',
            cash_float REAL DEFAULT 0, active INTEGER DEFAULT 1,
            branch_id INTEGER,
            notes TEXT DEFAULT '', created_at TEXT DEFAULT '',
            code_changed_at TEXT DEFAULT ''
        );
        CREATE TABLE IF NOT EXISTS delivery_orders (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            order_no TEXT DEFAULT '', date TEXT DEFAULT '',
            customer_id INTEGER, customer_name TEXT DEFAULT '',
            phone TEXT DEFAULT '', address TEXT DEFAULT '',
            area TEXT DEFAULT '', status TEXT DEFAULT 'new',
            entered_by TEXT DEFAULT '', entered_at TEXT DEFAULT '',
            prepared_by TEXT DEFAULT '', prepared_at TEXT DEFAULT '',
            driver_id INTEGER, picked_at TEXT DEFAULT '',
            delivered_at TEXT DEFAULT '', delivery_fee REAL DEFAULT 0,
            payment_mode TEXT DEFAULT 'cod', subtotal REAL DEFAULT 0,
            total REAL DEFAULT 0, sale_id INTEGER, shift_id INTEGER,
            deliver_shift_id INTEGER,
            notes TEXT DEFAULT '', branch_id INTEGER,
            created_at TEXT DEFAULT '',
            FOREIGN KEY(customer_id) REFERENCES customers(id)
        );
        CREATE TABLE IF NOT EXISTS delivery_order_items (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            order_id INTEGER NOT NULL, drug_id INTEGER,
            batch_id INTEGER, pack_level TEXT DEFAULT 'box',
            qty_display REAL DEFAULT 0, qty_units INTEGER DEFAULT 0,
            unit_price REAL DEFAULT 0, line_total REAL DEFAULT 0,
            free_text TEXT DEFAULT '',
            FOREIGN KEY(order_id) REFERENCES delivery_orders(id)
        );
        CREATE TABLE IF NOT EXISTS delivery_cash (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            driver_id INTEGER NOT NULL, shift_id INTEGER,
            collected_cash REAL DEFAULT 0, float_returned REAL DEFAULT 0,
            counted_cash REAL DEFAULT 0, difference REAL DEFAULT 0,
            counted_by TEXT DEFAULT '', counted_at TEXT DEFAULT '',
            note TEXT DEFAULT ''
        );
        -- v6.75 (الحجز): كمية الطلبية اللي خرجت مع السواق بتتحجز، مش بتتباع.
        -- الحجز صف هنا بس — مفيش أي حركة في batches ولا stock_movements.
        CREATE TABLE IF NOT EXISTS delivery_reservations (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            order_id INTEGER NOT NULL, drug_id INTEGER NOT NULL,
            qty_units INTEGER NOT NULL DEFAULT 0,
            created_at TEXT DEFAULT '', created_by TEXT DEFAULT '',
            released_at TEXT DEFAULT '', release_reason TEXT DEFAULT ''
        );
        CREATE TABLE IF NOT EXISTS delivery_pickup_log (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            order_id INTEGER, driver_id INTEGER,
            ok INTEGER DEFAULT 0, reason TEXT DEFAULT '',
            ip TEXT DEFAULT '', created_at TEXT DEFAULT ''
        );
        -- v7.38 (قبول السواق): الطلبية اللي الصيدلي دخلها بتتعرض على
        -- موبايل السواق، وهو اللي بيقبلها. كل قبول/رفض بيتسجل هنا بالاسم
        -- والوقت — عشان يبان مين شاف الطلبية ومين سابها ومين خدها.
        CREATE TABLE IF NOT EXISTS delivery_offers (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            order_id INTEGER NOT NULL, driver_id INTEGER NOT NULL,
            action TEXT DEFAULT 'accepted',
            ip TEXT DEFAULT '', created_at TEXT DEFAULT '',
            UNIQUE(order_id, driver_id, action)
        );
        -- v2: optional forecast cache. Recompute-on-demand is the source of
        -- truth; this table only avoids recomputing for 60 drugs on every
        -- tab switch. Safe to delete at any time — it is rebuilt on demand.
        CREATE TABLE IF NOT EXISTS forecast_cache (
            drug_id INTEGER PRIMARY KEY,
            horizon_days INTEGER DEFAULT 30,
            predicted_daily REAL DEFAULT 0,
            predicted_total REAL DEFAULT 0,
            confidence INTEGER DEFAULT 0,
            computed_at TEXT DEFAULT '',
            FOREIGN KEY(drug_id) REFERENCES drugs(id)
        );
        """)
        self.conn.commit()
        # v4 migration: phone invoices + print queue. Safe on old DBs —
        # PRAGMA check first so re-running never errors or loses data.
        cols = [r[1] for r in self.conn.execute("PRAGMA table_info(sales)").fetchall()]
        if "source" not in cols:
            self.conn.execute("ALTER TABLE sales ADD COLUMN source TEXT DEFAULT 'pc'")
        if "printed_at" not in cols:
            self.conn.execute("ALTER TABLE sales ADD COLUMN printed_at TEXT DEFAULT ''")
        self.conn.commit()

    def _migrate_v5(self):
        """v5.0 production migration — additive only, safe on an existing
        pharmacy.db. Runs once; re-running is a no-op (checks first).
        1) Dated backup of the DB BEFORE any structural change.
        2) sales.client_ref (mobile idempotency key) + partial unique index.
        3) Unique invoice numbers: de-duplicate any existing duplicates
           (later copies renamed INV-…-DUP<id>), then a UNIQUE index so
           two sales can never share a number again."""
        cols = [r[1] for r in self.conn.execute("PRAGMA table_info(sales)").fetchall()]
        idx = [r["name"] for r in self.conn.execute(
            "SELECT name FROM sqlite_master WHERE type='index' AND tbl_name='sales'").fetchall()]
        needs = ("client_ref" not in cols
                 or "idx_sales_invoice_no" not in idx
                 or "idx_sales_client_ref" not in idx)
        if not needs:
            return
        # 1) backup first — sqlite3 backup API, verified copy.
        try:
            self.backup(suffix="_pre_migration_v5")
        except Exception:
            pass
        # 2) client_ref column (idempotency key for mobile retries).
        if "client_ref" not in cols:
            self.conn.execute("ALTER TABLE sales ADD COLUMN client_ref TEXT DEFAULT ''")
        # 3) de-duplicate invoice_no values before the unique index.
        dupes = self.conn.execute(
            "SELECT invoice_no FROM sales GROUP BY invoice_no HAVING COUNT(*)>1"
        ).fetchall()
        for (inv,) in dupes:
            rows = self.conn.execute(
                "SELECT id FROM sales WHERE invoice_no=? ORDER BY id", (inv,)).fetchall()
            for r in rows[1:]:
                self.conn.execute(
                    "UPDATE sales SET invoice_no=? WHERE id=?",
                    ("%s-DUP%d" % (inv, r["id"]), r["id"]))
        self.conn.execute(
            "CREATE UNIQUE INDEX IF NOT EXISTS idx_sales_invoice_no ON sales(invoice_no)")
        self.conn.execute(
            "CREATE UNIQUE INDEX IF NOT EXISTS idx_sales_client_ref "
            "ON sales(client_ref) WHERE client_ref <> ''")
        self.conn.commit()

    def _migrate_v5_5(self):
        """v5.5 invoice editing — additive only, safe on an existing
        pharmacy.db. Adds edited_at / edited_by to sales so an edited
        invoice keeps its number/date but shows it was changed, by
        whom and when. Re-running is a no-op."""
        cols = [r[1] for r in self.conn.execute("PRAGMA table_info(sales)").fetchall()]
        if "edited_at" not in cols:
            self.conn.execute("ALTER TABLE sales ADD COLUMN edited_at TEXT DEFAULT ''")
        if "edited_by" not in cols:
            self.conn.execute("ALTER TABLE sales ADD COLUMN edited_by TEXT DEFAULT ''")
        self.conn.commit()

    def _migrate_v5_7(self):
        """v5.7 review migration — additive only, safe on an existing
        pharmacy.db. Runs once (guarded by the v57_credit_fixed
        setting for the one-time data correction).
        1) shifts: expected_cash / counted_cash / difference columns
           for drawer reconciliation.
        2) expenses: shift_id column (expenses belong to a shift now).
        3) Credit-balance correction: before v5.7, create/edit added
           the FULL total to the customer balance even when part was
           already paid, and recorded paid=total on credit sales.
           For every still-completed credit sale with paid>0, subtract
           the recorded paid from the customer's balance (clamped at
           0) — the balance then equals total - paid, as it should.
           Returned sales are skipped: their reversal already removed
           the full total. Runs once, guarded by a settings flag."""
        cols = [r[1] for r in self.conn.execute("PRAGMA table_info(shifts)").fetchall()]
        for col in ("expected_cash", "counted_cash", "difference"):
            if col not in cols:
                self.conn.execute("ALTER TABLE shifts ADD COLUMN %s REAL DEFAULT 0" % col)
        cols = [r[1] for r in self.conn.execute("PRAGMA table_info(expenses)").fetchall()]
        if "shift_id" not in cols:
            self.conn.execute("ALTER TABLE expenses ADD COLUMN shift_id INTEGER")
        self.conn.commit()
        if self.get_setting("v57_credit_fixed") != "1":
            try:
                rows = self.conn.execute(
                    """SELECT customer_id, paid FROM sales
                    WHERE payment_method='credit' AND status='completed'
                    AND customer_id IS NOT NULL AND paid>0""").fetchall()
                for r in rows:
                    self.conn.execute(
                        """UPDATE customers SET balance=
                        MAX(0, balance-?) WHERE id=?""",
                        (float(r["paid"] or 0), r["customer_id"]))
                self.set_setting("v57_credit_fixed", "1")
            except Exception:
                pass
        # Initialise the invoice high-water file from the DB max so a
        # restore of an old backup cannot re-issue numbers.
        try:
            if not os.path.exists(self._invoice_counter_path()):
                row = self.conn.execute(
                    "SELECT MAX(CAST(SUBSTR(invoice_no,5) AS INTEGER)) m "
                    "FROM sales WHERE invoice_no LIKE 'INV-%'").fetchone()
                if row and row["m"]:
                    self._invoice_bump(int(row["m"]))
        except Exception:
            pass

    def _migrate_v6_2(self):
        """v6.2 audit fix (1B) — ADDITIVE index migration, safe on an
        existing pharmacy.db. CREATE INDEX IF NOT EXISTS is itself a
        no-op on re-run, so no guard flag is needed; every statement
        only adds an index, never changes data or schema. Tables are
        checked first so a damaged DB missing a table cannot break
        startup. Indexes:
          batches(drug_id, expiry, qty_units) — FEFO stock lookups
            and _drug_with_stock / low_stock / near_expiry scans.
          sales(date, status) — daily reports, sales_on(), history.
          sales(shift_id) — shift close / reconciliation.
          sale_items(sale_id) — invoice detail lines.
          drugs(trade_en, trade_ar, scientific) — name ordering and
            prefix search (note: LIKE '%...%' with a leading wildcard
            still cannot use an index; this helps ORDER BY trade_en
            and prefix matches).
          barcodes(drug_id) — reverse lookup drug -> barcodes.
          stock_movements(drug_id, created_at) — per-drug history."""
        tables = {r[0] for r in self.conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table'").fetchall()}
        have = {r[0] for r in self.conn.execute(
            "SELECT name FROM sqlite_master WHERE type='index'").fetchall()}
        wanted = [
            ("batches", "idx_batches_drug_expiry",
             "CREATE INDEX IF NOT EXISTS idx_batches_drug_expiry "
             "ON batches(drug_id, expiry, qty_units)"),
            ("sales", "idx_sales_date",
             "CREATE INDEX IF NOT EXISTS idx_sales_date "
             "ON sales(date, status)"),
            ("sales", "idx_sales_shift",
             "CREATE INDEX IF NOT EXISTS idx_sales_shift "
             "ON sales(shift_id)"),
            ("sale_items", "idx_sale_items_sale",
             "CREATE INDEX IF NOT EXISTS idx_sale_items_sale "
             "ON sale_items(sale_id)"),
            ("drugs", "idx_drugs_names",
             "CREATE INDEX IF NOT EXISTS idx_drugs_names "
             "ON drugs(trade_en, trade_ar, scientific)"),
            ("drugs", "idx_drugs_active_trade",
             "CREATE INDEX IF NOT EXISTS idx_drugs_active_trade "
             "ON drugs(active, trade_en)"),
            ("batches", "idx_batches_drug_qty",
             "CREATE INDEX IF NOT EXISTS idx_batches_drug_qty "
             "ON batches(drug_id, qty_units)"),
            # v7.12: فهرس يخلي جمع قيمة المخزون يقرا من الفهرس نفسه (covering)
            # بدل ما يروح للجدول لكل صنف — ١٠٠ ألف صنف بقت ~٤٠ مللي.
            ("batches", "idx_batches_drug_qty_cost",
             "CREATE INDEX IF NOT EXISTS idx_batches_drug_qty_cost "
             "ON batches(drug_id, qty_units, buy_price_unit)"),
            ("barcodes", "idx_barcodes_drug",
             "CREATE INDEX IF NOT EXISTS idx_barcodes_drug "
             "ON barcodes(drug_id)"),
            ("stock_movements", "idx_stock_movements_drug",
             "CREATE INDEX IF NOT EXISTS idx_stock_movements_drug "
             "ON stock_movements(drug_id, created_at)"),
        ]
        for table, name, sql in wanted:
            # Skip work already done: a repeat full DB() open must
            # stay as cheap as before this migration.
            if table in tables and name not in have:
                self.conn.execute(sql)
        self.conn.commit()

    def _migrate_roles_branches(self):
        """Additive only: branches, attendance, users.branch_id, shifts.branch_id.
        Existing rows keep branch_id NULL (= no branch).
        Before the FIRST time the columns are added, an integrity-checked
        copy of the database is saved in backups/ as *_pre_migration_branches.db
        (kept forever, never pruned). That file is the supported rollback:
        restore it (Settings > restore) together with the previous program
        version. Running the old program on a migrated database is only
        compatible, not safe once several branches are in use."""
        try:
            had = [r[1] for r in self.conn.execute("PRAGMA table_info(sales)").fetchall()]
            has_data = self.conn.execute("SELECT 1 FROM drugs LIMIT 1").fetchone() or \
                self.conn.execute("SELECT 1 FROM sales LIMIT 1").fetchone()
            if "branch_id" not in had and has_data and self.path not in (":memory:", ""):
                self.backup("_pre_migration_branches")
        except Exception:
            pass
        self.conn.execute("""CREATE TABLE IF NOT EXISTS shift_members (
            shift_id INTEGER NOT NULL, username TEXT NOT NULL, joined_at TEXT DEFAULT '',
            PRIMARY KEY (shift_id, username))""")
        # existing shifts: the opener is the (only) member
        self.conn.execute("""INSERT OR IGNORE INTO shift_members (shift_id, username, joined_at)
            SELECT id, cashier, opened_at FROM shifts WHERE cashier<>''""")
        self.conn.execute("""CREATE TABLE IF NOT EXISTS branches (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT UNIQUE NOT NULL, address TEXT DEFAULT '',
            active INTEGER DEFAULT 1, created_at TEXT DEFAULT '')""")
        self.conn.execute("""CREATE TABLE IF NOT EXISTS attendance (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            username TEXT NOT NULL, branch_id INTEGER,
            check_in TEXT NOT NULL, check_out TEXT DEFAULT '',
            note TEXT DEFAULT '', created_by TEXT DEFAULT '')""")
        # v7.34: attendance can be linked to the shift it was worked in.
        # Additive and idempotent. Old rows keep shift_id NULL (= not linked,
        # the roster still derives them by time overlap, exactly as before).
        acols0 = [r[1] for r in self.conn.execute("PRAGMA table_info(attendance)").fetchall()]
        if "shift_id" not in acols0:
            self.conn.execute("ALTER TABLE attendance ADD COLUMN shift_id INTEGER")
        for table in ("batches", "sales", "expenses", "purchases", "stock_movements", "customer_payments"):
            cols = [r[1] for r in self.conn.execute("PRAGMA table_info(%s)" % table).fetchall()]
            if "branch_id" not in cols:
                self.conn.execute("ALTER TABLE %s ADD COLUMN branch_id INTEGER" % table)
        # stock movements follow their batch's branch (no call-site changes)
        self.conn.execute("""CREATE TRIGGER IF NOT EXISTS trg_stock_mov_branch
            AFTER INSERT ON stock_movements WHEN NEW.batch_id IS NOT NULL
            BEGIN UPDATE stock_movements SET branch_id=
              (SELECT branch_id FROM batches WHERE id=NEW.batch_id) WHERE id=NEW.id; END""")
        for table in ("users", "shifts", "customers"):
            cols = [r[1] for r in self.conn.execute("PRAGMA table_info(%s)" % table).fetchall()]
            if "branch_id" not in cols:
                self.conn.execute("ALTER TABLE %s ADD COLUMN branch_id INTEGER" % table)
        # owner activity log: audit_log gets who/where/what-changed columns
        acols = [r[1] for r in self.conn.execute("PRAGMA table_info(audit_log)").fetchall()]
        for col, typ in (("source", "TEXT DEFAULT ''"), ("role", "TEXT DEFAULT ''"),
                         ("entity", "TEXT DEFAULT ''"), ("entity_id", "TEXT DEFAULT ''"),
                         ("branch_id", "INTEGER"), ("shift_id", "INTEGER"),
                         ("before_json", "TEXT DEFAULT ''"), ("after_json", "TEXT DEFAULT ''")):
            if col not in acols:
                self.conn.execute("ALTER TABLE audit_log ADD COLUMN %s %s" % (col, typ))
        # system log: errors, updates, startup, migrations (no staff activity here)
        self.conn.execute("""CREATE TABLE IF NOT EXISTS system_log (
            id INTEGER PRIMARY KEY AUTOINCREMENT, created_at TEXT DEFAULT '',
            level TEXT DEFAULT 'info', component TEXT DEFAULT '', event TEXT DEFAULT '',
            message TEXT DEFAULT '', detail TEXT DEFAULT '', app_version TEXT DEFAULT '')""")
        self.conn.execute("CREATE INDEX IF NOT EXISTS idx_audit_created ON audit_log(created_at)")
        self.conn.execute("CREATE INDEX IF NOT EXISTS idx_audit_entity ON audit_log(entity, entity_id)")
        self.conn.execute("CREATE INDEX IF NOT EXISTS idx_system_created ON system_log(created_at)")
        # history cannot be edited in place (rows are only ever added, or aged out)
        for t in ("audit_log", "system_log"):
            self.conn.execute("""CREATE TRIGGER IF NOT EXISTS trg_%s_no_update BEFORE UPDATE ON %s
                BEGIN SELECT RAISE(ABORT, 'log rows are append-only'); END""" % (t, t))
        # ...and cannot be deleted by anyone (app code, a staff session, any SQL on
        # this connection) until they are older than the retention window. Only
        # the age-based prune can remove rows, and only aged-out ones.
        for t, days in (("audit_log", 730), ("system_log", 365)):
            self.conn.execute("""CREATE TRIGGER IF NOT EXISTS trg_%s_no_delete BEFORE DELETE ON %s
                WHEN OLD.created_at='' OR OLD.created_at >= strftime('%%Y-%%m-%%dT%%H:%%M:%%S','now','localtime','-%d days')
                BEGIN SELECT RAISE(ABORT, 'log rows cannot be deleted before retention ends'); END""" % (t, t, days))
        self.conn.commit()

    # ---------- branch scope ----------
    # scope_branch: None = every branch (admin "all", or no branches at all);
    # an int = only that branch's stock / sales / expenses / purchases.
    # scope_user: when set (employees) sales and expenses are limited to
    # that user's own rows.
    scope_branch = None
    scope_user = None

    def set_scope(self, branch_id=None, user=None):
        self.scope_branch = int(branch_id) if branch_id is not None else None
        self.scope_user = user or None

    def scope_for_user(self, username, own_only=True):
        """(branch_id, user) scope for a logged-in account. Employees are
        fixed to their branch (-1 = branches exist but none assigned, so
        nothing is visible or sellable) and, if own_only, to their own sales."""
        role = self.user_role(username)
        bid = self.user_branch_id(username)
        has_branches = bool(self.conn.execute("SELECT 1 FROM branches").fetchone())
        if role == "cashier":
            if bid is None and has_branches:
                bid = -1
            return bid, (username if own_only else None)
        return bid, None

    def _check_customer_branch(self, row):
        """A customer (and balance) belongs to one branch; a scoped user
        cannot use another branch's customer. branch NULL = shared walk-in."""
        sb = self.scope_branch
        if sb is not None and row["branch_id"] is not None and row["branch_id"] != sb:
            raise ValueError("العميل غير موجود")

    def _bsql(self, a=""):
        if self.scope_branch is None:
            return ""
        return " AND %sbranch_id=%d" % (a, self.scope_branch)

    def _scope_user_value(self):
        """قيمة المستخدم المحصور — بتتنادى من SQLite كدالة، مش كنص."""
        return self.scope_user

    def _ssql(self, a=""):
        """sales scope: branch + (employee) own sales"""
        out = self._bsql(a)
        if self.scope_user:
            out += " AND %scashier=scope_user()" % a
        return out

    def _esql(self, a=""):
        out = self._bsql(a)
        if self.scope_user:
            out += " AND %suser=scope_user()" % a
        return out

    def _wb(self):
        """branch id for a new stock/sale/expense row."""
        if self.scope_branch == -1:
            raise ValueError("لم يتم تعيين فرع لحسابك. راجع المدير")
        if self.scope_branch is not None:
            return self.scope_branch
        act = [r[0] for r in self.conn.execute(
            "SELECT id FROM branches WHERE active=1 ORDER BY id").fetchall()]
        if not act:
            return None
        if len(act) == 1:
            return act[0]
        raise ValueError("اختر الفرع أولاً")

    # ---------- roles / branches / attendance ----------
    def user_role(self, username):
        r = self.conn.execute("SELECT role FROM users WHERE username=?", (username,)).fetchone()
        return r["role"] if r else None

    def _require_admin(self, actor):
        if self.user_role(actor) != "admin":
            raise PermissionError("هذه العملية للمدير فقط")

    def _guard_admin(self):
        """v6.89: نفس حماية المدير، بس من غير ما تعطّل الاختبارات أو المزامنة.

        الحماية دي بتقفل الباب اللي كان مفتوح: كاشير فاتح Python console
        كان يقدر ينادي دوال قاعدة البيانات مباشرة ويغيّر سعر أو صنف، مع إن
        الشاشة بتمنعه. القاعدة: لو فيه مستخدم معروف مسجّل في self.actor وهو
        مش مدير → العملية تترفض. لو مفيش مستخدم معروف (اختبار، سكربت صيانة)
        مفيش حاجة نقارن بيها، فبنسيبها زي ما هي.
        """
        who = (getattr(self, "actor", "") or "").strip()
        if not who:
            return
        if self.user_role(who) != "admin":
            raise PermissionError("هذه العملية للمدير فقط")

    def list_users(self, actor):
        self._require_admin(actor)
        return [dict(r) for r in self.conn.execute(
            "SELECT id, username, role, full_name, branch_id FROM users ORDER BY username").fetchall()]

    def list_branches(self, active_only=False):
        q = "SELECT * FROM branches" + (" WHERE active=1" if active_only else "") + " ORDER BY name"
        return [dict(r) for r in self.conn.execute(q).fetchall()]

    def add_branch(self, actor, name, address=""):
        self._require_admin(actor)
        name = (name or "").strip()
        if not name:
            raise ValueError("اسم الفرع مطلوب")
        first = not self.conn.execute("SELECT 1 FROM branches").fetchone()
        try:
            c = self.conn.execute("INSERT INTO branches (name, address, active, created_at) VALUES (?,?,1,?)",
                                  (name, (address or "").strip(), _now()))
        except sqlite3.IntegrityError:
            raise ValueError("يوجد فرع بنفس الاسم")
        if first:
            # all existing stock / sales / expenses / purchases / shifts belong to the first branch
            for t in ("batches", "sales", "expenses", "purchases", "stock_movements", "shifts", "customer_payments"):
                self.conn.execute("UPDATE %s SET branch_id=? WHERE branch_id IS NULL" % t, (c.lastrowid,))
            # customers (and their balances) belong to a branch too; the
            # shared walk-in customer stays global
            self.conn.execute("UPDATE customers SET branch_id=? WHERE branch_id IS NULL AND name<>?",
                              (c.lastrowid, "عميل نقدي"))
        self._audit_row(actor, "branch_add", name, entity="branch", entity_id=c.lastrowid,
                        after={"name": name, "address": (address or "").strip(), "adopted_existing_data": bool(first)},
                        branch_id=c.lastrowid)
        self.conn.commit()
        return c.lastrowid

    def set_branch_active(self, actor, branch_id, active):
        self._require_admin(actor)
        _old = self.conn.execute("SELECT name, active FROM branches WHERE id=?", (branch_id,)).fetchone()
        self.conn.execute("UPDATE branches SET active=? WHERE id=?", (1 if active else 0, branch_id))
        self._audit_row(actor, "branch_toggle", _old["name"] if _old else str(branch_id), entity="branch",
                        entity_id=branch_id, before={"active": _old["active"] if _old else None},
                        after={"active": 1 if active else 0}, branch_id=branch_id)
        self.conn.commit()

    def set_user_branch(self, actor, username, branch_id):
        self._require_admin(actor)
        if branch_id is not None and not self.conn.execute(
                "SELECT 1 FROM branches WHERE id=?", (branch_id,)).fetchone():
            raise ValueError("الفرع غير موجود")
        _old_b = self.user_branch_id(username)
        self.conn.execute("UPDATE users SET branch_id=? WHERE username=?", (branch_id, username))
        self._audit_row(actor, "user_branch", "%s: %s -> %s" % (username, _old_b, branch_id), entity="user",
                        entity_id=username, before={"branch_id": _old_b}, after={"branch_id": branch_id},
                        branch_id=branch_id)
        self.conn.commit()

    def user_branch_id(self, username):
        r = self.conn.execute("SELECT branch_id FROM users WHERE username=?", (username,)).fetchone()
        return r["branch_id"] if r else None

    def attendance_open_for(self, username):
        r = self.conn.execute(
            "SELECT * FROM attendance WHERE username=? AND check_out='' ORDER BY id DESC LIMIT 1",
            (username,)).fetchone()
        return dict(r) if r else None

    def check_in(self, username):
        """An employee records their own attendance. One open record at a time."""
        if self.user_role(username) is None:
            raise ValueError("المستخدم غير موجود")
        if self.attendance_open_for(username):
            raise ValueError("تم تسجيل الحضور بالفعل، سجّل الانصراف أولاً")
        sh = self.open_shift_for(username)
        c = self.conn.execute(
            "INSERT INTO attendance (username, branch_id, check_in, created_by, shift_id) VALUES (?,?,?,?,?)",
            (username, self.user_branch_id(username), _now(), username, sh["id"] if sh else None))
        self._audit_row(username, "attendance_in", "", entity="attendance", entity_id=c.lastrowid,
                        shift_id=sh["id"] if sh else None)
        self.conn.commit()
        return c.lastrowid

    def _link_open_attendance(self, username, shift_id):
        """v7.34: an attendance row that is open (no check-out yet) and not
        linked gets the shift the person just opened or joined. Rows that
        are already linked, closed, or manual are never touched."""
        self.conn.execute(
            "UPDATE attendance SET shift_id=? WHERE username=? AND check_out='' AND shift_id IS NULL",
            (shift_id, username))

    def check_out(self, username):
        row = self.attendance_open_for(username)
        if not row:
            raise ValueError("لا يوجد حضور مفتوح لتسجيل الانصراف")
        self.conn.execute("UPDATE attendance SET check_out=? WHERE id=?", (_now(), row["id"]))
        self._audit_row(username, "attendance_out", "", entity="attendance", entity_id=row["id"],
                        before={"check_in": row["check_in"]})
        self.conn.commit()
        return row["id"]

    @staticmethod
    def _parse_dt(value, label):
        value = (value or "").strip().replace("T", " ")
        for fmt in ("%Y-%m-%d %H:%M", "%Y-%m-%d %H:%M:%S"):
            try:
                return datetime.strptime(value, fmt)
            except ValueError:
                pass
        raise ValueError("%s: اكتب التاريخ والوقت بالشكل 2026-11-25 09:00" % label)

    def attendance_add_manual(self, actor, username, check_in, check_out, note=""):
        """Admin records a shift/attendance for an employee."""
        self._require_admin(actor)
        if self.user_role(username) is None:
            raise ValueError("المستخدم غير موجود")
        a = self._parse_dt(check_in, "وقت الحضور")
        b = self._parse_dt(check_out, "وقت الانصراف") if (check_out or "").strip() else None
        if b is not None and b <= a:
            raise ValueError("وقت الانصراف يجب أن يكون بعد الحضور")
        c = self.conn.execute(
            "INSERT INTO attendance (username, branch_id, check_in, check_out, note, created_by) VALUES (?,?,?,?,?,?)",
            (username, self.user_branch_id(username), a.isoformat(timespec="seconds"),
             b.isoformat(timespec="seconds") if b else "", (note or "").strip(), actor))
        self._audit_row(actor, "attendance_manual", username, entity="attendance", entity_id=c.lastrowid,
                        after={"employee": username, "check_in": a.isoformat(timespec="seconds"),
                               "check_out": b.isoformat(timespec="seconds") if b else "", "note": (note or "").strip()})
        self.conn.commit()
        return c.lastrowid

    def on_duty(self, branch_id=None):
        """v7.22: مين على رأس العمل دلوقتي — سجلات الحضور المفتوحة بس.

        قراءة فقط. branch_id=None يعني كل الفروع (المدير)، وأي رقم يعني
        الفرع ده بس. المدة بالدقايق من وقت الحضور لحد دلوقتي.
        """
        q = ("SELECT a.id, a.username, a.branch_id, a.check_in,"
             " COALESCE(u.full_name,'') AS full_name, COALESCE(u.role,'') AS role,"
             " COALESCE(b.name,'') AS branch_name"
             " FROM attendance a"
             " LEFT JOIN users u ON u.username=a.username"
             " LEFT JOIN branches b ON b.id=a.branch_id"
             " WHERE a.check_out=''")
        args = []
        if branch_id is not None:
            q += " AND a.branch_id=?"
            args.append(int(branch_id))
        rows = []
        now = datetime.now()
        for r in self.conn.execute(q + " ORDER BY a.check_in", args).fetchall():
            d = dict(r)
            try:
                d["minutes"] = max(0, int((now - datetime.fromisoformat(d["check_in"])).total_seconds() // 60))
            except (ValueError, TypeError):
                d["minutes"] = None
            rows.append(d)
        return rows

    def attendance_report(self, actor, date_from, date_to, username=None):
        """Admin: anyone (or all). Anyone else: only their own rows."""
        if self.user_role(actor) != "admin":
            username = actor
        d1 = self._parse_dt(date_from + " 00:00", "من")
        d2 = self._parse_dt(date_to + " 23:59", "إلى")
        q = ("SELECT a.*, b.name AS branch_name FROM attendance a LEFT JOIN branches b ON b.id=a.branch_id "
             "WHERE a.check_in>=? AND a.check_in<=?")
        args = [d1.isoformat(timespec="seconds"), d2.isoformat(timespec="seconds")]
        if username:
            q += " AND a.username=?"
            args.append(username)
        rows = []
        for r in self.conn.execute(q + " ORDER BY a.check_in DESC", args).fetchall():
            d = dict(r)
            try:
                end = datetime.fromisoformat(d["check_out"]) if d["check_out"] else None
                d["hours"] = round((end - datetime.fromisoformat(d["check_in"])).total_seconds() / 3600, 2) if end else None
            except ValueError:
                d["hours"] = None
            rows.append(d)
        return rows

    # ---------- v7.28: ملخّص فترة الحضور لكل موظف ----------
    def attendance_totals(self, actor, date_from, date_to, username=None):
        """ملخّص فترة الحضور: صف لكل موظف + إجمالي الفترة.

        قراءة فقط، ومابيغيّرش أي سجل حضور. نفس فلترة attendance_report
        بالظبط: الصفوف اللي وقت حضورها جوه الفترة. الوردية اللي بتعدّي
        نص الليل بتتحسب كلها على يوم حضورها، مش مقصوصة على الفترة —
        عشان مجموع الساعات يطابق اللي الشاشة بتعرضه صف صف.
        """
        rows = self.attendance_report(actor, date_from, date_to, username)
        people = {}
        for r in rows:
            name = r.get("username") or ""
            p = people.setdefault(name, {
                "username": name,
                "full_name": r.get("full_name") or name,
                "branches": [],
                "days": set(),
                "hours": 0.0,
                "open": 0,
                "rows": 0,
            })
            if r.get("branch_name") and r["branch_name"] not in p["branches"]:
                p["branches"].append(r["branch_name"])
            day = (r.get("check_in") or "")[:10]
            if day:
                p["days"].add(day)
            p["rows"] += 1
            if r.get("hours") is None:
                p["open"] += 1
            else:
                p["hours"] = round(p["hours"] + float(r["hours"]), 2)
        out = []
        for p in people.values():
            out.append({
                "username": p["username"],
                "full_name": p["full_name"],
                "branches": p["branches"],
                "days": len(p["days"]),
                "hours": round(p["hours"], 2),
                "open": p["open"],
                "rows": p["rows"],
            })
        out.sort(key=lambda x: (-x["hours"], x["full_name"] or x["username"]))
        return {
            "rows": out,
            "total_hours": round(sum(x["hours"] for x in out), 2),
            "total_days": sum(x["days"] for x in out),
            "open": sum(x["open"] for x in out),
            "people": len(out),
        }

    # ---------- v7.25: المخزون غير المعيّن لفرع ----------
    def unassigned_stock_count(self):
        """عدد الأصناف اللي ليها مخزون فعلي ومش متعيّنة لفرع.

        قراءة فقط. الأصناف دي مابتفضلش ظاهرة للكاشير المحصور في فرع،
        فالرقم ده هو اللي بيتقال للمدير في شريط الحالة.
        """
        try:
            row = self.conn.execute(
                "SELECT COUNT(DISTINCT drug_id) AS c FROM batches"
                " WHERE branch_id IS NULL AND qty_units > 0").fetchone()
            return int(row["c"] or 0)
        except Exception:
            return 0

    def adopt_unassigned_stock(self, actor, branch_id):
        """ينقل المخزون غير المعيّن لفرع واحد — بضغطة المدير بس.

        مابيلمسش أي صف متعيّن لفرع بالفعل، ومابيلمسش المبيعات ولا المصاريف.
        بيرجع عدد الأصناف اللي اتنقلت (صفر لو مفيش حاجة). مفيش أي تنفيذ
        تلقائي: الدالة دي بتتنادى من زرار المدير بس.
        """
        self._require_admin(actor)
        try:
            branch_id = int(branch_id)
        except (TypeError, ValueError):
            raise ValueError("اختر الفرع أولاً")
        br = self.conn.execute("SELECT id, name FROM branches WHERE id=?", (branch_id,)).fetchone()
        if not br:
            raise ValueError("الفرع غير موجود")
        drugs = [r["drug_id"] for r in self.conn.execute(
            "SELECT DISTINCT drug_id FROM batches WHERE branch_id IS NULL AND qty_units > 0").fetchall()]
        if not drugs:
            return 0
        batch_ids = [r["id"] for r in self.conn.execute(
            "SELECT id FROM batches WHERE branch_id IS NULL").fetchall()]
        self.conn.execute("UPDATE batches SET branch_id=? WHERE branch_id IS NULL", (branch_id,))
        if batch_ids:
            q = "UPDATE stock_movements SET branch_id=? WHERE branch_id IS NULL AND batch_id IN (%s)" % (
                ",".join("?" * len(batch_ids)))
            self.conn.execute(q, [branch_id] + batch_ids)
        self._audit_row(actor, "adopt_unassigned_stock",
                        "drugs=%d branch=%s" % (len(drugs), br["name"]),
                        entity="branch", entity_id=branch_id,
                        after={"drugs": len(drugs), "branch_id": branch_id, "branch_name": br["name"]},
                        branch_id=branch_id)
        self.conn.commit()
        return len(drugs)

    def _migrate_v6_3(self):
        """v6.3 — additive only, safe on an existing pharmacy.db:
        drugs.discount_type ('none'|'percent'|'amount') +
        drugs.discount_value, and sale_items.line_discount (the
        per-line discount actually applied, so receipts, edits and
        profit all see it). Old rows get 'none'/0 — no sale changes."""
        cols = [r[1] for r in self.conn.execute("PRAGMA table_info(drugs)").fetchall()]
        if "discount_type" not in cols:
            self.conn.execute("ALTER TABLE drugs ADD COLUMN discount_type TEXT DEFAULT 'none'")
        if "discount_value" not in cols:
            self.conn.execute("ALTER TABLE drugs ADD COLUMN discount_value REAL DEFAULT 0")
        cols = [r[1] for r in self.conn.execute("PRAGMA table_info(sale_items)").fetchall()]
        if "line_discount" not in cols:
            self.conn.execute("ALTER TABLE sale_items ADD COLUMN line_discount REAL DEFAULT 0")
        self.conn.commit()

    def _migrate_step2(self):
        """STEP2 (2B) backfill — additive only, safe on an existing
        pharmacy.db. Runs once (guarded by the step2_returns_backfilled
        setting). Sales already marked 'returned' before sale_returns
        existed get one row each, with return_shift_id = the sale's
        ORIGINAL shift_id (best available attribution) so shift totals
        stay exactly as they were. Tables are created by init_schema;
        this only backfills the data."""
        if self.get_setting("step2_returns_backfilled") == "1":
            return
        try:
            rows = self.conn.execute(
                """SELECT s.* FROM sales s WHERE s.status='returned'
                AND NOT EXISTS (SELECT 1 FROM sale_returns sr
                                WHERE sr.sale_id=s.id)""").fetchall()
            for s in rows:
                self.conn.execute(
                    """INSERT INTO sale_returns (sale_id, invoice_no,
                    return_shift_id, cashier, returned_at, refund_method,
                    total_refunded, reason) VALUES (?,?,?,?,?,?,?,?)""",
                    (s["id"], s["invoice_no"], s["shift_id"], s["cashier"],
                     s["created_at"] or _now(), s["payment_method"],
                     _cash_refund(s), "إرجاع سابق (قبل سجل المرتجعات)"))
            self.set_setting("step2_returns_backfilled", "1")
            self.conn.commit()
        except Exception:
            try:
                self.conn.rollback()
            except Exception:
                pass


    def _migrate_v6_41(self):
        """v6.41 — master data and invoice money (additive, idempotent).

        New: item_locations (a parent/child place tree: shelf / drawer /
        box), dosages (the dosage master: Arabic + English name and the
        dosage values the receipt can print), sales.discount_pct and
        sales.extra_discount (an invoice discount by percent, plus a
        separate extra discount, next to the existing fixed discount),
        and shifts.wallet_total (the e-wallet money that is not in the
        drawer, next to card_total).

        Nothing here rewrites an existing row: old invoices keep
        discount_pct = 0 and extra_discount = 0, so every historical
        total, profit and drawer figure stays exactly what it was."""
        c = self.conn.cursor()
        c.executescript("""
        CREATE TABLE IF NOT EXISTS item_locations (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            parent_id INTEGER,
            code TEXT DEFAULT '',
            name TEXT NOT NULL,
            sort INTEGER DEFAULT 0,
            active INTEGER DEFAULT 1,
            created_at TEXT DEFAULT ''
        );
        CREATE TABLE IF NOT EXISTS dosages (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            code TEXT DEFAULT '',
            name_ar TEXT DEFAULT '',
            name_en TEXT DEFAULT '',
            values_text TEXT DEFAULT '',
            created_at TEXT DEFAULT ''
        );
        """)

        def _cols(table):
            return [r[1] for r in self.conn.execute("PRAGMA table_info(%s)" % table).fetchall()]

        for col, decl in (("location_id", "INTEGER"),
                          ("dosage_id", "INTEGER"),
                          ("dosage_value", "TEXT DEFAULT ''")):
            if col not in _cols("drugs"):
                self.conn.execute("ALTER TABLE drugs ADD COLUMN %s %s" % (col, decl))
        for col, decl in (("discount_pct", "REAL DEFAULT 0"),
                          ("extra_discount", "REAL DEFAULT 0")):
            if col not in _cols("sales"):
                self.conn.execute("ALTER TABLE sales ADD COLUMN %s %s" % (col, decl))
        if "wallet_total" not in _cols("shifts"):
            self.conn.execute("ALTER TABLE shifts ADD COLUMN wallet_total REAL DEFAULT 0")
        self.conn.commit()

    def _migrate_v6_74(self):
        """v6.74: تعليم الطلبية إنها اتسوت مع السواق (settled_cash_id).

        إضافة أعمدة فقط على delivery_orders — عشان التسوية متحسبش نفس
        الطلبية مرتين، والطلبية اللي اتسلمت في وردية اتقفلت تفضل ظاهرة
        لحد ما تتسوى. مفيش أي تعديل على بيع أو مرتجع أو مبلغ قديم."""
        try:
            cols = [r[1] for r in self.conn.execute(
                "PRAGMA table_info(delivery_orders)").fetchall()]
        except Exception:
            return
        if not cols:
            return
        if "settled_cash_id" not in cols:
            self.conn.execute("ALTER TABLE delivery_orders ADD COLUMN settled_cash_id INTEGER")
        if "settled_at" not in cols:
            self.conn.execute("ALTER TABLE delivery_orders ADD COLUMN settled_at TEXT DEFAULT ''")
        self.conn.commit()

    def _migrate_v7_38(self):
        """v7.38: السواق بيشوف الطلبية ويقبلها من موبايله.

        إضافي بس: عمود accepted_at على delivery_orders (وقت القبول) وجدول
        delivery_offers (مين قبل ومين رفض). مفيش أي صف قديم اتغير، ومفيش
        أي رقم أو حساب اتحرك — الطلبيات القديمة accepted_at فاضي وبتفضل
        زي ما هي، والكاش لسه بيتحسب وقت التسليم.
        """
        try:
            cols = [r[1] for r in self.conn.execute(
                "PRAGMA table_info(delivery_orders)").fetchall()]
        except Exception:
            return
        if cols and "accepted_at" not in cols:
            self.conn.execute(
                "ALTER TABLE delivery_orders ADD COLUMN accepted_at TEXT DEFAULT ''")
        try:
            self.conn.execute(
                """CREATE TABLE IF NOT EXISTS delivery_offers (
                       id INTEGER PRIMARY KEY AUTOINCREMENT,
                       order_id INTEGER NOT NULL, driver_id INTEGER NOT NULL,
                       action TEXT DEFAULT 'accepted',
                       ip TEXT DEFAULT '', created_at TEXT DEFAULT '',
                       UNIQUE(order_id, driver_id, action))""")
        except Exception:
            pass
        self.conn.commit()

    def _migrate_v7_40(self):
        """v7.40: الطلبية بتروح لسواق فرعها اللي في شيفت بس.

        إضافي بس: عمود branch_id على delivery_drivers (فرع السواق، NULL =
        لسه ما اتعيّنش) وجدول delivery_driver_shifts (شيفت السواق: بدأ/قفل).
        مفيش صف قديم اتغيّر ومفيش رقم اتحرك: سواق من غير فرع بياخد طلبيات
        الفرع الوحيد لو الصيدلية على فرع واحد، وبيبان «غير معيّن» في الشاشة.
        """
        try:
            cols = [r[1] for r in self.conn.execute(
                "PRAGMA table_info(delivery_drivers)").fetchall()]
        except Exception:
            cols = []
        try:
            if cols and "branch_id" not in cols:
                self.conn.execute(
                    "ALTER TABLE delivery_drivers ADD COLUMN branch_id INTEGER")
            self.conn.execute(
                """CREATE TABLE IF NOT EXISTS delivery_driver_shifts (
                       id INTEGER PRIMARY KEY AUTOINCREMENT,
                       driver_id INTEGER NOT NULL, branch_id INTEGER,
                       started_at TEXT DEFAULT '', ended_at TEXT DEFAULT '',
                       start_ip TEXT DEFAULT '', end_ip TEXT DEFAULT '')""")
            self.conn.execute(
                "CREATE INDEX IF NOT EXISTS ix_driver_shifts_open"
                " ON delivery_driver_shifts(driver_id, ended_at)")
        except Exception:
            pass
        self.conn.commit()

    def _migrate_v7_41(self):
        """v7.41: فهارس المسارات الساخنة في الواجهة — فهارس بس، بلا أي
        تغيير في البيانات أو الأرقام.

        * sales(printed_at) جزئي على فواتير الموبايل المكتملة: عدّاد «غير
          مطبوعة» بيتنفّذ كل ٣ ثوانٍ من خيط الواجهة (main._live_tick)، وكان
          بيمسح جدول sales كله — ١٣ مللي على ١٢٠ ألف فاتورة وبيكبر مع كل
          فاتورة جديدة. بالفهرس بقى ١ مللي.
        * batches(expiry) جزئي على الكميات الموجودة: تنبيه الصلاحية بيتنادى
          في كل تحديث للوحة، وكان بيمسح كل التشغيلات ويرتّبها في temp B-tree
          حتى لما مفيش ولا تشغيلة قريبة الانتهاء. على كتالوج فيه نسبة قليلة
          قريبة الانتهاء الوقت بقى صفر تقريباً.
        * delivery_reservations(drug_id): قائمة النواقص بتحسب المحجوز لكل
          صنف؛ من غير الفهرس ده كل صنف بيمسح جدول الحجوزات كله.
        """
        try:
            tables = {r[0] for r in self.conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table'").fetchall()}
            have = {r[0] for r in self.conn.execute(
                "SELECT name FROM sqlite_master WHERE type='index'").fetchall()}
            wanted = [
                ("sales", "idx_sales_mobile_unprinted",
                 "CREATE INDEX IF NOT EXISTS idx_sales_mobile_unprinted "
                 "ON sales(printed_at) WHERE source='mobile' AND status='completed'"),
                ("batches", "idx_batches_expiry_live",
                 "CREATE INDEX IF NOT EXISTS idx_batches_expiry_live "
                 "ON batches(expiry) WHERE qty_units>0"),
                ("delivery_reservations", "idx_delivery_res_drug",
                 "CREATE INDEX IF NOT EXISTS idx_delivery_res_drug "
                 "ON delivery_reservations(drug_id)"),
            ]
            for table, name, sql in wanted:
                if table in tables and name not in have:
                    self.conn.execute(sql)
            self.conn.commit()
        except Exception:
            pass

    def _migrate_v6_82(self):
        """v6.82: كود السواق بيتخزن hash بدل النص (6 أرقام للأكواد الجديدة).

        الأكواد القديمة (4 أرقام) بتتحوّل hash في مكانها بنفس الكود —
        مش بنولّد كود جديد ومش بنوقف كود شغّال. السبب: البرنامج ممكن
        يتحدّث وطلبية مع سواق في الشارع، وكود بيقف في نص الشيفت بيضيّع
        طلبية. النص القديم بيتشال (ده اللي بيسدّ الثغرة)، والكود بيفضل
        شغّال زي ما هو، وشاشة السواقين بتنصح بكود جديد 6 أرقام لما
        الصيدلي يبقى فاضي.
        """
        try:
            cols = [r[1] for r in self.conn.execute(
                "PRAGMA table_info(delivery_drivers)").fetchall()]
        except Exception:
            return
        if not cols:
            return
        if "code_salt" not in cols:
            self.conn.execute(
                "ALTER TABLE delivery_drivers ADD COLUMN code_salt TEXT DEFAULT ''")
        if "code_hash" not in cols:
            self.conn.execute(
                "ALTER TABLE delivery_drivers ADD COLUMN code_hash TEXT DEFAULT ''")
        if "code_legacy" not in cols:
            self.conn.execute(
                "ALTER TABLE delivery_drivers ADD COLUMN code_legacy INTEGER DEFAULT 0")
        self.conn.commit()
        try:
            rows = self.conn.execute(
                "SELECT id, full_name, code FROM delivery_drivers"
                " WHERE COALESCE(code,'')<>'' AND COALESCE(code_hash,'')=''"
            ).fetchall()
        except Exception:
            return
        if not rows:
            return
        legacy = []
        for r in rows:
            code = str(r["code"] or "").strip()
            salt = secrets.token_bytes(16)
            dk = hashlib.pbkdf2_hmac("sha256", code.encode("utf-8"), salt, 120000)
            self.conn.execute(
                "UPDATE delivery_drivers SET code='', code_salt=?, code_hash=?,"
                " code_legacy=1, code_changed_at=? WHERE id=?",
                (salt.hex(), dk.hex(), datetime.now().isoformat(timespec="seconds"),
                 r["id"]))
            legacy.append(r["full_name"])
        self.conn.commit()
        try:
            self.set_setting("delivery_codes_legacy", "، ".join(legacy))
            self.audit("", "delivery_driver_code",
                       "hashed %d existing driver codes in place (4-digit kept working)"
                       % len(legacy))
        except Exception:
            pass

    def _migrate_v7_1(self):
        """v7.01: بندين ماليين كانوا بيتحسبوا في مكان وبيتسجلوا في مكان تاني.

        1) sales.delivery_fee — رسوم التوصيل كانت بتتحصّل من العميل وبتظهر
           على إيصال الطلبية وعلى شاشة الطلب، بس مش بتوصل للفاتورة ولا
           للتقارير، فدرج الشيفت يطلع زيادة بقيمة الرسوم.
        2) shifts.prepaid_total — الطلبية «المدفوعة مقدماً» كانت بتتسجل
           فاتورة كاش، فدرج الشيفت يطلع ناقص بقيمتها.

        إضافي بس: عمودين بقيمة افتراضية صفر، والبيانات القديمة ما بتتغيّرش
        (الفواتير القديمة رسومها صفر لأنها فعلاً متسجلتش). إعادة التشغيل
        مش بتعمل حاجة."""
        try:
            scols = [r[1] for r in self.conn.execute(
                "PRAGMA table_info(sales)").fetchall()]
        except Exception:
            return
        if "delivery_fee" not in scols:
            self.conn.execute(
                "ALTER TABLE sales ADD COLUMN delivery_fee REAL DEFAULT 0")
        try:
            hcols = [r[1] for r in self.conn.execute(
                "PRAGMA table_info(shifts)").fetchall()]
        except Exception:
            hcols = []
        if hcols and "prepaid_total" not in hcols:
            self.conn.execute(
                "ALTER TABLE shifts ADD COLUMN prepaid_total REAL DEFAULT 0")
        self.conn.commit()

    def _migrate_v7_3(self):
        """v7.3: الفلوس اللي بتدخل الدرج من غير فاتورة.

        1) customer_payments: عمود shift_id + method. الدفعة اللي عميل
           بيدفعها على حسابه كانت بتتسجل من غير وردية ومن غير طريقة دفع،
           فالتقفيلة مكانتش بتشوفها والدرج يطلع زيادة بقيمتها. الصفوف
           القديمة بتفضل زي ما هي، واللي من غير طريقة دفع بيتعامل كاش.
        2) prepaid_receipts: إيصال استلام لطلبية «مدفوعة مقدماً» وقت ما
           الفلوس تتقبض فعلاً (وقت الطلبية)، مش وقت التسليم.

        إضافي بس: جدول جديد وعمودين، والبيانات القديمة ما بتتغيّرش."""
        try:
            self.conn.execute(
                """CREATE TABLE IF NOT EXISTS prepaid_receipts (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    order_id INTEGER,
                    order_no TEXT DEFAULT '',
                    shift_id INTEGER,
                    kind TEXT DEFAULT 'in',
                    amount REAL DEFAULT 0,
                    method TEXT DEFAULT 'cash',
                    user TEXT DEFAULT '',
                    created_at TEXT DEFAULT '',
                    branch_id INTEGER
                )""")
        except Exception:
            pass
        try:
            cols = [r[1] for r in self.conn.execute(
                "PRAGMA table_info(customer_payments)").fetchall()]
        except Exception:
            cols = []
        if cols:
            if "shift_id" not in cols:
                self.conn.execute(
                    "ALTER TABLE customer_payments ADD COLUMN shift_id INTEGER")
            if "method" not in cols:
                self.conn.execute(
                    "ALTER TABLE customer_payments ADD COLUMN method TEXT DEFAULT 'cash'")
        self.conn.commit()

    def _migrate_v7_20(self):
        """v7.20: قفل الحساب بعد محاولات دخول خاطئة (Finding 4).

        القفل القديم كان لكل IP وفي الذاكرة: بيتبدأ من جديد مع كل إعادة
        تشغيل، وبيتلف على أي جهاز على الشبكة. القفل هنا لكل حساب، ومكتوب
        في قاعدة البيانات، فبيفضل بعد إعادة التشغيل.

        جدول جديد بس — مفيش أي تغيير في أي جدول موجود."""
        try:
            self.conn.execute("""CREATE TABLE IF NOT EXISTS login_lockouts (
                username TEXT PRIMARY KEY,
                fails INTEGER DEFAULT 0,
                locked_until REAL DEFAULT 0,
                updated_at TEXT DEFAULT ''
            )""")
            self.conn.commit()
        except Exception:
            pass

    def _migrate_v7_18(self):
        """v7.18: سلسلة هاش لسجل النشاط (Finding 16).

        المشكلة: صف في audit_log كان ممكن يتعدّل أو يتمسح من غير أثر.
        الحل: كل صف بياخد prev_hash وrow_hash، وrow_hash = sha256(prev_hash
        + بيانات الصف). أي تعديل أو حذف بيكسر السلسلة، وverify_audit_chain
        بيقول أول صف مكسور برقمه.

        إضافي بس: عمودين بقيمة افتراضية ''. الصفوف القديمة بتفضل زي ما هي
        وبتتعامل كـ«قبل السلسلة»، والسلسلة بتبدأ من أول صف جديد."""
        try:
            cols = [r[1] for r in self.conn.execute(
                "PRAGMA table_info(audit_log)").fetchall()]
            if cols and "prev_hash" not in cols:
                self.conn.execute(
                    "ALTER TABLE audit_log ADD COLUMN prev_hash TEXT DEFAULT ''")
            if cols and "row_hash" not in cols:
                self.conn.execute(
                    "ALTER TABLE audit_log ADD COLUMN row_hash TEXT DEFAULT ''")
            self.conn.commit()
        except Exception:
            pass

    def _migrate_v7_4(self):
        """v7.4: استرداد «المدفوع مقدماً» بيرجع بنفس طريقة القبض.

        1) delivery_orders.prepaid_method: الطلبية المدفوعة مقدماً بتعرف
           الفلوس جت إزاي (كاش / كارت / محفظة). الافتراضي كاش — الطلبيات
           القديمة كلها كانت كاش فعلياً، فمفيش رقم بيتغيّر.
        2) prepaid_receipts.note: سطر شرح على إيصال الاسترداد (مثلاً إن
           الإيصال الأصلي اتقبض في وردية تانية) عشان اللي بيقفل الوردية
           يفهم الفرق من غير ما يدوّر.

        إضافي بس: عمودين بقيمة افتراضية، والبيانات القديمة ما بتتغيّرش."""
        try:
            cols = [r[1] for r in self.conn.execute(
                "PRAGMA table_info(delivery_orders)").fetchall()]
            if cols and "prepaid_method" not in cols:
                self.conn.execute(
                    "ALTER TABLE delivery_orders ADD COLUMN prepaid_method TEXT DEFAULT 'cash'")
        except Exception:
            pass
        try:
            cols = [r[1] for r in self.conn.execute(
                "PRAGMA table_info(prepaid_receipts)").fetchall()]
            if cols and "note" not in cols:
                self.conn.execute(
                    "ALTER TABLE prepaid_receipts ADD COLUMN note TEXT DEFAULT ''")
        except Exception:
            pass
        self.conn.commit()

    def _migrate_v6_65(self):
        """v6.65: فروق الورديات — مين قفل الدرج، وبأي فرق، وليه.

        إضافة أعمدة فقط على shifts (closed_by, difference_note). بيانات
        الورديات القديمة تفضل زي ما هي (فاضية)، ومفيش أي تعديل على مبالغ
        أو فروق قديمة، ومفيش أي شطب تلقائي لأي عجز."""
        cols = [r[1] for r in self.conn.execute("PRAGMA table_info(shifts)").fetchall()]
        if "closed_by" not in cols:
            self.conn.execute("ALTER TABLE shifts ADD COLUMN closed_by TEXT DEFAULT ''")
        if "difference_note" not in cols:
            self.conn.execute("ALTER TABLE shifts ADD COLUMN difference_note TEXT DEFAULT ''")
        self.conn.commit()

    def shift_count_rules(self):
        """v6.65: قواعد عدّ الدرج لكل صيدلية.

        tolerance: أكبر فرق مسموح قبل ما يتسجل كفرق (0 = أي فرق يتحسب).
        reason_required: هل لازم يتكتب سبب لما الفرق يعدّي المسموح؟
        الاتنين مش بيغيروا أي مبلغ — الفرق بيتسجل زي ما هو، ومفيش شطب."""
        try:
            tol = float(str(self.get_setting("shift_count_tolerance", "0") or "0"))
        except (TypeError, ValueError):
            tol = 0.0
        if tol < 0:
            tol = 0.0
        req = str(self.get_setting("shift_diff_reason", "0") or "0") in ("1", "true", "True", "نعم")
        return _round(tol), req

    def shift_differences(self, limit=200):
        """v6.65: الورديات المقفولة وأصحابها وفروقها — للعرض والمراجعة."""
        rows = self.conn.execute(
            """SELECT id, cashier, closed_by, opened_at, closed_at, expected_cash,
                      counted_cash, difference, difference_note
               FROM shifts WHERE status='closed' AND closed_at<>''
               ORDER BY closed_at DESC, id DESC LIMIT ?""", (int(limit),)).fetchall()
        return [dict(r) for r in rows]

    def late_sales_for_shift(self, shift_id):
        """v7.11: فواتير اتكتبت بعد ما الوردية اتقفلت.

        السباق اللي ده بيوضحه: الموبايل بيبيع في نفس اللحظة اللي اللابتوب
        بيقفل فيها الوردية. الفاتورة بتتحفظ، بس فلوسها مش داخلة في الأرقام
        اللي اتخزنت للوردية وقت الإقفال — يعني الدرج اللي اتعد ما كانش
        فيه الفلوس دي. مش بنشطب ولا بنعدل حاجة: بنعرضها في سجل الورديات
        عشان تبان وتتحسب في الوردية اللي بعدها.
        """
        row = self.conn.execute(
            "SELECT closed_at FROM shifts WHERE id=?", (shift_id,)).fetchone()
        if not row or not row["closed_at"]:
            return []
        return [dict(r) for r in self.conn.execute(
            """SELECT id, invoice_no, total, payment_method, source, created_at
               FROM sales WHERE shift_id=? AND created_at>? ORDER BY id""",
            (shift_id, row["closed_at"])).fetchall()]

    def _migrate_v6_42(self):
        """v6.42 — sale units with their own conversion and price (additive).

        drug_units: a drug can have large / middle / small units, each with
        its own conversion factor (how many smallest units it contains) and
        its own sell price, instead of the automatic box/strip/pill split.
        sale_items.unit_label remembers the unit's name on the invoice, so a
        reprint still reads right after a unit is renamed or deleted.

        A drug with no drug_units rows behaves exactly as it did before."""
        c = self.conn.cursor()
        c.executescript("""
        CREATE TABLE IF NOT EXISTS drug_units (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            drug_id INTEGER NOT NULL,
            name TEXT NOT NULL DEFAULT '',
            factor INTEGER NOT NULL DEFAULT 1,
            sell_price REAL DEFAULT 0,
            sort INTEGER DEFAULT 0,
            active INTEGER DEFAULT 1,
            created_at TEXT DEFAULT ''
        );
        CREATE INDEX IF NOT EXISTS idx_drug_units_drug ON drug_units(drug_id);
        """)

        def _cols(table):
            return [r[1] for r in self.conn.execute("PRAGMA table_info(%s)" % table).fetchall()]

        if "unit_label" not in _cols("sale_items"):
            self.conn.execute("ALTER TABLE sale_items ADD COLUMN unit_label TEXT DEFAULT ''")
        self.conn.commit()

    # ---------- sale units with their own conversion and price (v6.42) ----------
    def drug_units(self, drug_id, active_only=True):
        """The drug's own sale units, smallest first."""
        sql = "SELECT * FROM drug_units WHERE drug_id=?"
        if active_only:
            sql += " AND active=1"
        rows = self.conn.execute(sql + " ORDER BY factor, sort, id", (drug_id,)).fetchall()
        return [dict(r) for r in rows]

    def _unit_inputs(self, name, factor, sell_price):
        name = str(name or "").strip()
        if not name:
            raise ValueError("اسم الوحدة مطلوب")
        try:
            factor = int(factor)
        except (TypeError, ValueError):
            raise ValueError("معامل التحويل يجب أن يكون عدداً صحيحاً")
        if factor < 1:
            raise ValueError("معامل التحويل يجب أن يكون 1 على الأقل")
        try:
            sell_price = float(sell_price or 0)
        except (TypeError, ValueError):
            raise ValueError("سعر بيع الوحدة غير صالح")
        if not math.isfinite(sell_price) or sell_price < 0:
            raise ValueError("سعر بيع الوحدة لا يمكن أن يكون سالباً")
        return name, factor, _round(sell_price)

    def add_drug_unit(self, drug_id, name, factor, sell_price):
        self._guard_admin()  # v7.27: admin-only surface
        """Add one of the drug's own sale units. factor = how many smallest
        units this unit holds (a box of 20 tablets -> 20)."""
        # v6.94: أسعار الوحدات للمدير بس — نفس قاعدة أسعار الأصناف.
        self._guard_admin()
        if not self.get_drug(drug_id):
            raise ValueError("الدواء غير موجود")
        name, factor, sell_price = self._unit_inputs(name, factor, sell_price)
        dup = self.conn.execute(
            "SELECT id FROM drug_units WHERE drug_id=? AND name=?", (drug_id, name)).fetchone()
        if dup:
            raise ValueError("توجد وحدة بنفس الاسم لهذا الصنف")
        cur = self.conn.execute(
            """INSERT INTO drug_units (drug_id, name, factor, sell_price, sort, active, created_at)
            VALUES (?,?,?,?,?,1,?)""",
            (drug_id, name, factor, sell_price, factor, _now()))
        uid = cur.lastrowid
        self._audit_row(self.actor, "drug_unit_added",
                        "%s: %s = %d × %.2f" % (drug_id, name, factor, sell_price),
                        entity="drug_unit", entity_id=uid,
                        after={"drug_id": drug_id, "name": name, "factor": factor,
                               "sell_price": sell_price})
        self.conn.commit()
        return uid

    def update_drug_unit(self, unit_id, name=None, factor=None, sell_price=None):
        self._guard_admin()  # v7.27: admin-only surface
        # v6.94: تغيير سعر وحدة = تغيير سعر بيع — للمدير بس.
        self._guard_admin()
        row = self.conn.execute("SELECT * FROM drug_units WHERE id=?", (unit_id,)).fetchone()
        if not row:
            raise ValueError("الوحدة غير موجودة")
        before = dict(row)
        new_name, new_factor, new_price = self._unit_inputs(
            before["name"] if name is None else name,
            before["factor"] if factor is None else factor,
            before["sell_price"] if sell_price is None else sell_price)
        dup = self.conn.execute(
            "SELECT id FROM drug_units WHERE drug_id=? AND name=? AND id<>?",
            (before["drug_id"], new_name, unit_id)).fetchone()
        if dup:
            raise ValueError("توجد وحدة بنفس الاسم لهذا الصنف")
        self.conn.execute(
            "UPDATE drug_units SET name=?, factor=?, sell_price=?, sort=? WHERE id=?",
            (new_name, new_factor, new_price, new_factor, unit_id))
        self._audit_row(self.actor, "drug_unit_updated",
                        "%s: %s = %d × %.2f" % (before["drug_id"], new_name, new_factor, new_price),
                        entity="drug_unit", entity_id=unit_id,
                        before={"name": before["name"], "factor": before["factor"],
                                "sell_price": before["sell_price"]},
                        after={"name": new_name, "factor": new_factor, "sell_price": new_price})
        self.conn.commit()
        return True

    def delete_drug_unit(self, unit_id):
        self._guard_admin()  # v7.27: admin-only surface
        """Delete one of the drug's own units. Invoices already sold keep
        their own unit_label, so old receipts never change."""
        # v6.94: حذف وحدة بيغيّر أسعار البيع المتاحة — للمدير بس.
        self._guard_admin()
        row = self.conn.execute("SELECT * FROM drug_units WHERE id=?", (unit_id,)).fetchone()
        if not row:
            raise ValueError("الوحدة غير موجودة")
        self.conn.execute("DELETE FROM drug_units WHERE id=?", (unit_id,))
        self._audit_row(self.actor, "drug_unit_deleted",
                        "%s: %s" % (row["drug_id"], row["name"]),
                        entity="drug_unit", entity_id=unit_id,
                        before={"drug_id": row["drug_id"], "name": row["name"],
                                "factor": row["factor"], "sell_price": row["sell_price"]})
        self.conn.commit()
        return True

    # ---------- master data: item locations (v6.41) ----------
    def locations(self, active_only=True):
        """Every place as a flat list, each row carrying its full path
        ("رف A / درج 2") and its depth, so a screen can show a tree and
        the drug form can offer one readable choice."""
        sql = "SELECT * FROM item_locations"
        if active_only:
            sql += " WHERE active=1"
        rows = [dict(r) for r in self.conn.execute(sql + " ORDER BY sort, name").fetchall()]
        by_id = {r["id"]: r for r in rows}
        for r in rows:
            parts, cur, guard = [], r, 0
            while cur is not None and guard < 20:
                parts.append(cur["name"])
                pid = cur.get("parent_id")
                cur = by_id.get(pid) if pid else None
                guard += 1
            r["path"] = " / ".join(reversed(parts))
            r["depth"] = len(parts) - 1
        return rows

    def location_path(self, loc_id):
        if not loc_id:
            return ""
        for r in self.locations(active_only=False):
            if r["id"] == loc_id:
                return r["path"]
        return ""

    def add_location(self, name, parent_id=None, code=""):
        self._guard_admin()  # v7.27: admin-only surface
        # v6.95: أماكن الأصناف صلاحية مدير في الشاشة — الحماية هنا كمان.
        self._guard_admin()
        name = (name or "").strip()
        if not name:
            raise ValueError("اسم المكان مطلوب")
        if parent_id:
            row = self.conn.execute(
                "SELECT id FROM item_locations WHERE id=?", (parent_id,)).fetchone()
            if not row:
                raise ValueError("المكان الأب غير موجود")
        cur = self.conn.execute(
            "INSERT INTO item_locations (parent_id, code, name, sort, created_at) VALUES (?,?,?,?,?)",
            (parent_id or None, (code or "").strip(), name, 0, _now()))
        self._audit_row(getattr(self, "actor", ""), "add_location", name,
                        entity="location", entity_id=cur.lastrowid)
        self.conn.commit()
        return cur.lastrowid

    def update_location(self, loc_id, name=None, code=None):
        self._guard_admin()  # v7.27: admin-only surface
        # v7.17: تعديل مكان كان مفتوح لأي مستخدم — الإضافة والحذف كانوا
        # محميين والتعديل لأ. تعديل مكان بيغيّر بيانات أساسية زي اسمه وكوده.
        self._guard_admin()
        row = self.conn.execute("SELECT * FROM item_locations WHERE id=?", (loc_id,)).fetchone()
        if not row:
            raise ValueError("المكان غير موجود")
        new_name = (row["name"] if name is None else (name or "").strip())
        if not new_name:
            raise ValueError("اسم المكان مطلوب")
        new_code = row["code"] if code is None else (code or "").strip()
        self.conn.execute("UPDATE item_locations SET name=?, code=? WHERE id=?",
                          (new_name, new_code, loc_id))
        self._audit_row(getattr(self, "actor", ""), "edit_location",
                        "%s -> %s" % (row["name"], new_name),
                        entity="location", entity_id=loc_id,
                        before={"name": row["name"], "code": row["code"]},
                        after={"name": new_name, "code": new_code})
        self.conn.commit()

    def delete_location(self, loc_id):
        self._guard_admin()  # v7.27: admin-only surface
        """A place is deleted only when it is empty: no sub-places and no
        drugs in it. Moving stock around is the user's decision, not a
        side effect of deleting a shelf."""
        # v6.95: أماكن الأصناف صلاحية مدير في الشاشة — الحماية هنا كمان.
        self._guard_admin()
        kids = self.conn.execute(
            "SELECT COUNT(*) n FROM item_locations WHERE parent_id=?", (loc_id,)).fetchone()["n"]
        if kids:
            raise ValueError("هذا المكان فيه أماكن فرعية — احذفها أو انقلها أولاً")
        used = self.conn.execute(
            "SELECT COUNT(*) n FROM drugs WHERE location_id=?", (loc_id,)).fetchone()["n"]
        if used:
            raise ValueError("هذا المكان فيه %d صنف — انقل الأصناف لمكان آخر أولاً" % used)
        cur = self.conn.execute("DELETE FROM item_locations WHERE id=?", (loc_id,))
        if cur.rowcount == 0:
            raise ValueError("المكان غير موجود")
        self._audit_row(getattr(self, "actor", ""), "delete_location", str(loc_id),
                        entity="location", entity_id=loc_id)
        self.conn.commit()

    def location_usage(self):
        """{location_id: drug count} for the tree screen."""
        rows = self.conn.execute(
            "SELECT location_id, COUNT(*) n FROM drugs WHERE location_id IS NOT NULL "
            "AND active=1 GROUP BY location_id").fetchall()
        return {r["location_id"]: int(r["n"]) for r in rows}

    def set_drug_location(self, drug_id, loc_id):
        self._guard_admin()  # v7.27: admin-only surface
        # v6.95: أماكن الأصناف صلاحية مدير في الشاشة — الحماية هنا كمان.
        self._guard_admin()
        self.conn.execute("UPDATE drugs SET location_id=? WHERE id=?",
                          (loc_id or None, drug_id))
        self._drugs_ver = getattr(self, "_drugs_ver", 0) + 1
        self._audit_row(getattr(self, "actor", ""), "set_drug_location",
                        "drug %s -> %s" % (drug_id, loc_id or "-"),
                        entity="drug", entity_id=drug_id)
        self.conn.commit()

    # ---------- master data: dosages (v6.41) ----------
    def dosages(self):
        return [dict(r) for r in self.conn.execute(
            "SELECT * FROM dosages ORDER BY name_ar, name_en").fetchall()]

    def dosage_values(self, dosage_id):
        for d in self.dosages():
            if d["id"] == dosage_id:
                return [v for v in (d["values_text"] or "").split("\n") if v.strip()]
        return []

    def add_dosage(self, code="", name_ar="", name_en="", values_text=""):
        self._guard_admin()  # v7.27: admin-only surface
        # v6.95: الجرعات صلاحية مدير في الشاشة — الحماية هنا كمان.
        self._guard_admin()
        name_ar = (name_ar or "").strip()
        name_en = (name_en or "").strip()
        if not name_ar and not name_en:
            raise ValueError("اسم الجرعة مطلوب (عربي أو إنجليزي)")
        cur = self.conn.execute(
            "INSERT INTO dosages (code, name_ar, name_en, values_text, created_at) VALUES (?,?,?,?,?)",
            ((code or "").strip(), name_ar, name_en, (values_text or "").strip(), _now()))
        self._audit_row(getattr(self, "actor", ""), "add_dosage", name_ar or name_en,
                        entity="dosage", entity_id=cur.lastrowid)
        self.conn.commit()
        return cur.lastrowid

    def update_dosage(self, dosage_id, code=None, name_ar=None, name_en=None, values_text=None):
        self._guard_admin()  # v7.27: admin-only surface
        # v7.17: نفس الفجوة — إضافة الجرعة وحذفها محميين والتعديل مكانش.
        self._guard_admin()
        row = self.conn.execute("SELECT * FROM dosages WHERE id=?", (dosage_id,)).fetchone()
        if not row:
            raise ValueError("الجرعة غير موجودة")
        vals = (row["code"] if code is None else (code or "").strip(),
                row["name_ar"] if name_ar is None else (name_ar or "").strip(),
                row["name_en"] if name_en is None else (name_en or "").strip(),
                row["values_text"] if values_text is None else (values_text or "").strip())
        if not vals[1] and not vals[2]:
            raise ValueError("اسم الجرعة مطلوب (عربي أو إنجليزي)")
        self.conn.execute(
            "UPDATE dosages SET code=?, name_ar=?, name_en=?, values_text=? WHERE id=?",
            vals + (dosage_id,))
        self._audit_row(getattr(self, "actor", ""), "edit_dosage", str(dosage_id),
                        entity="dosage", entity_id=dosage_id,
                        before={"name_ar": row["name_ar"], "name_en": row["name_en"]},
                        after={"name_ar": vals[1], "name_en": vals[2]})
        self.conn.commit()

    def delete_dosage(self, dosage_id):
        self._guard_admin()  # v7.27: admin-only surface
        # v6.95: الجرعات صلاحية مدير في الشاشة — الحماية هنا كمان.
        self._guard_admin()
        used = self.conn.execute(
            "SELECT COUNT(*) n FROM drugs WHERE dosage_id=?", (dosage_id,)).fetchone()["n"]
        if used:
            raise ValueError("هذه الجرعة مستخدمة في %d صنف — غيّرها في الأصناف أولاً" % used)
        cur = self.conn.execute("DELETE FROM dosages WHERE id=?", (dosage_id,))
        if cur.rowcount == 0:
            raise ValueError("الجرعة غير موجودة")
        self._audit_row(getattr(self, "actor", ""), "delete_dosage", str(dosage_id),
                        entity="dosage", entity_id=dosage_id)
        self.conn.commit()

    def _check_master_refs(self, fields):
        """A drug may only point at a place / dosage that exists."""
        loc = fields.get("location_id")
        if loc:
            if not self.conn.execute("SELECT 1 FROM item_locations WHERE id=?", (loc,)).fetchone():
                raise ValueError("المكان المختار غير موجود")
        dos = fields.get("dosage_id")
        if dos:
            if not self.conn.execute("SELECT 1 FROM dosages WHERE id=?", (dos,)).fetchone():
                raise ValueError("الجرعة المختارة غير موجودة")

    def _attach_master_data(self, dicts):
        """Attach the place path, the dosage label and the drug's own sale
        units to drug dicts so the screens never have to look them up one
        row at a time."""
        if not dicts:
            return dicts
        locs = {r["id"]: r["path"] for r in self.locations(active_only=False)}
        doses = {d["id"]: (d["name_ar"] or d["name_en"]) for d in self.dosages()}
        units_by_drug = {}
        for r in self.conn.execute(
                "SELECT * FROM drug_units WHERE active=1 ORDER BY factor, sort, id").fetchall():
            units_by_drug.setdefault(r["drug_id"], []).append(dict(r))
        for d in dicts:
            d["location_path"] = locs.get(d.get("location_id"), "")
            d["dosage_label"] = doses.get(d.get("dosage_id"), "")
            d["units"] = units_by_drug.get(d.get("id"), [])
        return dicts

    # ---------- invoice money (v6.41) ----------
    @staticmethod
    def _sale_totals(subtotal, discount=0.0, discount_pct=0.0, extra_discount=0.0):
        """One formula for every sale path: a fixed invoice discount, a
        percentage of the subtotal, and a separate extra discount. The
        percentage is taken on the subtotal (before any discount), the
        three are additive, and the total can never go below zero.
        Returns (discount, discount_pct, extra_discount, pct_amount, total)."""
        try:
            discount = float(discount or 0)
            discount_pct = float(discount_pct or 0)
            extra_discount = float(extra_discount or 0)
        except (TypeError, ValueError):
            raise ValueError("خصم غير صالح")
        for value in (discount, discount_pct, extra_discount):
            if not math.isfinite(value) or value < 0:
                raise ValueError("الخصم لا يمكن أن يكون سالباً")
        if discount_pct > 100:
            raise ValueError("نسبة الخصم يجب أن تكون بين 0 و 100%")
        subtotal = float(subtotal or 0)
        pct_amount = _round(subtotal * discount_pct / 100.0)
        total_disc = _round(discount + pct_amount + extra_discount)
        if total_disc > subtotal + 0.005:
            raise ValueError("إجمالي الخصم أكبر من المجموع الفرعي")
        total = _round(max(0.0, subtotal - total_disc))
        return _round(discount), _round(discount_pct), _round(extra_discount), pct_amount, total

    def preview_edit_totals(self, sale, items, discount=0.0):
        """v7.00: نفس حساب الاعتماد بالظبط، قبل ما المدير يوافق.

        شاشة تعديل الفاتورة كانت بتحسب «الإجمالي الجديد» و«الفرق» كـ
        (المجموع − الخصم) بس، من غير نسبة الخصم ولا الخصم الإضافي
        المحفوظين على الفاتورة — والاعتماد نفسه بيحتفظ بيهم (v6.41)،
        فالرقم اللي المدير كان بيوافق عليه مش الرقم اللي بيتحفظ. مثال:
        فاتورة 1000 بنسبة 10% = 900، لو أضفت صنف بـ50 الشاشة كانت
        تقول «الفرق 150 يُحصَّل من العميل» واللي بيتحفظ فعلاً 50 —
        الكاشير يحصّل زيادة 100.

        الدالة دي بتحسب بالمعادلة الوحيدة (_sale_totals) بنفس النسبة
        والخصم الإضافي، فالعرض والاعتماد يبقوا رقم واحد."""
        if not sale:
            raise ValueError("الفاتورة غير موجودة")
        lines, subtotal = self._validate_sale_lines(items)
        pct = float(sale.get("discount_pct") or 0) if "discount_pct" in sale else 0.0
        extra = float(sale.get("extra_discount") or 0) if "extra_discount" in sale else 0.0
        discount, pct, extra, pct_amount, total = self._sale_totals(
            subtotal, discount, pct, extra)
        old_total = _round(float(sale.get("total") or 0))
        return {"subtotal": _round(subtotal), "discount": discount,
                "discount_pct": pct, "extra_discount": extra,
                "pct_amount": pct_amount, "total": total,
                "old_total": old_total,
                "difference": _round(total - old_total)}

    @staticmethod
    def sale_discount_total(sale):
        """Total discount of a sale row (fixed + percent + extra), for
        receipts and reports that must show one number."""
        sub = float(sale["subtotal"] or 0)
        pct = float(sale["discount_pct"] or 0) if "discount_pct" in sale.keys() else 0.0
        extra = float(sale["extra_discount"] or 0) if "extra_discount" in sale.keys() else 0.0
        return _round(float(sale["discount"] or 0) + _round(sub * pct / 100.0) + extra)

    def _prune_audit_log(self):
        """Keep logs bounded by AGE (the owner's activity history is not cut
        to a row count): activity 2 years, system log 1 year."""
        try:
            self.conn.execute("DELETE FROM audit_log WHERE created_at<>'' AND created_at < ?",
                              ((datetime.now() - timedelta(days=730)).isoformat(timespec="seconds"),))
            try:
                self.conn.execute("DELETE FROM system_log WHERE created_at < ?",
                                  ((datetime.now() - timedelta(days=365)).isoformat(timespec="seconds"),))
            except sqlite3.OperationalError:
                pass
            self.conn.commit()
        except Exception:
            try:
                self.conn.rollback()
            except Exception:
                pass

    @_atomic
    def seed_if_empty(self):
        c = self.conn.cursor()
        n = c.execute("SELECT COUNT(*) FROM drugs").fetchone()[0]
        # EMPTY INSTALL: never seed sample drugs / stock / supplier /
        # customer. The pharmacy starts at zero and the owner enters
        # real data (Inventory tab, or CSV import in Settings).
        if n == 0 and not EMPTY_INSTALL:
            from seed_data import SAMPLE_DRUGS, sample_barcode
            for i, d in enumerate(SAMPLE_DRUGS):
                (en, ar, sci, comp, form, strength, cat,
                 strips, tabs, buy, sell, mins) = d
                c.execute(
                    """INSERT INTO drugs (trade_en, trade_ar, scientific, company,
                    form, strength, category, strips_per_box, tablets_per_strip,
                    buy_price, sell_price, min_stock, created_at)
                    VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                    (en, ar, sci, comp, form, strength, cat, strips, tabs,
                     buy, sell, mins, _now()))
                drug_id = c.lastrowid
                self._drugs_ver = getattr(self, "_drugs_ver", 0) + 1
                c.execute("INSERT OR IGNORE INTO barcodes VALUES (?,?,?)",
                          (sample_barcode(i), drug_id, "box"))
                # v5.7: opening stock sits ABOVE the alert threshold
                # (min_stock + 2 boxes) — 2 boxes with min_stock 3-10
                # flagged ALL 60 seeded drugs as "low stock" on a fresh
                # install. low_stock() still alerts at <= min_stock,
                # which is the correct meaning of a minimum.
                upb = max(1, strips * tabs)
                c.execute(
                    """INSERT INTO batches (drug_id, batch_no, expiry, qty_units,
                    buy_price_unit, created_at) VALUES (?,?,?,?,?,?)""",
                    (drug_id, "SEED-%03d" % (i + 1), "2027-12-31",
                     (max(2, mins) + 2) * upb, _round(buy / upb), _now()))
            # default supplier + walk-in customer
            c.execute("INSERT INTO suppliers (name, phone, created_at) VALUES (?,?,?)",
                      ("مورد عام (نقدي)", "", _now()))
            c.execute("INSERT INTO customers (name, phone, credit_limit, created_at) VALUES (?,?,?,?)",
                      ("عميل نقدي", "", 0, _now()))
        if c.execute("SELECT COUNT(*) FROM users").fetchone()[0] == 0:
            # v7.19 (Finding 9): مفيش كلمة سر افتراضية بتتكتب في الملف خالص.
            # قبل كده كان بيتكتب admin123/cashier123 وبعدين rotate بيغيّرها
            # — يعني لو rotate ماوصلتش (انهيار قبلها، أو الملف اتعمل من
            # سيرفر الموبايل) كانت الكلمة الافتراضية بتفضل شغالة.
            _pw_admin = _random_password()
            _pw_cashier = _random_password()
            c.execute("INSERT INTO users (username, password_hash, role, full_name) VALUES (?,?,?,?)",
                      ("admin", _hash(_pw_admin), "admin", "المدير"))
            c.execute("INSERT INTO users (username, password_hash, role, full_name) VALUES (?,?,?,?)",
                      ("cashier", _hash(_pw_cashier), "cashier", "الكاشير"))
            c.execute("INSERT OR REPLACE INTO settings VALUES (?,?)",
                      ("first_run_credentials",
                       json.dumps({"admin": _pw_admin, "cashier": _pw_cashier})))
            c.execute("INSERT OR REPLACE INTO settings VALUES (?,?)",
                      ("first_run_password_pending", "1"))
        c.execute("INSERT OR IGNORE INTO settings VALUES (?,?)",
                  ("pharmacy_name", "صيدلية المؤسسة"))
        self.conn.commit()

    # ---------- settings / mobile PIN (v4) ----------
    def get_setting(self, key, default=""):
        row = self.conn.execute(
            "SELECT value FROM settings WHERE key=?", (key,)).fetchone()
        return row["value"] if row else default

    # settings an owner wants to see change (internal counters / UI prefs are not logged)
    _TRACKED_SETTINGS = ("pharmacy_name", "pharmacy_phone", "mobile_shared_pin_enabled",
                         "autosync_enabled", "autobackup_enabled",
                         # v6.63: الإعدادات اللي بتلمس فلوس أو تنبيهات لازم تتسجل في الـaudit
                         "credit_default_limit", "credit_warn_days",
                         "expiry_near_days", "expiry_far_days",
                         # v6.65: قواعد عدّ الدرج (بتلمس الفلوس)
                         "shift_count_tolerance", "shift_diff_reason",
                         # v6.93: وقف البيع عند انتهاء الترخيص (مقفول افتراضياً)
                         "licence_enforce")

    def set_setting(self, key, value):
        self._guard_admin()  # v7.27: admin-only surface
        # v6.90: الإعدادات اللي بتلمس الفلوس أو التنبيهات أو اسم الصيدلية
        # مكتوبة من شاشة المدير بس. الحماية هنا بتقفل طريق الـPython console
        # من غير ما تغيّر أي حاجة في شغل الكاشير (هو مش بيكتب المفاتيح دي).
        if str(key) in self._TRACKED_SETTINGS:
            self._guard_admin()
        if key in self._TRACKED_SETTINGS or str(key).startswith("receipt_") or str(key).startswith("printer"):
            _old = self.get_setting(key, "")
            if str(_old) != str(value):
                _sens = bool(_SENSITIVE_KEY.search(str(key)))
                self._audit_row(self.actor, "setting_changed", str(key), entity="setting", entity_id=key,
                                before=None if _sens else {"value": _old},
                                after={"changed": True} if _sens else {"value": str(value)})
        self.conn.execute(
            "INSERT INTO settings (key, value) VALUES (?, ?) "
            "ON CONFLICT(key) DO UPDATE SET value=excluded.value",
            (key, str(value)))
        self.conn.commit()

    def ensure_mobile_pin(self):
        """Return the 6-digit LAN PIN, generating it once if missing.
        Stored in the settings table — never in code, never in a zip."""
        pin = self.get_setting("mobile_pin")
        if pin and len(pin) == 6 and pin.isdigit():
            return pin
        pin = "%06d" % (secrets.randbelow(900000) + 100000)
        self.set_setting("mobile_pin", pin)
        return pin

    def regenerate_mobile_pin(self):
        # v7.26: تدوير PIN الموبايل بيقفل كل الهواتف الشغالة، فالمدير بس.
        self._guard_admin()
        pin = "%06d" % (secrets.randbelow(900000) + 100000)
        self.set_setting("mobile_pin", pin)
        return pin

    # ---------- audit ----------
    # who is acting / through which door (the app sets these; the phone
    # server sets source="mobile" and the employee's name per request)
    actor = ""
    source = "desktop"
    app_version = ""

    def set_actor(self, username, source=None):
        self.actor = username or ""
        if source:
            self.source = source

    def _audit_row(self, user, action, details="", entity="", entity_id=None,
                   before=None, after=None, branch_id=_AUTO, shift_id=_AUTO, strict=True):
        """Insert one activity row WITHOUT committing (so it lands in the
        same transaction as the change it describes). If the row cannot be
        written the transaction is rolled back and this raises (strict)."""
        try:
            user = user or self.actor or ""
            role = ""
            if user:
                try:
                    role = self.user_role(user) or ""
                except Exception:
                    role = ""
            if _is_auto(branch_id):
                sb = self.scope_branch
                if sb is not None and sb >= 0:
                    branch_id = sb
                else:
                    try:
                        branch_id = self.user_branch_id(user) if user else None
                    except Exception:
                        branch_id = None
            if _is_auto(shift_id):
                try:
                    sh = self.open_shift_for(user) if user else None
                    shift_id = sh["id"] if sh else None
                except Exception:
                    shift_id = None
            _created = _now()
            _details = redact_text(details, 1500)
            _prev = ""
            try:
                _row = self.conn.execute(
                    "SELECT row_hash FROM audit_log ORDER BY id DESC LIMIT 1").fetchone()
                _prev = (_row["row_hash"] if _row and _row["row_hash"] else "") or ""
            except Exception:
                _prev = ""
            _hash = _audit_hash(_prev, user, action, _details, _created,
                                self.source or "", role, entity or "",
                                "" if entity_id is None else str(entity_id),
                                branch_id, shift_id, _jdump(before), _jdump(after))
            self.conn.execute(
                "INSERT INTO audit_log (user, action, details, created_at, source, role, entity, entity_id,"
                " branch_id, shift_id, before_json, after_json, prev_hash, row_hash)"
                " VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (user, action, _details, _created, self.source or "", role,
                 entity or "", "" if entity_id is None else str(entity_id),
                 branch_id, shift_id, _jdump(before), _jdump(after), _prev, _hash))
        except Exception as e:
            self._audit_failed(action, e, strict)

    def verify_audit_chain(self, limit=0):
        """v7.18: يفحص سلسلة الهاش في سجل النشاط.

        بيرجّع (ok, تفاصيل). ok=False معناها إن صف اتعدّل أو اتمسح —
        التفاصيل بتقول أول صف مكسور ورقمه. الصفوف القديمة اللي قبل
        السلسلة (row_hash فاضي) بتتخطى، والسلسلة بتبدأ من أول صف مبصوم.
        """
        try:
            sql = ("SELECT id, user, action, details, created_at, source, role,"
                   " entity, entity_id, branch_id, shift_id, before_json,"
                   " after_json, prev_hash, row_hash FROM audit_log ORDER BY id")
            rows = self.conn.execute(sql).fetchall()
        except Exception as e:
            return False, "مقدرناش نقرا سجل النشاط: %s" % e
        prev = ""
        started = False
        checked = 0
        for r in rows:
            rh = r["row_hash"] or ""
            if not rh:
                continue            # صف قبل السلسلة
            if not started:
                prev = r["prev_hash"] or ""
                started = True
            elif (r["prev_hash"] or "") != prev:
                return False, "السلسلة مكسورة عند الصف %s (حذف أو ترتيب متغيّر)" % r["id"]
            want = _audit_hash(prev, r["user"], r["action"], r["details"],
                               r["created_at"], r["source"], r["role"],
                               r["entity"], r["entity_id"], r["branch_id"],
                               r["shift_id"], r["before_json"], r["after_json"])
            if want != rh:
                return False, "الصف %s اتعدّل بعد ما اتكتب" % r["id"]
            prev = rh
            checked += 1
            if limit and checked >= limit:
                break
        return True, "تمام (%d صف متفحص)" % checked

    def _audit_failed(self, action, e, strict):
        """The activity row could not be written. Strict (every business write):
        roll the whole transaction back so a change is never saved without its
        log row, and raise. Non-strict (informational events): the event is
        lost from the activity log, so it is recorded in the system log."""
        if strict:
            try:
                self.conn.rollback()
            except Exception:
                pass
        try:
            self.syslog("error", "audit", "audit_write_failed",
                        "%s: %s" % (action, type(e).__name__), "")
        except Exception:
            pass
        if strict:
            raise RuntimeError("تعذر تسجيل العملية في سجل النشاط، لم يتم حفظ التغيير (%s)" % type(e).__name__)

    def audit(self, user, action, details="", strict=False, **kw):
        """Standalone event (own commit). Non-strict by default: these are
        informational (login, backup, sync); a failed write goes to the system log."""
        self._audit_row(user, action, details, strict=strict, **kw)
        self.conn.commit()

    def syslog(self, level, component, event, message="", detail=""):
        """System log (errors, updates, startup). Never raises, never stores
        passwords / PINs / keys (text is redacted before it is written)."""
        try:
            self.conn.execute(
                "INSERT INTO system_log (created_at, level, component, event, message, detail, app_version)"
                " VALUES (?,?,?,?,?,?,?)",
                (_now(), level, component, event, redact_text(message, 500),
                 redact_text(detail, 3000), self.app_version or ""))
            self.conn.commit()
        except Exception:
            pass

    def system_log_query(self, level="", component="", text="", limit=200):
        self._guard_admin()  # v7.27: admin-only surface
        sql, args = "SELECT * FROM system_log WHERE 1=1", []
        if level:
            sql += " AND level=?"; args.append(level)
        if component:
            sql += " AND component=?"; args.append(component)
        if text:
            sql += " AND (message LIKE ? OR event LIKE ? OR detail LIKE ?)"
            args += ["%" + text + "%"] * 3
        sql += " ORDER BY id DESC LIMIT ?"; args.append(int(limit))
        return [dict(r) for r in self.conn.execute(sql, args).fetchall()]

    def export_logs_csv(self, path, kind="activity"):
        self._guard_admin()  # v7.27: admin-only surface
        """Owner export (UTF-8 with BOM so Excel shows Arabic)."""
        if kind == "system":
            rows = self.conn.execute("SELECT * FROM system_log ORDER BY id").fetchall()
        else:
            rows = self.conn.execute(
                "SELECT a.*, b.name AS branch_name FROM audit_log a LEFT JOIN branches b ON b.id=a.branch_id ORDER BY a.id").fetchall()
        with open(path, "w", newline="", encoding="utf-8-sig") as f:
            w = csv.writer(f)
            if rows:
                w.writerow(rows[0].keys())
                for r in rows:
                    w.writerow([r[k] for k in r.keys()])
        return len(rows)

    # ---------- v7.20: قفل الحساب (Finding 4) ----------
    LOGIN_MAX_FAILS = 5
    LOGIN_LOCK_SECONDS = 300

    def login_locked(self, username):
        """(مقفول؟, الثواني الباقية). القفل لكل حساب ومكتوب في القاعدة."""
        name = (username or "").strip()
        if not name:
            return False, 0
        try:
            row = self.conn.execute(
                "SELECT fails, locked_until FROM login_lockouts WHERE username=?",
                (name,)).fetchone()
        except Exception:
            return False, 0
        if not row:
            return False, 0
        left = float(row["locked_until"] or 0) - time.time()
        if left > 0:
            return True, int(left) + 1
        return False, 0

    def note_login_failure(self, username):
        """يحسب محاولة فاشلة، ويقفل الحساب بعد الحد. بيرجّع (مقفول؟, ثواني)."""
        name = (username or "").strip()
        if not name:
            return False, 0
        try:
            row = self.conn.execute(
                "SELECT fails, locked_until FROM login_lockouts WHERE username=?",
                (name,)).fetchone()
            fails = (int(row["fails"] or 0) if row else 0) + 1
            locked_until = 0.0
            if fails >= self.LOGIN_MAX_FAILS:
                locked_until = time.time() + self.LOGIN_LOCK_SECONDS
                fails = 0
            self.conn.execute(
                "INSERT INTO login_lockouts (username, fails, locked_until, updated_at)"
                " VALUES (?,?,?,?) ON CONFLICT(username) DO UPDATE SET"
                " fails=excluded.fails, locked_until=excluded.locked_until,"
                " updated_at=excluded.updated_at",
                (name, fails, locked_until, _now()))
            self.conn.commit()
            return (locked_until > 0), (self.LOGIN_LOCK_SECONDS if locked_until else 0)
        except Exception:
            return False, 0

    def clear_login_failures(self, username):
        """دخول ناجح = صفر محاولات. مش بيرفع قفل شغّال."""
        name = (username or "").strip()
        try:
            self.conn.execute(
                "DELETE FROM login_lockouts WHERE username=? AND locked_until<?",
                (name, time.time()))
            self.conn.commit()
        except Exception:
            pass

    def authenticate(self, username, password):
        row = self.conn.execute(
            "SELECT * FROM users WHERE username=?", (username.strip(),)).fetchone()
        if row and _verify_password(password, row["password_hash"]):
            # Lazy upgrade: a legacy SHA-256 hash is re-hashed to PBKDF2
            # on the first successful login — no manual migration needed.
            if _is_legacy_hash(row["password_hash"]):
                try:
                    self.conn.execute(
                        "UPDATE users SET password_hash=? WHERE username=?",
                        (_hash(password), username.strip()))
                    self.conn.commit()
                except Exception:
                    pass
            return dict(row)
        return None

    def is_default_password(self, username):
        """True if the user still logs in with a factory default
        password (admin123 / cashier123) — the app forces a change.

        v6.88: أول تشغيل على قاعدة جديدة بقى بيدّي كلمة سر عشوائية بدل
        الافتراضية، فالحساب لسه مجبور يغيّرها أول دخول — العلامة بتتشال
        لما كلمة السر تتغيّر فعلاً.
        """
        try:
            if self.get_setting("first_run_password_pending", "") == "1":
                return True
        except Exception:
            pass
        row = self.conn.execute(
            "SELECT password_hash FROM users WHERE username=?", (username.strip(),)).fetchone()
        if not row:
            return False
        return (_verify_password("admin123", row["password_hash"])
                or _verify_password("cashier123", row["password_hash"]))

    def needs_password_change(self, username):
        """هل الحساب ده لازم يغيّر كلمة السر قبل ما يدخل؟

        v7.44: غير كلمات السر الافتراضية، فيه كلمة سر مؤقتة بتيجي من
        reset_admin_password.py — بتتحط لها علامة لكل حساب في الإعدادات
        (force_pw_change:<username>) وبتتشال أول ما كلمة السر تتغيّر.
        """
        try:
            if self.get_setting("force_pw_change:%s" % username.strip(), "") == "1":
                return True
        except Exception:
            pass
        return self.is_default_password(username)

    # ---------- v6.88: كلمات سر أول تشغيل ----------
    FIRST_RUN_USERS = ("admin", "cashier")

    def rotate_first_run_passwords(self):
        """كلمة سر عشوائية لحسابي أول تشغيل. ترجع {username: password} أو {}.

        بتشتغل بس على قاعدة بيانات لسه بتتولد (ملف جديد) وبس لو الحساب
        لسه على كلمة السر الافتراضية. قاعدة شغالة ومستعملة مبتتلمسش خالص.
        الكلمة بتتعرض على الشاشة مرة واحدة، ومفيش طريقة تشوفها تاني،
        والحساب لسه مجبور يغيّرها أول دخول.
        """
        if not getattr(self, "fresh_database", False):
            return {}
        try:
            rows = self.conn.execute(
                "SELECT username, password_hash FROM users").fetchall()
        except Exception:
            return {}
        have = {r["username"]: r["password_hash"] for r in rows}
        out = {}
        for user in self.FIRST_RUN_USERS:
            stored = have.get(user)
            if not stored:
                continue
            if not (_verify_password("admin123", stored)
                    or _verify_password("cashier123", stored)):
                continue
            pwd = _random_password()
            self.conn.execute(
                "UPDATE users SET password_hash=? WHERE username=?",
                (_hash(pwd), user))
            out[user] = pwd
        if out:
            self.conn.commit()
            self.set_setting("first_run_password_pending", "1")
            self._audit_row(self.actor or "system", "first_run_passwords", "issued")
        return out

    def change_password(self, username, new_password):
        # v5.7: the DB layer had no password rules at all (empty or
        # 3-char passwords were accepted).
        if not new_password or len(new_password) < 8:
            raise ValueError("كلمة المرور الجديدة يجب أن تكون 8 أحرف على الأقل")
        self.conn.execute("UPDATE users SET password_hash=? WHERE username=?",
                          (_hash(new_password), username))
        # v6.88: أول دخول عدّى — مفيش إجبار على التغيير تاني
        try:
            if self.get_setting("first_run_password_pending", "") == "1":
                self.set_setting("first_run_password_pending", "0")
        except Exception:
            pass
        # v7.44: كلمة السر المؤقتة اللي جاية من reset_admin_password.py
        try:
            if self.get_setting("force_pw_change:%s" % username, "") == "1":
                self.set_setting("force_pw_change:%s" % username, "0")
        except Exception:
            pass
        self._audit_row(self.actor or username, "password_changed", username, entity="user", entity_id=username)
        self.conn.commit()

    def create_user(self, username, password, role, full_name="", branch_id=None):
        """Create a user with a PBKDF2 hash (v5.0). Raises on duplicate.

        v7.26: الحساب اللي بيعمل حسابات لازم يكون مدير. قبل كده كاشير
        كان يقدر ينادي الدالة دي ويعمل لنفسه حساب مدير — تصعيد صلاحيات
        من غير ما حد ياخد باله. النداءات الداخلية (أول تشغيل، سكربتات)
        مالهاش مستخدم معروف، فبنسيبها زي ما هي.
        """
        self._guard_admin()
        if not (username or "").strip():
            raise ValueError("اسم المستخدم مطلوب")
        if username.strip().lower() == "mobile":
            raise ValueError("الاسم mobile محجوز للدخول المشترك")
        if not password or len(password) < 8:
            raise ValueError("كلمة المرور يجب أن تكون 8 أحرف على الأقل")
        if role not in ("admin", "cashier"):
            raise ValueError("الصلاحية يجب أن تكون admin أو cashier")
        c = self.conn.cursor()
        c.execute(
            "INSERT INTO users (username, password_hash, role, full_name, branch_id) VALUES (?,?,?,?,?)",
            (username.strip(), _hash(password), role, full_name.strip(), branch_id))
        self._audit_row(self.actor, "create_user", username.strip(), entity="user", entity_id=username.strip(),
                        after={"role": role, "branch_id": branch_id})
        self.conn.commit()
        return c.lastrowid

    # ---------- drugs / barcode ----------
    def _index_key(self):
        """Cheap fingerprint of what the search index depends on.

        v6.36: this used to include PRAGMA data_version, which changes on ANY
        write from ANY connection — every phone sale made the 55k-row index
        rebuild. The key is now driven by drug writes only: `_drugs_ver` is
        bumped by add_drug/update_drug, and count/max(id) catch inserts and
        deletes done by another process (catalog import, mobile server).
        """
        return (getattr(self, "_drugs_ver", 0),
                tuple(self.conn.execute(
                    "SELECT count(*), coalesce(max(id),0) FROM drugs WHERE active=1").fetchone()))

    @staticmethod
    def _build_index_from(conn, chunk=3000):
        """Build a search index from any connection (used by the worker).

        v6.36: built in chunks with a short sleep between them. A single
        uninterrupted pass over 55k names holds the GIL for seconds, which
        stalls the UI thread just as badly as doing it inline.
        """
        import time as _time
        import search_util
        index = search_util.Index([])
        cur = conn.execute(
            "SELECT id, trade_en, trade_ar, scientific, company FROM drugs WHERE active=1")
        while True:
            rows = cur.fetchmany(chunk)
            if not rows:
                break
            index.add_rows([tuple(r) for r in rows])
            _time.sleep(0.01)   # let the UI thread run between chunks
        index.finish()
        return index

    def warm_search_index(self):
        """Start building the search index in the background if it is stale.

        v6.36: building it inline cost 2.7s on the UI thread — the first POS
        search, and any search after the drugs table or another connection
        touched the DB (data_version changes on every phone sale), froze the
        window long enough for Windows to call it unresponsive.
        """
        try:
            key = self._index_key()
            cached = getattr(self, "_sidx", None)
            if cached is not None and cached[0] == key:
                return False
            if getattr(self, "_sidx_building", False):
                return False
            self._sidx_building = True
            db_path = self.path
            owner = self

            def work():
                import sqlite3 as _sqlite
                conn = None
                try:
                    conn = _sqlite.connect(db_path, timeout=15)
                    conn.row_factory = _sqlite.Row
                    idx = DB._build_index_from(conn)
                    owner._sidx = (key, idx)
                except Exception:
                    pass
                finally:
                    owner._sidx_building = False
                    if conn is not None:
                        try:
                            conn.close()
                        except Exception:
                            pass

            threading.Thread(target=work, name="search-index", daemon=True).start()
            return True
        except Exception:
            return False

    def _search_index(self, wait=False):
        """Current best index. Never blocks: returns None while nothing is built.

        A stale index keeps being used (results lag a moment behind edits) and
        a rebuild is queued in the background.
        """
        key = self._index_key()
        cached = getattr(self, "_sidx", None)
        if cached is None:
            self.warm_search_index()
            return None
        if cached[0] != key:
            self.warm_search_index()
        return cached[1]

    def search_drugs(self, query="", limit=100):
        """Spaces, Arabic spelling variants (alef/yeh/teh marbuta/tashkeel) and small typos are tolerated.
        Order: starts-with, contains, all words, then typo matches. Falls back to plain LIKE on any error."""
        if not (query or "").strip():
            rows = self.conn.execute(
                "SELECT * FROM drugs WHERE active=1 ORDER BY trade_en LIMIT ?", (limit,)).fetchall()
            return self._drugs_with_stock(rows)
        try:
            index = self._search_index()
            if index is not None:
                ids = index.search(query, limit)
                rows = []
                for start in range(0, len(ids), 900):
                    chunk = ids[start:start + 900]
                    got = {r["id"]: r for r in self.conn.execute(
                        "SELECT * FROM drugs WHERE active=1 AND id IN (%s)" % ",".join("?" * len(chunk)), chunk).fetchall()}
                    rows.extend(got[i] for i in chunk if i in got)
                # v6.36: the index is the authority once it exists — an empty
                # result is a real "no match". Falling through to the LIKE scan
                # added ~170ms to every misspelled query.
                return self._drugs_with_stock(rows)
        except Exception:
            pass
        q = "%" + query.strip() + "%"
        qn = "%" + "".join(query.split()) + "%"
        # v7.12: الكلمة اللي بتتكتب بالهمزة أو من غيرها لازم تلاقي نفس
        # الحاجة حتى لو الفهرس لسه بيتبنى. الفهرس بيطبّع العربي، لكن
        # LIKE في SQL ما بيطبّعش — فـ«اموكسيل» كانت بترجع صفر نتيجة أول
        # ثانيتين بعد فتح البرنامج (وأي وقت الفهرس بيتعاد بناؤه بعد استيراد)،
        # وبعدين تلاقيها. دلوقتي بنستخدم GLOB بفئة لكل حرف بيتغيّر شكله.
        g = _ar_glob(query.strip())
        gn = _ar_glob("".join(query.split()))
        rows = self.conn.execute(
            """SELECT * FROM drugs WHERE active=1 AND
            (trade_en LIKE ? OR trade_ar LIKE ? OR trade_ar GLOB ?
             OR scientific LIKE ? OR company LIKE ?
             OR REPLACE(trade_en,' ','') LIKE ? OR REPLACE(trade_ar,' ','') LIKE ?
             OR REPLACE(trade_ar,' ','') GLOB ?)
            ORDER BY trade_en LIMIT ?""",
            (q, q, g, q, q, qn, qn, gn, limit)).fetchall()
        return self._drugs_with_stock(rows)

    def drugs_by_ids(self, drug_ids):
        """Active drugs requested by the mobile cart, preserving its order."""
        ids = []
        seen = set()
        for value in drug_ids or []:
            try:
                drug_id = int(value)
            except (TypeError, ValueError):
                continue
            if drug_id > 0 and drug_id not in seen:
                seen.add(drug_id)
                ids.append(drug_id)
        if not ids:
            return []
        rows = []
        for start in range(0, len(ids), 900):
            chunk = ids[start:start + 900]
            marks = ",".join("?" * len(chunk))
            rows.extend(self.conn.execute(
                "SELECT * FROM drugs WHERE active=1 AND id IN (%s)" % marks,
                chunk).fetchall())
        by_id = {drug["id"]: drug for drug in self._drugs_with_stock(rows)}
        return [by_id[drug_id] for drug_id in ids if drug_id in by_id]

    def get_drug(self, drug_id):
        row = self.conn.execute("SELECT * FROM drugs WHERE id=?", (drug_id,)).fetchone()
        return self._drug_with_stock(dict(row)) if row else None

    def _drugs_with_stock(self, rows):
        """Batch version of _drug_with_stock (v6.2 audit fix 1A):
        ONE query for the stock of every drug in `rows` instead of
        one query per drug (the N+1 in search_drugs). Same definition
        of stock: SUM(qty_units) over batches with qty_units>0 — a
        drug with no such batch gets 0 — and the identical
        stock_units / stock_boxes math as _drug_with_stock, so
        results, prices and FEFO behaviour are unchanged. Ids are
        chunked (900 per query) to stay under SQLite's variable
        limit on every bundled SQLite version."""
        dicts = [dict(r) for r in rows]
        if not dicts:
            return []
        stock = {}
        for i in range(0, len(dicts), 900):
            chunk = dicts[i:i + 900]
            ids = [d["id"] for d in chunk]
            qmarks = ",".join("?" * len(ids))
            for r in self.conn.execute(
                    ("SELECT drug_id, COALESCE(SUM(qty_units),0) s FROM batches "
                     "WHERE drug_id IN (%s) AND qty_units>0" + self._bsql() + " GROUP BY drug_id")
                    % qmarks, ids).fetchall():
                stock[r["drug_id"]] = int(r["s"])
        reserved = self._reserved_map([d["id"] for d in dicts])
        for d in dicts:
            on_hand = stock.get(d["id"], 0)
            res = reserved.get(d["id"], 0)
            d["stock_units_on_hand"] = on_hand
            d["reserved_units"] = res
            # v6.75: «المخزون» اللي الكاشير بيشوفه = على الرف − محجوز للدليفري
            d["stock_units"] = max(0, on_hand - res)
            d["stock_boxes"] = round(d["stock_units"] / units_per_box(d), 2)
            d["on_hand_boxes"] = round(on_hand / units_per_box(d), 2)
        self._attach_master_data(dicts)
        return dicts

    def _reserved_map(self, drug_ids):
        """v6.75: الوحدات المحجوزة لكل صنف (حجوزات الدليفري المفتوحة)."""
        out = {}
        ids = [int(i) for i in drug_ids]
        for i in range(0, len(ids), 900):
            chunk = ids[i:i + 900]
            q = ",".join("?" * len(chunk))
            try:
                rows = self.conn.execute(
                    "SELECT drug_id, COALESCE(SUM(qty_units),0) s"
                    " FROM delivery_reservations"
                    " WHERE drug_id IN (%s) AND (released_at IS NULL OR released_at='')"
                    " GROUP BY drug_id" % q, chunk).fetchall()
            except Exception:
                return {}
            for r in rows:
                out[r["drug_id"]] = int(r["s"] or 0)
        return out

    def _drug_with_stock(self, d):
        row = self.conn.execute(
            "SELECT COALESCE(SUM(qty_units),0) s FROM batches WHERE drug_id=? AND qty_units>0" + self._bsql(),
            (d["id"],)).fetchone()
        on_hand = int(row["s"])
        res = self._reserved_map([d["id"]]).get(d["id"], 0)
        d["stock_units_on_hand"] = on_hand
        d["reserved_units"] = res
        d["stock_units"] = max(0, on_hand - res)
        d["stock_boxes"] = round(d["stock_units"] / units_per_box(d), 2)
        d["on_hand_boxes"] = round(on_hand / units_per_box(d), 2)
        self._attach_master_data([d])
        return d

    def lookup_barcode(self, code):
        """Returns (drug_dict, pack_level) or (None, None) if unknown."""
        gtin = extract_gtin(code)
        row = self.conn.execute(
            "SELECT * FROM barcodes WHERE barcode=?", (gtin,)).fetchone()
        if not row:
            return None, None
        drug = self.get_drug(row["drug_id"])
        return drug, row["pack_level"]

    def drug_barcode(self, drug_id):
        """The drug's box barcode, or '' when none is registered."""
        row = self.conn.execute(
            "SELECT barcode FROM barcodes WHERE drug_id=? AND pack_level='box' LIMIT 1",
            (drug_id,)).fetchone()
        return row["barcode"] if row else ""

    def ensure_drug_barcode(self, drug_id):
        """v6.3: return the drug's barcode, auto-generating a unique
        internal EAN-13 when it has none (prefix 2 + zero-padded drug
        id + a CORRECT GS1 check digit) and saving it, so the same
        code prints next time and scans back to this drug. Raises
        ValueError if the drug does not exist."""
        bc = self.drug_barcode(drug_id)
        if bc:
            return bc
        if not self.conn.execute("SELECT id FROM drugs WHERE id=?", (drug_id,)).fetchone():
            raise ValueError("الدواء غير موجود")
        base = 0
        while True:
            first12 = "2" + str(int(drug_id) + base * 100000).zfill(11)
            code = ean13_complete(first12[:12])
            row = self.conn.execute("SELECT drug_id FROM barcodes WHERE barcode=?", (code,)).fetchone()
            if not row:
                break
            base += 1
            if base > 1000:
                raise ValueError("تعذر توليد باركود فريد")
        self._link_barcode_checked(self.conn.cursor(), code, drug_id)
        self.conn.commit()
        return code

    def link_barcode(self, barcode, drug_id, pack_level="box"):
        c = self.conn.cursor()
        self._link_barcode_checked(c, barcode, drug_id)
        self.conn.commit()

    @staticmethod
    def _validate_drug_fields(fields):
        """Reject impossible drug data at the DB boundary (v5.0 + v5.7):
        strips/tablets are whole numbers >= 1, prices are finite and
        >= 0 (NaN/inf used to be stored as NULL/inf and later crashed
        unit_price()), min_stock >= 0, trade name required."""
        try:
            strips_f = float(fields.get("strips_per_box", 1))
            tabs_f = float(fields.get("tablets_per_strip", 1))
            buy = float(fields.get("buy_price", 0) or 0)
            sell = float(fields.get("sell_price", 0) or 0)
            mins_f = float(fields.get("min_stock", 5) or 0)
        except (TypeError, ValueError):
            raise ValueError("قيم رقمية غير صالحة لبيانات الدواء")
        if strips_f != int(strips_f) or tabs_f != int(tabs_f) or mins_f != int(mins_f):
            raise ValueError("عدد الشرائط والحبات والحد الأدنى يجب أن تكون أعداداً صحيحة")
        strips, tabs, mins = int(strips_f), int(tabs_f), int(mins_f)
        if strips < 1 or tabs < 1:
            raise ValueError("عدد الشرائط والحبات يجب أن يكون 1 على الأقل")
        if not math.isfinite(buy) or not math.isfinite(sell):
            raise ValueError("سعر الشراء وسعر البيع يجب أن يكونا رقمين حقيقيين")
        if buy < 0 or sell < 0:
            raise ValueError("سعر الشراء وسعر البيع لا يمكن أن يكونا سالبين")
        if buy > 1e7 or sell > 1e7:
            raise ValueError("السعر كبير جداً — راجع القيمة المدخلة")
        if mins < 0:
            raise ValueError("الحد الأدنى للمخزون لا يمكن أن يكون سالباً")
        if not (fields.get("trade_en") or "").strip():
            raise ValueError("الاسم التجاري مطلوب")
        dtype = (fields.get("discount_type") or "none").strip().lower()
        if dtype not in ("none", "percent", "amount"):
            raise ValueError("نوع الخصم غير صالح — اختر: بدون خصم / نسبة % / مبلغ ثابت")
        try:
            dval = float(fields.get("discount_value") or 0)
        except (TypeError, ValueError):
            raise ValueError("قيمة الخصم غير صالحة")
        if not math.isfinite(dval) or dval < 0:
            raise ValueError("قيمة الخصم لا يمكن أن تكون سالبة")
        if dtype == "percent" and dval > 100:
            raise ValueError("نسبة الخصم يجب أن تكون بين 0 و 100%")
        if dtype == "amount" and sell > 0 and dval >= sell:
            raise ValueError("المبلغ الثابت للخصم يجب أن يكون أقل من سعر البيع")
        if dtype == "none":
            fields["discount_value"] = 0

    def _link_barcode_checked(self, c, barcode, drug_id):
        """v5.7: link a barcode, but never silently steal it from
        another drug (INSERT OR REPLACE used to) and never store an
        empty GTIN (all garbage scans collapsed to '')."""
        code = extract_gtin(barcode)
        if not code:
            raise ValueError("باركود غير صالح — أدخل رقماً صحيحاً")
        row = c.execute("SELECT drug_id FROM barcodes WHERE barcode=?", (code,)).fetchone()
        if row:
            if int(row["drug_id"]) == int(drug_id):
                return
            raise ValueError("هذا الباركود مسجل لدواء آخر بالفعل")
        c.execute("INSERT INTO barcodes VALUES (?,?,?)", (code, drug_id, "box"))

    def alternatives(self, drug):
        # Same active ingredient: exact scientific match first, then any
        # drug whose scientific name contains the base ingredient
        # (text before '+', e.g. "Paracetamol" in "Paracetamol + Caffeine").
        base = (drug.get("scientific") or "").split("+")[0].strip()
        if not base:
            return []
        rows = self.conn.execute(
            """SELECT * FROM drugs WHERE active=1 AND id<>?
            AND (scientific=? OR scientific LIKE ?) ORDER BY sell_price""",
            (drug["id"], drug["scientific"], "%" + base + "%")).fetchall()
        return [self._drug_with_stock(dict(r)) for r in rows]

    @_atomic
    def add_drug(self, fields, _commit=True):
        if _commit:
            self._guard_admin()
        self._validate_drug_fields(fields)
        self._check_master_refs(fields)
        c = self.conn.cursor()
        c.execute(
            """INSERT INTO drugs (trade_en, trade_ar, scientific, company, form,
            strength, category, strips_per_box, tablets_per_strip, buy_price,
            sell_price, min_stock, discount_type, discount_value, created_at,
            location_id, dosage_id, dosage_value)
            VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            (fields["trade_en"], fields.get("trade_ar", ""), fields.get("scientific", ""),
             fields.get("company", ""), fields.get("form", ""), fields.get("strength", ""),
             fields.get("category", ""), int(fields.get("strips_per_box", 1)),
             int(fields.get("tablets_per_strip", 1)), float(fields.get("buy_price", 0)),
             float(fields.get("sell_price", 0)), int(fields.get("min_stock", 5)),
             (fields.get("discount_type") or "none"),
             float(fields.get("discount_value") or 0), _now(),
             fields.get("location_id") or None, fields.get("dosage_id") or None,
             (fields.get("dosage_value") or "").strip()))
        drug_id = c.lastrowid
        self._drugs_ver = getattr(self, "_drugs_ver", 0) + 1
        if fields.get("barcode"):
            self._link_barcode_checked(c, fields["barcode"], drug_id)
        if _commit and not getattr(self, "_cloud_mute", False):
            self._audit_row(self.actor, "add_drug", "drug %s %s" % (drug_id, fields["trade_en"]),
                            entity="drug", entity_id=drug_id,
                            after={"name": fields["trade_en"], "buy_price": fields.get("buy_price", 0),
                                   "sell_price": fields.get("sell_price", 0)})
        if _commit:
            self.conn.commit()
            self._cloud_push_async(drug_id)
        return drug_id

    @_atomic
    def update_drug(self, drug_id, fields, _commit=True):
        # v6.89: تعديل صنف أو سعر من شاشة الكاشير ممنوع أصلاً — القاعدة دي
        # بتقفل نفس الطريق من ناحية قاعدة البيانات. _commit=False هو مسار
        # المزامنة والاستيراد الداخلي، فبيفضل شغال.
        if _commit:
            self._guard_admin()
        self._validate_drug_fields(fields)
        self._check_master_refs(fields)
        _old = self.conn.execute("SELECT * FROM drugs WHERE id=?", (drug_id,)).fetchone()
        self.conn.execute(
            """UPDATE drugs SET trade_en=?, trade_ar=?, scientific=?, company=?,
            form=?, strength=?, category=?, strips_per_box=?, tablets_per_strip=?,
            buy_price=?, sell_price=?, min_stock=?, discount_type=?, discount_value=?,
            location_id=?, dosage_id=?, dosage_value=? WHERE id=?""",
            (fields["trade_en"], fields.get("trade_ar", ""), fields.get("scientific", ""),
             fields.get("company", ""), fields.get("form", ""), fields.get("strength", ""),
             fields.get("category", ""), int(fields.get("strips_per_box", 1)),
             int(fields.get("tablets_per_strip", 1)), float(fields.get("buy_price", 0)),
             float(fields.get("sell_price", 0)), int(fields.get("min_stock", 5)),
             (fields.get("discount_type") or "none"),
             float(fields.get("discount_value") or 0),
             fields.get("location_id") or None, fields.get("dosage_id") or None,
             (fields.get("dosage_value") or "").strip(), drug_id))
        self._drugs_ver = getattr(self, "_drugs_ver", 0) + 1
        if _commit and _old is not None and not getattr(self, "_cloud_mute", False):
            _watch = ("trade_en", "trade_ar", "scientific", "company", "form", "strength", "category",
                      "strips_per_box", "tablets_per_strip", "buy_price", "sell_price", "min_stock",
                      "discount_type", "discount_value", "location_id", "dosage_id", "dosage_value")
            _new = self.conn.execute("SELECT * FROM drugs WHERE id=?", (drug_id,)).fetchone()
            _b = {k: _old[k] for k in _watch if _old[k] != _new[k]}
            _a = {k: _new[k] for k in _b}
            if _b:
                self._audit_row(self.actor, "edit_drug",
                                "drug %s: %s" % (drug_id, ", ".join(sorted(_b))),
                                entity="drug", entity_id=drug_id, before=_b, after=_a)
        if _commit:
            self.conn.commit()
            self._cloud_push_async(drug_id)

    # ---------- cloud sync (v6.11) ----------
    def _cloud_push_async(self, drug_id):
        """رفع الصنف للسحابة بعد أي إضافة/تعديل — أفضل جهد ولا يوقف
        البرنامج إطلاقاً: يعمل في خيط منفصل باتصال خاص (اتصالات SQLite
        لا تُشارك بين الخيوط)، ولا يفعل شيئاً إن لم يُضبط إعداد Supabase
        أو أثناء السحب من السحابة (_cloud_mute). أي فشل يُسجَّل في
        إعداد cloud_last_error ويظهر في شاشة الإعدادات."""
        if getattr(self, "_cloud_mute", False):
            return
        try:
            import cloud_sync
            import supabase_client
        except Exception:
            return
        if not supabase_client.is_configured():
            return
        path = self.path

        def worker():
            try:
                db = DB(path=path, init=False)
                try:
                    cloud_sync.push_drug_safe(db, drug_id)
                finally:
                    db.close()
            except Exception:
                pass
        threading.Thread(target=worker, daemon=True).start()

    # ---------- stock / batches / FEFO ----------
    def batches_for(self, drug_id):
        rows = self.conn.execute(
            """SELECT b.*, COALESCE(s.name,'') AS supplier_name FROM batches b
            LEFT JOIN suppliers s ON s.id=b.supplier_id
            WHERE b.drug_id=?""" + self._bsql("b.") + " ORDER BY b.expiry ASC, b.id ASC", (drug_id,)).fetchall()
        return [dict(r) for r in rows]

    def _deduct_fefo(self, c, drug_id, qty_units, user, ref):
        """Deduct qty_units from nearest-expiry batches first. Returns
        list of (batch_id, taken_units, buy_price_unit). Raises ValueError
        if stock is not enough. Caller owns the transaction.
        v5.7 (CRITICAL): batches whose expiry is in the past are NEVER
        sold — FEFO used to prefer them because they were earliest.
        Batches with no expiry date are sold LAST, not first."""
        remaining = int(qty_units)
        out = []
        today = _today()
        rows = c.execute(
            """SELECT * FROM batches WHERE drug_id=? AND qty_units>0
            AND (expiry='' OR expiry IS NULL OR expiry>=?)""" + self._bsql() + """
            ORDER BY (expiry='' OR expiry IS NULL) ASC, expiry ASC, id ASC""",
            (drug_id, today)).fetchall()
        for b in rows:
            if remaining <= 0:
                break
            take = min(int(b["qty_units"]), remaining)
            c.execute("UPDATE batches SET qty_units=qty_units-? WHERE id=?", (take, b["id"]))
            c.execute(
                """INSERT INTO stock_movements (drug_id, batch_id, qty_units, kind, ref, user, created_at)
                VALUES (?,?,?,?,?,?,?)""",
                (drug_id, b["id"], -take, "sale", ref, user, _now()))
            out.append((b["id"], take, float(b["buy_price_unit"] or 0)))
            remaining -= take
        if remaining > 0:
            expired = c.execute(
                """SELECT COALESCE(SUM(qty_units),0) FROM batches
                WHERE drug_id=? AND qty_units>0 AND expiry<>'' AND expiry<?""" + self._bsql(),
                (drug_id, today)).fetchone()[0]
            if expired:
                raise ValueError("المخزون المتاح منتهي الصلاحية — اعزله أولاً قبل البيع")
            raise ValueError("المخزون غير كافٍ")
        return out

    def sellable_stock(self, drug_id):
        """v5.7: units that may actually be sold (not expired). The POS
        pre-check used to count expired stock as available."""
        row = self.conn.execute(
            """SELECT COALESCE(SUM(qty_units),0) FROM batches
            WHERE drug_id=? AND qty_units>0
            AND (expiry='' OR expiry IS NULL OR expiry>=?)""" + self._bsql(),
            (drug_id, _today())).fetchone()
        return int(row[0])

    def available_stock(self, drug_id):
        """v6.76: اللي فعلاً متاح للبيع = القابل للبيع − المحجوز للدليفري.

        نفس رقم sellable_stock لما مفيش أي حجز، وبيقل بس لما تكون فيه
        طلبية دليفري خرجت مع السواق ولسه ما اتسلمتش."""
        base = self.sellable_stock(drug_id)
        try:
            row = self.conn.execute(
                "SELECT COALESCE(SUM(qty_units),0) s FROM delivery_reservations"
                " WHERE drug_id=? AND (released_at IS NULL OR released_at='')",
                (drug_id,)).fetchone()
            reserved = int(row["s"] or 0) if row else 0
        except Exception:
            reserved = 0
        return max(0, base - reserved)

    @_atomic
    def adjust_stock(self, drug_id, qty_units_delta, reason, user, batch_no="", expiry=""):
        # v6.94: تعديل المخزون للمدير بس — الحماية في طبقة البيانات
        # (كانت في الشاشة بس، فكاشير فاتح Python console كان يقدر يناديها).
        self._guard_admin()
        c = self.conn.cursor()
        if qty_units_delta > 0:
            # v5.7: a positive adjustment no longer invents expiry
            # 2027-12-31 and zero cost — the batch is dateless (sold
            # last by FEFO) and valued at the drug's current buy price.
            exp = _parse_expiry(expiry) if expiry else ""
            if exp and exp < _today():
                raise ValueError("تاريخ الصلاحية في الماضي — لا يمكن إضافة تشغيلة منتهية")
            drug = self.get_drug(drug_id)
            buy_unit = 0.0
            if drug:
                buy_unit = _round(float(drug.get("buy_price") or 0) / units_per_box(drug))
            c.execute(
                """INSERT INTO batches (drug_id, batch_no, expiry, qty_units,
                buy_price_unit, created_at, branch_id) VALUES (?,?,?,?,?,?,?)""",
                (drug_id, batch_no or "ADJ", exp,
                 qty_units_delta, buy_unit, _now(), self._wb()))
            batch_id = c.lastrowid
        else:
            batch_id = None
            self._deduct_fefo(c, drug_id, -qty_units_delta, user, "adjust")
        c.execute(
            """INSERT INTO stock_movements (drug_id, batch_id, qty_units, kind, ref, user, created_at)
            VALUES (?,?,?,?,?,?,?)""",
            (drug_id, batch_id, qty_units_delta, "adjust", reason, user, _now()))
        self._audit_row(user, "adjust_stock", "drug %s delta %d (%s)" % (drug_id, qty_units_delta, reason),
                        entity="drug", entity_id=drug_id,
                        after={"delta_units": qty_units_delta, "reason": reason, "batch_no": batch_no or ""})
        self.conn.commit()

    def _low_stock_sql(self, extra=""):
        """SQL filter for "at or below min_stock", mirroring low_stock().

        v6.31: the dashboard used to call low_stock(), which builds dicts for
        the whole catalog (~400ms) on every visit. This one query lets SQLite
        do the filtering so a caller can ask for just the rows it shows.
        v6.32: the old 10,000-drug window is gone, so the list and the count
        cover the whole catalog instead of silently stopping at 10k."""
        return (
            "SELECT * FROM (\n"
            "  SELECT d.*, COALESCE((SELECT SUM(b.qty_units) FROM batches b\n"
            "    WHERE b.drug_id=d.id AND b.qty_units>0" + self._bsql("b.") + "),0)\n"
            "    - COALESCE((SELECT SUM(r.qty_units) FROM delivery_reservations r\n"
            "      WHERE r.drug_id=d.id AND (r.released_at IS NULL OR r.released_at='')),0)\n"
            "    AS stock_units\n"
            "  FROM (SELECT * FROM drugs WHERE active=1 ORDER BY trade_en) d\n"
            "  WHERE COALESCE(d.min_stock,0)>0\n"
            ") WHERE stock_units <= min_stock * MAX(1,\n"
            "  COALESCE(strips_per_box,1)*COALESCE(tablets_per_strip,1))" + extra
        )

    def low_stock(self, limit=None):
        """Drugs at or below their minimum stock, across the whole catalog.
        limit=None returns every row; limit=N returns the first N (with the
        full count available from low_stock_count())."""
        sql = self._low_stock_sql(" ORDER BY trade_en" + (" LIMIT ?" if limit is not None else ""))
        rows = (self.conn.execute(sql, (int(limit),)).fetchall() if limit is not None
                else self.conn.execute(sql).fetchall())
        out = []
        for r in rows:
            d = dict(r)
            d["stock_units"] = int(d.get("stock_units") or 0)
            d["stock_boxes"] = round(d["stock_units"] / units_per_box(d), 2)
            out.append(d)
        return out

    def low_stock_count(self):
        """Row count matching low_stock(), computed in SQL."""
        try:
            row = self.conn.execute(
                "SELECT COUNT(*) c FROM (" + self._low_stock_sql() + ")").fetchone()
            return int(row["c"])
        except Exception:
            return len(self.low_stock())

    def expiry_alert_days(self):
        """v6.62: عتبات تنبيه الصلاحية — إعداد لكل صيدلية (3 و6 شهور افتراضياً)."""
        def _days(key, default):
            try:
                v = int(float(self.get_setting(key, "") or default))
                return v if v > 0 else default
            except Exception:
                return default
        near = _days("expiry_near_days", 90)
        far = _days("expiry_far_days", 180)
        if far < near:
            far = near
        return near, far

    def expiry_report(self, near_days=None, far_days=None):
        """v6.62: الصلاحية على ثلاث درجات — منتهية، قريبة (حتى near)، وبعيدة (حتى far).
        قراءة فقط: مفيش أي خصم أو شطب تلقائي لأي كمية."""
        if near_days is None or far_days is None:
            _n, _f = self.expiry_alert_days()
            near_days = near_days if near_days is not None else _n
            far_days = far_days if far_days is not None else _f
        today = date.today().isoformat()
        near_limit = (date.today() + timedelta(days=int(near_days))).isoformat()
        out = {"expired": [], "near": [], "far": [], "near_days": int(near_days), "far_days": int(far_days)}
        for b in self.near_expiry(int(far_days)):
            exp = (b.get("expiry") or "")
            if not exp:
                continue
            if exp < today:
                out["expired"].append(b)
            elif exp <= near_limit:
                out["near"].append(b)
            else:
                out["far"].append(b)
        return out

    def expiry_dashboard(self, near_days=None, far_days=None, samples=(4, 6, 4)):
        """v7.41: أرقام الصلاحية للوحة البداية + عيّنة صغيرة من كل درجة.

        expiry_report() بتبني dict لكل تشغيلة قريبة الانتهاء عشان اللوحة
        تستخدم منهم ٣ أعداد و١٤ صف — على كتالوج كبير ده آلاف الصفوف بتتبني
        وتترمي في كل تحديث للوحة. هنا الأعداد بتتحسب في SQL، والعيّنات
        بتيجي بـ LIMIT من فهرس الصلاحية. نفس مفاتيح expiry_report (زائد
        *_count)، فالعرض ما اتغيرش.
        """
        if near_days is None or far_days is None:
            _n, _f = self.expiry_alert_days()
            near_days = near_days if near_days is not None else _n
            far_days = far_days if far_days is not None else _f
        today = date.today().isoformat()
        near_limit = (date.today() + timedelta(days=int(near_days))).isoformat()
        far_limit = (date.today() + timedelta(days=int(far_days))).isoformat()
        row = self.conn.execute(
            "SELECT SUM(CASE WHEN b.expiry<? THEN 1 ELSE 0 END) expired,\n"
            " SUM(CASE WHEN b.expiry>=? AND b.expiry<=? THEN 1 ELSE 0 END) near,\n"
            " SUM(CASE WHEN b.expiry>? AND b.expiry<=? THEN 1 ELSE 0 END) far\n"
            " FROM batches b WHERE b.qty_units>0 AND b.expiry<>''" + self._bsql("b."),
            (today, today, near_limit, near_limit, far_limit)).fetchone()
        counts = [int(row["expired"] or 0), int(row["near"] or 0), int(row["far"] or 0)]

        def sample(where, params, count):
            if count <= 0:
                return []
            rows = self.conn.execute(
                "SELECT b.*, d.trade_en, d.trade_ar FROM batches b\n"
                " JOIN drugs d ON d.id=b.drug_id\n"
                " WHERE b.qty_units>0 AND b.expiry<>''" + self._bsql("b.")
                + " AND " + where + " ORDER BY b.expiry ASC LIMIT ?",
                tuple(params) + (int(count),)).fetchall()
            return [dict(r) for r in rows]

        return {
            "expired": sample("b.expiry<?", (today,), min(counts[0], samples[0])),
            "near": sample("b.expiry>=? AND b.expiry<=?", (today, near_limit),
                          min(counts[1], samples[1])),
            "far": sample("b.expiry>? AND b.expiry<=?", (near_limit, far_limit),
                         min(counts[2], samples[2])),
            "expired_count": counts[0], "near_count": counts[1], "far_count": counts[2],
            "near_days": int(near_days), "far_days": int(far_days),
        }

    def near_expiry(self, days=90):
        limit = (date.today() + timedelta(days=days)).isoformat()
        rows = self.conn.execute(
            """SELECT b.*, d.trade_en, d.trade_ar FROM batches b
            JOIN drugs d ON d.id=b.drug_id
            WHERE b.qty_units>0 AND b.expiry<>'' AND b.expiry<=?""" + self._bsql("b.") + """
            ORDER BY b.expiry ASC""", (limit,)).fetchall()
        return [dict(r) for r in rows]

    # ---------- sales ----------
    def _invoice_counter_path(self):
        """v5.7: high-water mark for invoice numbers, stored in a small
        file NEXT TO the DB. A restore copies an old DB file over the
        live one, so a counter kept inside the DB would roll back and
        re-issue numbers already given to customers on paper."""
        return os.path.join(os.path.dirname(os.path.abspath(self.path)),
                            "invoice_counter.txt")

    def _invoice_highwater(self):
        try:
            with open(self._invoice_counter_path(), encoding="utf-8") as f:
                return int((f.read() or "0").strip() or 0)
        except Exception:
            return 0

    def _invoice_bump(self, n):
        try:
            if int(n) > self._invoice_highwater():
                with open(self._invoice_counter_path(), "w", encoding="utf-8") as f:
                    f.write(str(int(n)))
        except Exception:
            pass

    def next_invoice_no(self):
        # v5.0: MAX+1, not COUNT+1 — deleted/returned sales no longer
        # recycle a number, and the UNIQUE index (migration) enforces it.
        row = self.conn.execute(
            "SELECT MAX(CAST(SUBSTR(invoice_no,5) AS INTEGER)) m "
            "FROM sales WHERE invoice_no LIKE 'INV-%'").fetchone()
        n = max(int(row["m"] or 0), self._invoice_highwater())
        return "INV-%06d" % (n + 1)

    def _validate_sale_lines(self, items):
        """v5.7: one validation for every sale/edit path (PC, mobile,
        edit). Returns (lines, subtotal) where lines are
        (drug, pack_level, qty_disp, qty_units, unit_price, line_total).
        Rejects: fractional qty at ANY pack level (a 0.5 pill used to
        be charged but 0 units deducted), negative/non-finite prices.
        Lines with qty<=0 are skipped; an all-skipped list is an
        empty invoice."""
        subtotal = 0.0
        lines = []
        for it in items:
            drug = it["drug"]
            try:
                qty_disp = float(it["qty_display"])
            except (TypeError, ValueError):
                raise ValueError("كمية غير صالحة في الفاتورة")
            if qty_disp <= 0:
                continue
            if qty_disp != int(qty_disp):
                raise ValueError("الكمية يجب أن تكون عدداً صحيحاً (بدون كسور) — حتى للحبة الواحدة")
            if it["pack_level"] not in allowed_units(drug):
                raise ValueError("الوحدة %s غير متاحة لهذا الشكل الصيدلاني" % it["pack_level"])
            # v6.16: an explicit "unit_price" on the line is the price
            # the cashier SAW for that line (the phone invoice-edit
            # flow prices existing lines at what they were sold at —
            # see edit_sale_from_items). Without it the edit silently
            # re-priced old lines at TODAY'S catalog price after any
            # price update: the phone showed one total, the server
            # saved another, and cash approvals could be rejected with
            # "المدفوع أقل من الإجمالي". No create path sends this key,
            # so selling prices stay catalog-driven.
            if it.get("unit_price") is not None:
                try:
                    up = float(it["unit_price"])
                except (TypeError, ValueError):
                    raise ValueError("سعر بيع غير صالح للدواء %s" % drug.get("trade_en", ""))
            else:
                up = unit_price(drug, it["pack_level"])
            if up < 0 or not math.isfinite(up):
                raise ValueError("سعر بيع غير صالح للدواء %s" % drug.get("trade_en", ""))
            qty_units = units_for_qty(drug, it["pack_level"], qty_disp)
            # v6.3: per-line discount. An explicit "discount" on the
            # item is the TOTAL for the line (PC cart / phone edit,
            # where the cashier may have changed or removed it).
            # Without one, the drug's own default discount applies
            # automatically. line_total is NET of the line discount,
            # so subtotal (and profit, which uses line_total) already
            # counts it — the sale-level discount stays separate.
            if "discount" in it and it["discount"] is not None:
                try:
                    line_disc = _round(float(it["discount"]))
                except (TypeError, ValueError):
                    raise ValueError("خصم سطر غير صالح")
                if line_disc < 0 or line_disc > _round(up * qty_disp):
                    raise ValueError("خصم السطر يجب أن يكون بين صفر وإجمالي السطر")
            else:
                line_disc = drug_default_line_discount(drug, up, qty_disp)
            line_total = _round(up * qty_disp - line_disc)
            if line_total < 0:
                raise ValueError("إجمالي سطر غير صالح")
            subtotal += line_total
            lines.append((drug, it["pack_level"], qty_disp, qty_units, up, line_total, line_disc))
        if not lines:
            raise ValueError("الفاتورة فارغة")
        return lines, subtotal

    def _check_credit(self, customer_id, new_unpaid, old_unpaid=0.0, old_customer_id=None):
        """v5.7: credit rules in one place, enforced for PC, mobile and
        edit alike (they used to live only in the PC POS dialog):
        a customer must exist, and balance + new unpaid must stay
        within the credit limit (limit 0 = unlimited, as before)."""
        if not customer_id:
            raise ValueError("البيع الآجل يحتاج عميل مسجل")
        row = self.conn.execute("SELECT id, balance, credit_limit, branch_id FROM customers WHERE id=?",
                                (customer_id,)).fetchone()
        if not row:
            raise ValueError("العميل غير موجود")
        self._check_customer_branch(row)
        limit = float(row["credit_limit"] or 0)
        if limit > 0:
            base = float(row["balance"] or 0)
            if old_customer_id == customer_id:
                base -= float(old_unpaid or 0)
            if base + float(new_unpaid or 0) > limit:
                raise ValueError("العميل وصل لحد الائتمان المسموح (%.2f ج.م)" % limit)
        return row

    def _split_lines(self, c, sale_id, invoice_no, lines, cashier):
        """v5.7: deduct FEFO and write sale_items. The LAST split row
        takes the remainder, so split rows can no longer sum to 0.01
        more than the invoice total (each row used to be rounded alone)."""
        for drug, pack_level, qty_disp, qty_units, up, line_total, line_disc in lines:
            allocs = self._deduct_fefo(c, drug["id"], qty_units, cashier, invoice_no)
            qd_done = 0.0
            lt_done = 0.0
            ld_done = 0.0
            for k, (batch_id, taken, buy_unit) in enumerate(allocs):
                if k == len(allocs) - 1:
                    qd = _round(qty_disp - qd_done)
                    lt = _round(line_total - lt_done)
                    ld = _round(line_disc - ld_done)
                else:
                    frac = taken / qty_units
                    qd = _round(qty_disp * frac)
                    lt = _round(line_total * frac)
                    ld = _round(line_disc * frac)
                    qd_done += qd
                    lt_done += lt
                    ld_done += ld
                c.execute(
                    """INSERT INTO sale_items (sale_id, drug_id, batch_id, pack_level,
                    qty_display, qty_units, unit_price, buy_price_unit, line_total, line_discount,
                    unit_label)
                    VALUES (?,?,?,?,?,?,?,?,?,?,?)""",
                    (sale_id, drug["id"], batch_id, pack_level,
                     qd, taken, up, buy_unit, lt, ld,
                     unit_label(drug, pack_level)))

    @_atomic
    def create_sale(self, cashier, items, discount=0.0, payment_method="cash",
                    customer_id=None, paid=None, shift_id=None, source="pc",
                    client_ref="", discount_pct=0.0, extra_discount=0.0,
                    delivery_fee=0.0):
        """items: list of dicts {drug, pack_level, qty_display}.
        Returns (sale_id, invoice_no, total, change). Raises ValueError
        on insufficient stock / invalid amounts. All writes are in one
        transaction — any failure rolls everything back (v5.0).
        client_ref: optional mobile idempotency key — a retry with the
        same key returns the ORIGINAL sale instead of selling twice.
        v5.7: payment_method is whitelisted; credit needs a real
        customer and honours the credit limit; the customer balance
        grows by (total - paid), not by the full total; card/credit
        cannot be overpaid; a credit sale with no payment records
        paid=0 (it used to record paid=total while still adding the
        full debt)."""
        # v7.01: "prepaid" طريقة دفع حقيقية — فلوس اتقبضت قبل التسليم،
        # مش بتلمس درج الشيفت، وبتظهر في التقارير لوحدها.
        if payment_method not in ("cash", "card", "credit", "wallet", "prepaid"):
            raise ValueError("طريقة دفع غير صالحة")
        if client_ref:
            row = self.conn.execute(
                "SELECT * FROM sales WHERE client_ref=?", (client_ref,)).fetchone()
            if row:
                return row["id"], row["invoice_no"], float(row["total"]), float(row["change_amount"])
        # v6.93: بوابة الترخيص — البيع الجديد بس، والحجب مقفول افتراضياً.
        # بعد فحص client_ref فوق عن قصد: إعادة إرسال فاتورة اتعملت خلاص
        # لازم ترجّع الفاتورة نفسها، مش رفض بسبب ترخيص خلص بعدها.
        try:
            import licensing as _licence
            _licence_block = _licence.sale_blocked_message(self)
        except Exception:
            _licence_block = ""
        if _licence_block:
            raise ValueError(_licence_block)
        c = self.conn.cursor()
        sale_branch = self._wb()
        lines, subtotal = self._validate_sale_lines(items)
        discount, discount_pct, extra_discount, _pct_amount, total = self._sale_totals(
            subtotal, discount, discount_pct, extra_discount)
        # v7.01: رسوم التوصيل بند مسجّل باسمه، بعد الخصومات، وسطر لوحده —
        # إجمالي العميل هو هو اللي اتقاله في الطلبية بالقرش.
        delivery_fee = _clean_fee(delivery_fee)
        if delivery_fee:
            total = _round(total + delivery_fee)
        if paid is None:
            paid = 0.0 if payment_method == "credit" else total
        try:
            paid = float(paid)
        except (TypeError, ValueError):
            raise ValueError("مبلغ مدفوع غير صالح")
        if paid < 0:
            raise ValueError("المبلغ المدفوع لا يمكن أن يكون سالباً")
        if payment_method in ("card", "credit", "wallet", "prepaid") and paid > total:
            raise ValueError("المبلغ المدفوع أكبر من الإجمالي")
        if payment_method in ("cash", "card", "wallet", "prepaid") and paid < total:
            raise ValueError("المبلغ المدفوع أقل من الإجمالي")
        if payment_method == "credit":
            self._check_credit(customer_id, total - paid)
        change = _round(max(0.0, paid - total)) if payment_method == "cash" else 0.0
        # v7.11: إعادة فحص الوردية جوه قفل الكتابة. الموبايل بيختار ورديته
        # قبل ما يكتب، فلو اللابتوب قفل الوردية في اللحظة دي الفاتورة كانت
        # بتتسجل على درج مقفول ومحدش يعرف. دلوقتي بتتحفظ من غير وردية
        # (بتظهر في «مبيعات بدون وردية» بتاعة الوردية اللي بعدها) —
        # ومش بنرفض بيع على الكاشير أبداً.
        if shift_id is not None:
            try:
                self.conn.execute("BEGIN IMMEDIATE")
            except sqlite3.OperationalError:
                pass
            _sh = self.conn.execute(
                "SELECT status FROM shifts WHERE id=?", (shift_id,)).fetchone()
            if not _sh or (_sh["status"] or "") != "open":
                shift_id = None
        # Insert with retry: PC POS and the mobile server use different
        # connections and can both compute the same next number — the
        # UNIQUE index rejects the loser, we retry with a fresh number.
        sale_id = None
        invoice_no = None
        for _attempt in range(5):
            invoice_no = self.next_invoice_no()
            try:
                c.execute(
                    """INSERT INTO sales (invoice_no, date, cashier, customer_id, subtotal,
                    discount, total, paid, change_amount, payment_method, status, shift_id, created_at,
                    source, printed_at, client_ref, branch_id, discount_pct, extra_discount,
                    delivery_fee)
                    VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                    (invoice_no, _today(), cashier, customer_id, _round(subtotal),
                     _round(discount), total, _round(paid), change,
                     payment_method, "completed", shift_id, _now(),
                     source or "pc", "", client_ref or "", sale_branch,
                     _round(discount_pct), _round(extra_discount), delivery_fee))
                sale_id = c.lastrowid
                break
            except sqlite3.IntegrityError:
                if _attempt == 4:
                    try:
                        self.conn.rollback()
                    except Exception:
                        pass
                    raise ValueError("تعذر إنشاء رقم فاتورة فريد — أعد المحاولة")
                continue
        self._split_lines(c, sale_id, invoice_no, lines, cashier)
        if payment_method == "credit" and customer_id:
            c.execute("UPDATE customers SET balance=balance+? WHERE id=?",
                      (_round(total - paid), customer_id))
        self._audit_row(cashier, "sale", "%s total %.2f pay=%s" % (invoice_no, total, payment_method),
                        entity="sale", entity_id=sale_id,
                        after={"invoice": invoice_no, "total": total, "discount": _round(discount),
                               "discount_pct": _round(discount_pct),
                               "extra_discount": _round(extra_discount),
                               "paid": _round(paid), "payment": payment_method,
                               "delivery_fee": delivery_fee,
                               "customer_id": customer_id, "lines": len(lines), "via": source or "pc"},
                        branch_id=sale_branch, shift_id=shift_id)
        self.conn.commit()
        try:
            self._invoice_bump(int(invoice_no[4:]))
        except Exception:
            pass
        return sale_id, invoice_no, total, change

    def create_sale_from_items(self, cashier, items_spec, discount=0.0,
                               payment_method="cash", customer_id=None,
                               paid=None, shift_id=None, source="mobile",
                               client_ref="", discount_pct=0.0, extra_discount=0.0,
                               delivery_fee=0.0):
        """Shared by PC POS and the mobile server: items_spec is a list
        of {drug_id, unit, qty} (unit = box/strip/pill). Drugs are
        resolved here, then the SAME create_sale() runs — same FEFO
        deduction, same stock checks, same profit math. No second
        copy of the sale formula exists."""
        if not isinstance(items_spec, list):
            raise ValueError("بيانات أصناف غير صالحة")
        items = []
        for spec in items_spec:
            if not isinstance(spec, dict):
                raise ValueError("بيانات صنف غير صالحة")
            try:
                drug_id = int(spec.get("drug_id"))
            except (TypeError, ValueError):
                raise ValueError("رقم دواء غير صالح")
            drug = self.get_drug(drug_id)
            if not drug:
                raise ValueError("دواء غير موجود (id=%s)" % drug_id)
            unit = (spec.get("unit") or "box")
            unit = str(unit).strip()
            if unit not in ("box", "strip", "pill") and not (
                    unit.startswith("u:") and unit[2:].isdigit()):
                # v5.7: an unknown unit used to silently default to the
                # most expensive pack (box) — fail loudly instead.
                raise ValueError("وحدة غير صالحة: %s" % unit)
            try:
                qty = float(spec.get("qty") or 0)
            except (TypeError, ValueError):
                raise ValueError("كمية غير صالحة")
            if qty <= 0:
                continue
            spec_item = {"drug": drug, "pack_level": unit,
                         "qty_display": qty}
            # v6.99: سعر السطر لو جاي مع الطلب (تسليم طلبية دليفري بس —
            # العميل وافق على السعر ده والسواق حصّل عليه). الكاشير والموبايل
            # مش بيبعتوا المفتاح ده، فسعرهم يفضل من الكتالوج زي ما هو.
            if spec.get("unit_price") is not None:
                spec_item["unit_price"] = spec.get("unit_price")
            if "discount" in spec and spec.get("discount") is not None:
                spec_item["discount"] = spec.get("discount")
            items.append(spec_item)
        if not items:
            raise ValueError("الفاتورة فارغة")
        return self.create_sale(cashier, items, discount=discount,
                                payment_method=payment_method,
                                customer_id=customer_id, paid=paid,
                                shift_id=shift_id, source=source,
                                client_ref=client_ref, discount_pct=discount_pct,
                                extra_discount=extra_discount,
                                delivery_fee=delivery_fee)

    def pending_phone_invoices(self):
        """Phone invoices saved from the phone, not printed yet."""
        rows = self.conn.execute(
            """SELECT s.*, COALESCE(cu.name,'') AS customer_name FROM sales s
            LEFT JOIN customers cu ON cu.id=s.customer_id
            WHERE s.source='mobile' AND s.status='completed'
            AND (s.printed_at IS NULL OR s.printed_at='')""" + self._ssql("s.") + """
            ORDER BY s.id DESC""").fetchall()
        return [dict(r) for r in rows]

    def phone_invoices(self, limit=50):
        rows = self.conn.execute(
            """SELECT s.*, COALESCE(cu.name,'') AS customer_name FROM sales s
            LEFT JOIN customers cu ON cu.id=s.customer_id
            WHERE s.source='mobile'""" + self._ssql("s.") + " ORDER BY s.id DESC LIMIT ?", (limit,)).fetchall()
        return [dict(r) for r in rows]

    def get_all_sales(self, date_from=None, date_to=None, source=None,
                      payment=None, customer="", invoice_no="", limit=500):
        """v4.2 — كل الفواتير (الأحدث أولاً) مع فلاتر اختيارية.
        date_from/date_to بصيغة YYYY-MM-DD (شامل). source: 'pc' أو
        'mobile' أو None للكل. payment: 'cash'/'card'/'credit' أو None.
        customer/invoice_no: بحث جزئي بالنص. item_count = عدد الأصناف."""
        if date_from:
            date_from = _validate_day(date_from)
        if date_to:
            date_to = _validate_day(date_to)
        sql = """SELECT s.*, COALESCE(cu.name,'') AS customer_name,
                 (SELECT COUNT(*) FROM sale_items si WHERE si.sale_id=s.id) AS item_count
                 FROM sales s LEFT JOIN customers cu ON cu.id=s.customer_id
                 WHERE 1=1""" + self._ssql("s.")
        params = []
        if date_from:
            sql += " AND s.date>=?"
            params.append(date_from)
        if date_to:
            sql += " AND s.date<=?"
            params.append(date_to)
        if source:
            sql += " AND s.source=?"
            params.append(source)
        if payment:
            sql += " AND s.payment_method=?"
            params.append(payment)
        if customer:
            sql += " AND cu.name LIKE ?"
            params.append("%" + customer + "%")
        if invoice_no:
            sql += " AND s.invoice_no LIKE ?"
            params.append("%" + invoice_no + "%")
        sql += " ORDER BY s.id DESC LIMIT ?"
        params.append(limit)
        rows = self.conn.execute(sql, params).fetchall()
        return [dict(r) for r in rows]

    def mark_printed(self, sale_id):
        # v5.7: was a silent no-op on unknown or returned sales.
        cur = self.conn.execute(
            "UPDATE sales SET printed_at=? WHERE id=? AND status='completed'",
            (_now(), sale_id))
        if cur.rowcount == 0:
            raise ValueError("لا يمكن طباعة هذه الفاتورة — غير موجودة أو مُرجعة")
        self.conn.commit()
        return True

    def get_sale(self, sale_id):
        row = self.conn.execute("SELECT * FROM sales WHERE id=?", (sale_id,)).fetchone()
        return dict(row) if row else None

    def get_sale_items(self, sale_id):
        rows = self.conn.execute(
            """SELECT si.*, d.trade_en, d.trade_ar, d.dosage_value
            FROM sale_items si
            JOIN drugs d ON d.id=si.drug_id WHERE si.sale_id=?
            ORDER BY si.id""", (sale_id,)).fetchall()
        return [dict(r) for r in rows]

    @staticmethod
    def group_sale_items(items):
        """v6.10: group split FEFO rows into ONE display line per
        (drug_id, pack_level, unit_price).

        create_sale writes one sale_items row per batch allocation, so
        a drug sold from 2 batches has 2 rows for the same drug+unit.
        The raw rows stay in the DB (FEFO/restock accounting must not
        change); only the DISPLAY/EDIT view is grouped. Sums:
        qty_display, qty_units, line_total, line_discount. unit_price
        is the same on every split row; buy_price_unit is the
        qty-weighted average across the split rows, so profit shown
        for the grouped line is correct. batch_id is None: a grouped
        line is not one batch.
        """
        grouped = {}
        order = []
        for item in items:
            key = (item.get("drug_id"), item.get("pack_level"),
                   float(item.get("unit_price") or 0))
            cur = grouped.get(key)
            if cur is None:
                cur = dict(item)
                cur["batch_id"] = None
                cur["_w_buy"] = float(cur.get("buy_price_unit") or 0) * int(
                    cur.get("qty_units") or 0)
                grouped[key] = cur
                order.append(cur)
                continue
            qty = int(item.get("qty_units") or 0)
            cur["_w_buy"] += float(item.get("buy_price_unit") or 0) * qty
            cur["qty_display"] = _round(
                float(cur.get("qty_display") or 0) +
                float(item.get("qty_display") or 0))
            cur["qty_units"] = int(cur.get("qty_units") or 0) + qty
            cur["line_total"] = _round(
                float(cur.get("line_total") or 0) +
                float(item.get("line_total") or 0))
            cur["line_discount"] = _round(
                float(cur.get("line_discount") or 0) +
                float(item.get("line_discount") or 0))
        for cur in order:
            units = int(cur.get("qty_units") or 0)
            cur["buy_price_unit"] = _round(cur.pop("_w_buy") / units) if units else 0.0
        return order

    def get_grouped_sale_items(self, sale_id):
        """v6.10: the invoice lines as the user sees/edits them — one
        line per drug+unit, split FEFO rows merged (see group_sale_items).
        Use this for invoice detail, invoice editing and receipts.
        get_sale_items() keeps returning the raw split rows for
        restock/return accounting."""
        return self.group_sale_items(self.get_sale_items(sale_id))

    @_atomic
    def _deny_employee_invoice_change(self, user):
        if self.user_role(user) == "cashier":
            raise PermissionError("إلغاء أو تعديل الفاتورة للمدير فقط")

    @_atomic
    def return_sale(self, sale_id, user, *a, **k):
        """v7.33: المرتجع بقى متاح للكاشير كمان، مش للمدير بس.

        تعديل محتوى الفاتورة (edit_sale) لسه للمدير فقط — اللي انفتح هو
        المرتجع الكامل بس، وبشروط بتحمي الدرج:
          * الكاشير لازم يكون فاتح وردية، والاسترداد بيتخصم من درجها
            (قبل كده كان بيقع على وردية الفاتورة الأصلية لو مفيش وردية،
            فالفلوس تطلع من درج اتقفل من زمان).
          * الفاتورة لازم تكون من نفس فرع الكاشير (لو الاتنين معروفين).
        كل حاجة بعد كده بتتسجل في سجل النشاط باسم اللي عمل المرتجع
        (الكاشير + المبلغ + الأصناف) — جوه نفس المعاملة.
        """
        kw = dict(k)
        if self.user_role(user) == "cashier":
            if not a and kw.get("return_shift_id") is None:
                sh = self.open_shift_for(user)
                if not sh:
                    raise ValueError(
                        "افتح وردية الأول — المرتجع بيتخصم من درج الوردية المفتوحة")
                kw["return_shift_id"] = sh["id"]
            try:
                row = self.conn.execute(
                    "SELECT branch_id FROM sales WHERE id=?", (sale_id,)).fetchone()
                sb = row["branch_id"] if row is not None else None
                ub = self.user_branch_id(user)
                if sb is not None and ub is not None and int(sb) != int(ub):
                    raise PermissionError("الفاتورة دي لفرع تاني — المرتجع من فرعها بس")
            except PermissionError:
                raise
            except Exception:
                pass
        return self._return_sale_impl(sale_id, user, *a, **kw)

    def _return_sale_impl(self, sale_id, user, return_shift_id=None,
                    refund_method=None, reason=""):
        """Full return of a completed sale: restock batches, reverse credit.
        STEP2 (2B): the sale keeps its ORIGINAL shift_id — the return is
        recorded in sale_returns with return_shift_id, so the RETURNING
        shift's drawer records the refund and the original shift's
        history is never retroactively changed. return_shift_id=None
        means "same shift as the sale" (old callers, backfill-compatible).
        Raises ValueError on an unknown sale / already-returned sale /
        unknown returning shift. Writes sale_returns + audit_log in the
        same atomic transaction (v6.19 — every void is logged, from the
        PC dialog, the invoices list, or the mobile delete button)."""
        c = self.conn.cursor()
        sale = c.execute("SELECT * FROM sales WHERE id=?", (sale_id,)).fetchone()
        if not sale or sale["status"] != "completed":
            raise ValueError("لا يمكن إرجاع هذه الفاتورة")
        # v7.11: القفل الحقيقي على المرتجع. أول كتابة في المعاملة شرطية
        # على الحالة، فاللي بيوصل متأخر (جهاز تاني، أو نفس الشاشة دوسة
        # مرتين) بيرجع برسالة من غير ما يرجّع مخزون ولا يسجل استرداد
        # تاني. قبل كده الفحص كان في بايثون بس، فاتنين يقدروا يرجّعوا
        # نفس الفاتورة: مخزون مرتين واسترداد مرتين في الدرج.
        claimed = c.execute(
            "UPDATE sales SET status='returned' WHERE id=? AND status='completed'",
            (sale_id,))
        if claimed.rowcount != 1:
            try:
                self.conn.rollback()
            except Exception:
                pass
            raise ValueError("الفاتورة دي مرتجعة خلاص")
        if return_shift_id is None:
            return_shift_id = sale["shift_id"]
        elif c.execute("SELECT id FROM shifts WHERE id=?",
                       (return_shift_id,)).fetchone() is None:
            raise ValueError("الوردية المُرجعة غير موجودة")
        items = c.execute("SELECT * FROM sale_items WHERE sale_id=?", (sale_id,)).fetchall()
        for it in items:
            # v5.0: never restore stock blindly — if the original batch
            # is gone (deleted/NULL), recreate a return batch so the
            # refunded units are actually back in stock.
            cur = c.execute("UPDATE batches SET qty_units=qty_units+? WHERE id=?",
                            (it["qty_units"], it["batch_id"]))
            if cur.rowcount == 0:
                c.execute(
                    """INSERT INTO batches (drug_id, batch_no, expiry, qty_units,
                    buy_price_unit, created_at, branch_id) VALUES (?,?,?,?,?,?,?)""",
                    (it["drug_id"], "RETURN-%s" % sale["invoice_no"], "",
                     it["qty_units"], it["buy_price_unit"], _now(), sale["branch_id"]))
                batch_id = c.lastrowid
            else:
                batch_id = it["batch_id"]
            c.execute(
                """INSERT INTO stock_movements (drug_id, batch_id, qty_units, kind, ref, user, created_at)
                VALUES (?,?,?,?,?,?,?)""",
                (it["drug_id"], batch_id, it["qty_units"], "return",
                 sale["invoice_no"], user, _now()))
        if sale["payment_method"] == "credit" and sale["customer_id"]:
            # v5.7: reverse only the unpaid part (total - paid), matching
            # what create_sale adds. Pre-v5.7 credit sales had their
            # recorded paid corrected by the v5.7 migration.
            c.execute("UPDATE customers SET balance=balance-? WHERE id=?",
                      (_round(float(sale["total"]) - float(sale["paid"] or 0)),
                       sale["customer_id"]))
        # (v7.11: الحالة اتقفلت فوق بأول المعاملة — مش هنا.)
        # STEP2 (2B): the refund belongs to the RETURNING shift.
        c.execute(
            """INSERT INTO sale_returns (sale_id, invoice_no, return_shift_id,
            cashier, returned_at, refund_method, total_refunded, reason)
            VALUES (?,?,?,?,?,?,?,?)""",
            (sale_id, sale["invoice_no"], return_shift_id, user, _now(),
             refund_method or sale["payment_method"],
             _cash_refund(sale), reason or ""))
        # v7.33: سجل النشاط بيقول الأصناف كمان، مش رقم الفاتورة بس —
        # عشان أي مرتجع (من الكاشير أو المدير) يبقى فيه مين رجّع، بكام،
        # وإيه اللي رجع بالظبط، وكمان مين باع الفاتورة الأصلية.
        _names = {}
        try:
            _ids = sorted({int(it["drug_id"]) for it in items})
            if _ids:
                _q = "SELECT id, trade_en FROM drugs WHERE id IN (%s)" % ",".join(
                    "?" * len(_ids))
                for _r in c.execute(_q, _ids).fetchall():
                    _names[int(_r["id"])] = _r["trade_en"] or ""
        except Exception:
            _names = {}
        _parts = []
        for it in items:
            _nm = _names.get(int(it["drug_id"])) or ("صنف #%s" % it["drug_id"])
            try:
                _qd = float(it["qty_display"] or 0) or float(it["qty_units"] or 0)
            except (TypeError, ValueError):
                _qd = 0.0
            _parts.append("%s ×%g" % (_nm, _qd))
        _items_txt = "، ".join(_parts)
        if len(_items_txt) > 700:
            _items_txt = _items_txt[:697] + "…"
        _refund = _cash_refund(sale)
        try:
            _seller = sale["cashier"] or ""
        except (IndexError, KeyError):
            _seller = ""
        _refund_method = refund_method or sale["payment_method"]
        # v6.19: every void is audit-logged inside the SAME transaction
        # (PC dialog, invoices list, mobile delete button — all callers).
        self._audit_row(
            user, "return_sale",
            "%s — استرداد %.2f (%s) — كاشير البيع: %s%s — أصناف: %s" % (
                sale["invoice_no"], _refund, _refund_method, _seller or "-",
                (" — " + reason) if reason else "", _items_txt or "-"),
            entity="sale", entity_id=sale_id,
            before={"status": sale["status"], "total": sale["total"]},
            after={"status": "returned", "refund": _refund,
                   "refund_method": _refund_method, "reason": reason or "",
                   "items": _items_txt, "sold_by": _seller, "returned_by": user,
                   "return_shift_id": return_shift_id},
            branch_id=sale["branch_id"], shift_id=return_shift_id if return_shift_id else _AUTO)
        self.conn.commit()

    def sale_returns_for_shift(self, shift_id):
        """STEP2 (2B): returns whose refund was paid out of this shift."""
        rows = self.conn.execute(
            "SELECT * FROM sale_returns WHERE return_shift_id=? ORDER BY id",
            (shift_id,)).fetchall()
        return [dict(r) for r in rows]

    @_atomic
    def edit_sale(self, sale_id, user, *a, **k):
        self._deny_employee_invoice_change(user)
        return self._edit_sale_impl(sale_id, user, *a, **k)

    def _edit_sale_impl(self, sale_id, user, items, discount=0.0, payment_method=None,
                  customer_id=None, paid=None, discount_pct=None, extra_discount=None):
        """Edit a COMPLETED invoice in ONE atomic transaction.

        items: list of dicts {drug, pack_level, qty_display} (same
        shape as create_sale). Returns dict with old/new totals,
        difference (new-old) and change.
        Stock logic: restock ALL old lines first (same batch-restore
        as return_sale — if the original batch is gone, a RETURN
        batch is recreated so the units really come back), then
        deduct the NEW lines with the SAME _deduct_fefo() the PC
        POS and the mobile server use. No parallel stock logic.
        Any failure (e.g. not enough stock for the new lines) rolls
        the whole edit back — the old invoice and its stock stay
        exactly as they were. Returned/cancelled invoices are
        refused. Invoice number and date never change; edited_at /
        edited_by are stamped, and the edit is written to audit_log.
        v5.7: payment_method=None keeps the sale's existing method
        (the old default "cash" silently converted a credit sale to
        cash); credit falls back to the sale's existing customer when
        the caller passes none (mobile edits of credit invoices used
        to always fail); the credit limit is checked against the
        post-edit balance; credit moves by (total - paid), not the
        full total; a printed invoice has printed_at cleared so it
        re-queues for reprint instead of keeping a stale print
        timestamp."""
        c = self.conn.cursor()
        sale = c.execute("SELECT * FROM sales WHERE id=?", (sale_id,)).fetchone()
        if not sale:
            raise ValueError("الفاتورة غير موجودة")
        if sale["status"] != "completed":
            raise ValueError("لا يمكن تعديل هذه الفاتورة — حالتها: %s (المُرجعة لا تُعدَّل)" % sale["status"])
        method = payment_method or sale["payment_method"]
        if method not in ("cash", "card", "credit", "wallet", "prepaid"):
            raise ValueError("طريقة دفع غير صالحة")
        if customer_id is None and method == "credit":
            customer_id = sale["customer_id"]
        old_total = float(sale["total"])
        old_paid = float(sale["paid"] or 0)
        old_lines = c.execute("SELECT * FROM sale_items WHERE sale_id=?", (sale_id,)).fetchall()
        # --- validate the NEW lines first (same rules as create_sale) ---
        lines, subtotal = self._validate_sale_lines(items)
        # v6.41: an edit that does not name the percent / extra discount
        # keeps the invoice's own values instead of silently clearing them.
        _pct = sale["discount_pct"] if discount_pct is None else discount_pct
        _extra = sale["extra_discount"] if extra_discount is None else extra_discount
        discount, discount_pct, extra_discount, _pct_amount, total = self._sale_totals(
            subtotal, discount, _pct, _extra)
        # v7.01: رسوم التوصيل المحفوظة على الفاتورة بتفضل زي ما هي —
        # التعديل مش بيلغي بند اتقبض فعلاً.
        _fee = _clean_fee(sale["delivery_fee"]) if "delivery_fee" in sale.keys() else 0.0
        if _fee:
            total = _round(total + _fee)
        if paid is None:
            paid = 0.0 if method == "credit" else total
        try:
            paid = float(paid)
        except (TypeError, ValueError):
            raise ValueError("مبلغ مدفوع غير صالح")
        if paid < 0:
            raise ValueError("المبلغ المدفوع لا يمكن أن يكون سالباً")
        if method in ("card", "credit", "wallet", "prepaid") and paid > total:
            raise ValueError("المبلغ المدفوع أكبر من الإجمالي")
        if method in ("cash", "card", "wallet", "prepaid") and paid < total:
            raise ValueError("المبلغ المدفوع أقل من الإجمالي")
        if method == "credit":
            self._check_credit(customer_id, total - paid,
                               old_unpaid=old_total - old_paid,
                               old_customer_id=sale["customer_id"])
        change = _round(max(0.0, paid - total)) if method == "cash" else 0.0
        # --- restock the OLD lines ---
        for it in old_lines:
            cur = c.execute("UPDATE batches SET qty_units=qty_units+? WHERE id=?",
                            (it["qty_units"], it["batch_id"]))
            if cur.rowcount == 0:
                c.execute(
                    """INSERT INTO batches (drug_id, batch_no, expiry, qty_units,
                    buy_price_unit, created_at, branch_id) VALUES (?,?,?,?,?,?,?)""",
                    (it["drug_id"], "RETURN-%s" % sale["invoice_no"], "",
                     it["qty_units"], it["buy_price_unit"], _now(), sale["branch_id"]))
                batch_id = c.lastrowid
            else:
                batch_id = it["batch_id"]
            c.execute(
                """INSERT INTO stock_movements (drug_id, batch_id, qty_units, kind, ref, user, created_at)
                VALUES (?,?,?,?,?,?,?)""",
                (it["drug_id"], batch_id, it["qty_units"], "edit_return",
                 sale["invoice_no"], user, _now()))
        # reverse old credit balance (unpaid part only)
        if sale["payment_method"] == "credit" and sale["customer_id"]:
            c.execute("UPDATE customers SET balance=balance-? WHERE id=?",
                      (_round(old_total - old_paid), sale["customer_id"]))
        c.execute("DELETE FROM sale_items WHERE sale_id=?", (sale_id,))
        # --- deduct the NEW lines (same FEFO as a new sale) ---
        self._split_lines(c, sale_id, sale["invoice_no"], lines, user)
        if method == "credit" and customer_id:
            c.execute("UPDATE customers SET balance=balance+? WHERE id=?",
                      (_round(total - paid), customer_id))
        c.execute(
            """UPDATE sales SET subtotal=?, discount=?, discount_pct=?,
            extra_discount=?, total=?, paid=?,
            change_amount=?, payment_method=?, customer_id=?,
            edited_at=?, edited_by=?, printed_at='', delivery_fee=? WHERE id=?""",
            (_round(subtotal), _round(discount), _round(discount_pct),
             _round(extra_discount), total, _round(paid), change,
             method, customer_id, _now(), user or "", _fee, sale_id))
        # v5.8: name the lines that were fully deleted / had their
        # quantity reduced, so the audit trail says exactly what the
        # approval removed (a pending deletion that was cancelled or
        # restored never reaches this code — no audit row for it).
        _old_g = {}
        for _it in old_lines:
            _k = (_it["drug_id"], _it["pack_level"])
            _old_g[_k] = _old_g.get(_k, 0.0) + float(_it["qty_display"] or 0)
        _new_g = {}
        for _d, _pl, _qd, _u, _pr, _t, _ld in lines:
            _k = (_d["id"], _pl)
            _new_g[_k] = _new_g.get(_k, 0.0) + float(_qd)
        _removed, _reduced = [], []
        for _k, _q in _old_g.items():
            _row = c.execute("SELECT trade_en FROM drugs WHERE id=?", (_k[0],)).fetchone()
            _nm = _row["trade_en"] if _row else ("دواء %s" % _k[0])
            if _k not in _new_g:
                _removed.append("%s x%s" % (_nm, _q))
            elif _new_g[_k] < _q - 1e-9:
                _reduced.append("%s: من x%s إلى x%s" % (_nm, _q, _new_g[_k]))
        # audit inside the same transaction (no commit here)
        old_desc = "; ".join("%s x%s" % (it["drug_id"], it["qty_display"]) for it in old_lines)
        new_desc = "; ".join("%s(%s) x%s" % (d["trade_en"], pl, qd) for d, pl, qd, _u, _p, _t, _ld in lines)
        self._audit_row(
            user, "edit_sale",
            "%s: %s -> %s | فرق: %s | قديم: %s | جديد: %s%s%s" % (
                sale["invoice_no"], _round(old_total), total,
                _round(total - old_total), old_desc, new_desc,
                (" | حُذف نهائياً: " + "; ".join(_removed)) if _removed else "",
                (" | قُلّلت كميته: " + "; ".join(_reduced)) if _reduced else ""),
            entity="sale", entity_id=sale_id,
            before={"total": _round(old_total), "lines": old_desc},
            after={"total": total, "lines": new_desc},
            branch_id=sale["branch_id"])
        self.conn.commit()
        return {"sale_id": sale_id, "invoice_no": sale["invoice_no"],
                "old_total": old_total, "new_total": total,
                "difference": _round(total - old_total), "change": change}

    def edit_sale_from_items(self, sale_id, user, items_spec, discount=0.0,
                             payment_method=None, customer_id=None, paid=None):
        """Shared by PC and mobile edit: items_spec is a list of
        {drug_id, unit, qty} (unit = box/strip/pill). Resolves drugs
        here, then the SAME edit_sale() runs — same FEFO, same stock
        restock/deduct, same audit. No second copy of the logic.
        v5.7: payment_method=None keeps the existing method; an
        unknown unit raises instead of silently becoming a box."""
        if not isinstance(items_spec, list):
            raise ValueError("بيانات أصناف غير صالحة")
        # v6.16: prices of lines ALREADY on the invoice, so an edit
        # keeps what the phone screen shows (the invoice's saved
        # prices) instead of silently re-pricing at today's catalog.
        # Split FEFO rows of one line share one price; last wins is
        # fine. A missing invoice yields an empty map and edit_sale()
        # itself raises "الفاتورة غير موجودة".
        saved_price = {}
        try:
            for _r in self.get_sale_items(sale_id):
                saved_price[(int(_r["drug_id"]),
                             str(_r["pack_level"] or "box"))] = float(_r["unit_price"] or 0)
        except Exception:
            saved_price = {}
        items = []
        for spec in items_spec:
            if not isinstance(spec, dict):
                raise ValueError("بيانات صنف غير صالحة")
            try:
                drug_id = int(spec.get("drug_id"))
            except (TypeError, ValueError):
                raise ValueError("رقم دواء غير صالح")
            drug = self.get_drug(drug_id)
            if not drug:
                raise ValueError("دواء غير موجود (id=%s)" % drug_id)
            unit = (spec.get("unit") or spec.get("pack_level") or "box")
            unit = str(unit).strip()
            if unit not in ("box", "strip", "pill"):
                raise ValueError("وحدة غير صالحة: %s" % unit)
            try:
                qty = float(spec.get("qty") or spec.get("qty_display") or 0)
            except (TypeError, ValueError):
                raise ValueError("كمية غير صالحة")
            if qty <= 0:
                continue
            spec_item = {"drug": drug, "pack_level": unit, "qty_display": qty}
            # v6.16: a line that was already on the invoice keeps the
            # price it was sold at; only genuinely NEW lines get
            # today's catalog price.
            _saved = saved_price.get((drug_id, unit))
            if _saved is not None:
                spec_item["unit_price"] = _saved
            # v6.8: honour the explicit per-line discount (TOTAL for the
            # line) exactly like create_sale_from_items() does. It used
            # to be dropped here, so every phone edit silently re-priced
            # the old lines with the drug's CURRENT default discount and
            # the new total no longer matched what the phone showed
            # (-> "paid < total" rejections on approve). A line sent
            # without "discount" still gets the drug default.
            if "discount" in spec and spec.get("discount") is not None:
                spec_item["discount"] = spec.get("discount")
            items.append(spec_item)
        if not items:
            raise ValueError("الفاتورة فارغة — لا يمكن حفظ فاتورة بلا أصناف")
        return self.edit_sale(sale_id, user, items, discount=discount,
                              payment_method=payment_method,
                              customer_id=customer_id, paid=paid)

    def sale_detail(self, sale_id):
        """One invoice + its lines + customer name (PC + mobile)."""
        sale = self.get_sale(sale_id)
        if not sale:
            return None
        display_items = self.get_grouped_sale_items(sale_id)
        cust = ""
        if sale.get("customer_id"):
            row = self.conn.execute("SELECT name FROM customers WHERE id=?",
                                    (sale["customer_id"],)).fetchone()
            cust = row["name"] if row else ""
        sale["customer_name"] = cust
        sale["items"] = display_items
        return sale

    def sales_on(self, day=None):
        day = _validate_day(day) if day else _today()
        rows = self.conn.execute(
            """SELECT s.*, COALESCE(cu.name,'') AS customer_name FROM sales s
            LEFT JOIN customers cu ON cu.id=s.customer_id
            WHERE s.date=?""" + self._ssql("s.") + " ORDER BY s.id DESC", (day,)).fetchall()
        return [dict(r) for r in rows]

    # ---------- purchases / suppliers ----------
    def add_supplier(self, name, phone="", address=""):
        # v7.17: الموردين بيانات أساسية — كانت مفتوحة لأي مستخدم.
        self._guard_admin()
        if not (name or "").strip():
            raise ValueError("اسم المورد مطلوب")
        c = self.conn.cursor()
        c.execute("INSERT INTO suppliers (name, phone, address, created_at) VALUES (?,?,?,?)",
                  (name.strip(), phone, address, _now()))
        self._audit_row(self.actor, "add_supplier", name.strip(), entity="supplier", entity_id=c.lastrowid,
                        after={"name": name.strip()})
        self.conn.commit()
        return c.lastrowid

    def suppliers(self):
        return [dict(r) for r in self.conn.execute(
            "SELECT * FROM suppliers ORDER BY name").fetchall()]

    def get_supplier(self, supplier_id):
        """Exact lookup by supplier ID (the number the user sees as
        #12 next to the name). Returns None when it does not exist."""
        try:
            sid = int(supplier_id)
        except (TypeError, ValueError):
            return None
        row = self.conn.execute("SELECT * FROM suppliers WHERE id=?", (sid,)).fetchone()
        return dict(row) if row else None

    def search_suppliers(self, query=""):
        """v6.3: search suppliers by ID (exact, digits only) or by
        name / phone (partial). An unknown ID returns [] — the UI
        shows 'المورد غير موجود' instead of crashing."""
        q = (query or "").strip()
        if not q:
            return self.suppliers()
        if q.lstrip("#").isdigit():
            row = self.get_supplier(q.lstrip("#"))
            return [row] if row else []
        like = "%" + q + "%"
        return [dict(r) for r in self.conn.execute(
            "SELECT * FROM suppliers WHERE name LIKE ? OR phone LIKE ? ORDER BY name",
            (like, like)).fetchall()]

    @_atomic
    def record_purchase(self, supplier_id, invoice_no, items, paid=0.0, user=""):
        self._guard_admin()  # v7.27: admin-only surface
        """items: list of {drug, qty_boxes, buy_price(box), sell_price(box or None),
        batch_no, expiry}. Creates batches and updates stock + prices.
        v5.7: the supplier must exist; qty is a whole number of boxes
        (fractional boxes used to be charged per box but stocked
        truncated); prices must be finite; expiry must be a valid
        date and not in the past; paid must be 0..total (a negative
        paid used to INCREASE the supplier debt)."""
        sup = self.conn.execute("SELECT id FROM suppliers WHERE id=?", (supplier_id,)).fetchone()
        if not sup:
            raise ValueError("المورد غير موجود")
        for it in items:
            try:
                qty_f = float(it.get("qty_boxes") or 0)
                buy = float(it.get("buy_price") or 0)
                sell = float(it.get("sell_price") or 0) if it.get("sell_price") else 0.0
            except (TypeError, ValueError):
                raise ValueError("قيم رقمية غير صالحة في فاتورة الشراء")
            if qty_f <= 0 or qty_f != int(qty_f):
                raise ValueError("كمية الشراء يجب أن تكون عدداً صحيحاً من العلب أكبر من صفر")
            if not math.isfinite(buy) or buy < 0:
                raise ValueError("سعر الشراء غير صالح")
            if it.get("sell_price") and (not math.isfinite(sell) or sell < 0):
                raise ValueError("سعر البيع غير صالح")
            exp = _parse_expiry(it.get("expiry", ""))
            if exp and exp < _today():
                raise ValueError("تاريخ الصلاحية في الماضي — لا يمكن استلام تشغيلة منتهية")
            it["_expiry"] = exp
        try:
            paid = float(paid)
        except (TypeError, ValueError):
            raise ValueError("المبلغ المدفوع للمورد غير صالح")
        c = self.conn.cursor()
        total = 0.0
        for it in items:
            total += _round(float(it["qty_boxes"]) * float(it["buy_price"]))
        if paid < 0 or paid > total:
            raise ValueError("المبلغ المدفوع للمورد يجب أن يكون بين صفر وإجمالي الفاتورة")
        pur_branch = self._wb()
        c.execute(
            """INSERT INTO purchases (supplier_id, invoice_no, date, total, paid, user, created_at, branch_id)
            VALUES (?,?,?,?,?,?,?,?)""",
            (supplier_id, invoice_no, _today(), _round(total), _round(paid), user, _now(), pur_branch))
        purchase_id = c.lastrowid
        for it in items:
            drug = it["drug"]
            qty_boxes = float(it["qty_boxes"])
            qty_units = int(qty_boxes * units_per_box(drug))
            buy_unit = _round(float(it["buy_price"]) / units_per_box(drug))
            c.execute(
                """INSERT INTO batches (drug_id, batch_no, expiry, qty_units,
                buy_price_unit, supplier_id, created_at, branch_id) VALUES (?,?,?,?,?,?,?,?)""",
                (drug["id"], it.get("batch_no", ""), it.get("_expiry", ""),
                 qty_units, buy_unit, supplier_id, _now(), pur_branch))
            batch_id = c.lastrowid
            c.execute(
                """INSERT INTO purchase_items (purchase_id, drug_id, batch_id, qty_boxes,
                qty_units, buy_price, line_total) VALUES (?,?,?,?,?,?,?)""",
                (purchase_id, drug["id"], batch_id, qty_boxes, qty_units,
                 float(it["buy_price"]), _round(qty_boxes * float(it["buy_price"]))))
            c.execute(
                """INSERT INTO stock_movements (drug_id, batch_id, qty_units, kind, ref, user, created_at)
                VALUES (?,?,?,?,?,?,?)""",
                (drug["id"], batch_id, qty_units, "purchase", invoice_no, user, _now()))
            # update prices from the invoice (cost always, sell only if given)
            if it.get("sell_price"):
                c.execute("UPDATE drugs SET buy_price=?, sell_price=? WHERE id=?",
                          (float(it["buy_price"]), float(it["sell_price"]), drug["id"]))
            else:
                c.execute("UPDATE drugs SET buy_price=? WHERE id=?",
                          (float(it["buy_price"]), drug["id"]))
        if paid < total:
            c.execute("UPDATE suppliers SET balance=balance+? WHERE id=?",
                      (_round(total - paid), supplier_id))
        self._audit_row(user, "purchase", "purchase %s total %.2f supplier %s" % (purchase_id, total, supplier_id),
                        entity="purchase", entity_id=purchase_id,
                        after={"total": _round(total), "paid": _round(paid), "supplier_id": supplier_id,
                               "lines": len(items), "invoice": invoice_no},
                        branch_id=pur_branch)
        self.conn.commit()
        return purchase_id, _round(total)

    @_atomic
    def pay_supplier(self, supplier_id, amount, user=""):
        self._guard_admin()  # v7.27: admin-only surface
        try:
            amount = float(amount)
        except (TypeError, ValueError):
            raise ValueError("مبلغ غير صالح")
        if amount <= 0:
            raise ValueError("المبلغ يجب أن يكون أكبر من صفر")
        row = self.conn.execute("SELECT balance FROM suppliers WHERE id=?",
                                (supplier_id,)).fetchone()
        if not row:
            raise ValueError("المورد غير موجود")
        # v5.7: paying more than the debt used to drive the balance
        # negative (a false credit) — and a payment to a ghost id
        # used to write a false audit row.
        if amount > float(row["balance"] or 0):
            raise ValueError("المبلغ أكبر من الدين المستحق (%.2f ج.م)" % float(row["balance"] or 0))
        # v5.0: money move + audit in ONE transaction (was two).
        self.conn.execute("UPDATE suppliers SET balance=balance-? WHERE id=?",
                          (amount, supplier_id))
        self._audit_row(user, "supplier_payment", "supplier %s paid %.2f" % (supplier_id, amount),
                        entity="supplier", entity_id=supplier_id,
                        before={"balance": float(row["balance"] or 0)},
                        after={"balance": _round(float(row["balance"] or 0) - amount), "paid": amount})
        self.conn.commit()

    @_atomic
    def create_purchase_return(self, supplier_id, drug_id, qty_units,
                               unit="pill", reason="", cashier="", batch_id=None):
        self._guard_admin()  # v7.27: admin-only surface
        """STEP2 (2C): return stock to a supplier (expired / near-expiry /
        damaged). qty_units is in base units (pills); unit records the
        unit the qty was entered in (box/strip/pill). Deducts FEFO —
        nearest expiry first, INCLUDING expired batches (that is the
        point: expired stock goes back), dateless batches last — or
        from one chosen batch when batch_id is given. Never below zero.
        Total comes from the batches' own buy prices; the supplier
        balance is credited (balance -= total, may go negative: the
        supplier then owes the pharmacy). Audit-logged, atomic.
        Returns (return_id, total). Raises ValueError on qty<=0,
        unknown supplier/drug, a batch that is not this drug's, or
        insufficient stock."""
        try:
            qty_units = int(qty_units)
        except (TypeError, ValueError):
            raise ValueError("كمية المرتجع غير صالحة")
        if qty_units <= 0:
            raise ValueError("كمية المرتجع يجب أن تكون أكبر من صفر")
        if (unit or "pill") not in ("box", "strip", "pill"):
            raise ValueError("وحدة غير صالحة: %s" % unit)
        sup = self.conn.execute("SELECT id FROM suppliers WHERE id=?",
                                (supplier_id,)).fetchone()
        if not sup:
            raise ValueError("المورد غير موجود")
        drug = self.get_drug(drug_id)
        if not drug:
            raise ValueError("الدواء غير موجود")
        c = self.conn.cursor()
        if batch_id is not None:
            b = c.execute("SELECT * FROM batches WHERE id=?",
                          (batch_id,)).fetchone()
            if not b or int(b["drug_id"]) != int(drug_id):
                raise ValueError("التشغيلة المختارة ليست لهذا الدواء")
            if int(b["qty_units"]) < qty_units:
                raise ValueError("الكمية المطلوبة أكبر من مخزون التشغيلة (%d وحدة)"
                                 % int(b["qty_units"]))
            allocs = [(int(b["id"]), qty_units, float(b["buy_price_unit"] or 0))]
        else:
            # FEFO including expired batches (unlike _deduct_fefo,
            # which never sells expired stock): nearest expiry first,
            # dateless last.
            rows = c.execute(
                """SELECT * FROM batches WHERE drug_id=? AND qty_units>0""" + self._bsql() + """
                ORDER BY (expiry='' OR expiry IS NULL) ASC, expiry ASC, id ASC""",
                (drug_id,)).fetchall()
            remaining = qty_units
            allocs = []
            for b in rows:
                if remaining <= 0:
                    break
                take = min(int(b["qty_units"]), remaining)
                allocs.append((int(b["id"]), take, float(b["buy_price_unit"] or 0)))
                remaining -= take
            if remaining > 0:
                raise ValueError("المخزون غير كافٍ لمرتجع المشتريات")
        total = _round(sum(take * buy for _, take, buy in allocs))
        c.execute(
            """INSERT INTO purchase_returns (supplier_id, drug_id, batch_id,
            qty_units, unit, buy_price, total, reason, returned_at, cashier)
            VALUES (?,?,?,?,?,?,?,?,?,?)""",
            (supplier_id, drug_id,
             batch_id if batch_id is not None else None,
             qty_units, unit or "pill",
             _round(total / qty_units) if qty_units else 0.0, total,
             (reason or "").strip(), _now(), cashier or ""))
        rid = c.lastrowid
        for b_id, take, _buy in allocs:
            c.execute("UPDATE batches SET qty_units=qty_units-? WHERE id=?",
                      (take, b_id))
            c.execute(
                """INSERT INTO stock_movements (drug_id, batch_id, qty_units,
                kind, ref, user, created_at) VALUES (?,?,?,?,?,?,?)""",
                (drug_id, b_id, -take, "purchase_return", "PR-%d" % rid,
                 cashier or "", _now()))
        c.execute("UPDATE suppliers SET balance=balance-? WHERE id=?",
                  (total, supplier_id))
        self._audit_row(cashier or "", "purchase_return",
                        "supplier %s drug %s qty_units %d total %.2f (%s)"
                        % (supplier_id, drug_id, qty_units, total, (reason or "").strip()),
                        entity="purchase_return", entity_id=rid)
        self.conn.commit()
        return rid, total

    def purchase_returns(self, day=None):
        """STEP2 (2C): purchase returns on a day (today by default),
        newest first, with supplier/drug names."""
        day = _validate_day(day) if day else _today()
        rows = self.conn.execute(
            """SELECT pr.*, COALESCE(s.name,'') AS supplier_name,
            COALESCE(d.trade_en,'') AS drug_name FROM purchase_returns pr
            LEFT JOIN suppliers s ON s.id=pr.supplier_id
            LEFT JOIN drugs d ON d.id=pr.drug_id
            WHERE date(pr.returned_at)=? ORDER BY pr.id DESC""",
            (day,)).fetchall()
        return [dict(r) for r in rows]

    # ---------- customers ----------
    def add_customer(self, name, phone="", credit_limit=0.0, notes=""):
        if not (name or "").strip():
            raise ValueError("اسم العميل مطلوب")
        try:
            credit_limit = float(credit_limit or 0)
        except (TypeError, ValueError):
            raise ValueError("حد الائتمان غير صالح")
        if credit_limit < 0:
            raise ValueError("حد الائتمان لا يمكن أن يكون سالباً")
        # v7.17: إنشاء عميل عادي شغل كاشير، لكن تحديد حد ائتمان (فلوس) مش
        # شغله. الحد الموجب بيتحدد من المدير بس؛ الصفر بيفضل متاح للكاشير.
        if credit_limit > 0:
            self._guard_admin()
        c = self.conn.cursor()
        c.execute(
            "INSERT INTO customers (name, phone, credit_limit, notes, created_at, branch_id) VALUES (?,?,?,?,?,?)",
            (name.strip(), phone, float(credit_limit), notes, _now(), self._wb()))
        self._audit_row(self.actor, "add_customer", "customer %s" % c.lastrowid, entity="customer",
                        entity_id=c.lastrowid, after={"name": name.strip(), "credit_limit": float(credit_limit)})
        self.conn.commit()
        return c.lastrowid

    def _cbsql(self):
        if self.scope_branch is None:
            return ""
        return " AND (branch_id IS NULL OR branch_id=%d)" % self.scope_branch

    def customers(self, query=""):
        if query.strip():
            q = "%" + query.strip() + "%"
            rows = self.conn.execute(
                "SELECT * FROM customers WHERE (name LIKE ? OR phone LIKE ?)" + self._cbsql() + " ORDER BY name",
                (q, q)).fetchall()
        else:
            rows = self.conn.execute("SELECT * FROM customers WHERE 1=1" + self._cbsql() + " ORDER BY name").fetchall()
        return [dict(r) for r in rows]

    @_atomic
    def customer_pay(self, customer_id, amount, user="", shift_id=None,
                     method="cash"):
        try:
            amount = float(amount)
        except (TypeError, ValueError):
            raise ValueError("مبلغ غير صالح")
        if amount <= 0:
            raise ValueError("المبلغ يجب أن يكون أكبر من صفر")
        row = self.conn.execute("SELECT balance, branch_id FROM customers WHERE id=?",
                                (customer_id,)).fetchone()
        if not row:
            raise ValueError("العميل غير موجود")
        self._check_customer_branch(row)
        if amount > float(row["balance"] or 0):
            raise ValueError("المبلغ أكبر من الدين المستحق (%.2f ج.م)" % float(row["balance"] or 0))
        # v5.0: money move + audit in ONE transaction (was two).
        self.conn.execute("UPDATE customers SET balance=balance-? WHERE id=?",
                          (amount, customer_id))
        # v5.7: also write the payments ledger row so the payment
        # shows up in the customer's history.
        # v7.3: طريقة الدفع والوردية بيتسجلوا — الكاش بيتحسب في درج
        # الوردية اللي اتقبضت فيها، والكارت/المحفظة بيقلّلوا الرصيد
        # وبيظهروا في التقارير من غير ما يلمسوا الدرج.
        method = (method or "cash").strip().lower()
        if method not in ("cash", "card", "wallet"):
            raise ValueError("طريقة دفع غير صالحة")
        self.conn.execute(
            "INSERT INTO customer_payments (customer_id, amount, user, created_at,"
            " branch_id, shift_id, method) VALUES (?,?,?,?,?,?,?)",
            (customer_id, amount, user, _now(),
             self.scope_branch if (self.scope_branch is not None and self.scope_branch >= 0) else None,
             shift_id, method))
        self._audit_row(user, "customer_payment",
                        "customer %s paid %.2f (%s, shift %s)" % (
                            customer_id, amount, method,
                            shift_id if shift_id is not None else "-"),
                        entity="customer", entity_id=customer_id,
                        before={"balance": float(row["balance"] or 0)},
                        after={"balance": _round(float(row["balance"] or 0) - amount),
                               "paid": amount, "method": method,
                               "shift_id": shift_id})
        self.conn.commit()

    def customer_history(self, customer_id):
        # v5.7: sales AND payments in one history (payments used to
        # be invisible — only in audit_log free text).
        rows = [dict(r) for r in self.conn.execute(
            "SELECT * FROM sales WHERE customer_id=?" + self._ssql() + " ORDER BY id DESC LIMIT 50",
            (customer_id,)).fetchall()]
        pays = self.conn.execute(
            "SELECT amount, created_at FROM customer_payments WHERE customer_id=?" + self._esql() + " ORDER BY id DESC",
            (customer_id,)).fetchall()
        for p in pays:
            rows.append({"invoice_no": "💰 سداد", "date": (p["created_at"] or "")[:10],
                         "total": float(p["amount"] or 0), "status": "payment",
                         "payment_method": "payment", "paid": float(p["amount"] or 0)})
        rows.sort(key=lambda r: str(r.get("date") or ""), reverse=True)
        return rows[:50]

    def _credit_days(self, key, default):
        """v6.63: عدد أيام من الإعدادات — أي قيمة غلط ترجع للافتراضي."""
        try:
            v = int(float(str(self.get_setting(key, str(default)) or default)))
        except (TypeError, ValueError):
            return default
        return v if v > 0 else default

    def customer_ledger(self, customer_id, date_from=None, date_to=None):
        """v6.63: كشف حساب العميل — كل حركة على الحساب بترتيب الوقت مع
        رصيد جاري. قراءة فقط: مش بيعيد حساب customers.balance ومش بيعدله.

        مدين = اللي زوّد الدين (بيع آجل). دائن = اللي قلّل الدين (دفعة أو
        مرتجع بيع آجل). الرصيد الجاري = مدين - دائن، وبيوصل لرصيد العميل
        المخزّن. لو السجل مش موزّع على الرصيد المخزّن، بنضيف سطر «فرق غير
        مسجل» بنفس الفرق — بنعرضه، مش بنشطبه."""
        cust = self.conn.execute(
            "SELECT * FROM customers WHERE id=?" + self._cbsql(), (customer_id,)).fetchone()
        if not cust:
            raise ValueError("العميل غير موجود")
        moves = []
        # (1) بيع آجل: بيزوّد الدين بالجزء غير المدفوع (نفس اللي create_sale بيعمله)
        sales = self.conn.execute(
            "SELECT * FROM sales WHERE customer_id=?" + self._ssql()
            + " AND payment_method='credit' ORDER BY created_at, id", (customer_id,)).fetchall()
        for s in sales:
            unpaid = _round(float(s["total"] or 0) - float(s["paid"] or 0))
            if unpaid <= 0:
                continue
            moves.append({"date": (s["created_at"] or "")[:19], "kind": "بيع آجل",
                          "ref": s["invoice_no"] or "", "debit": unpaid, "credit": 0.0,
                          "user": s["cashier"] or "", "status": s["status"] or ""})
            if (s["status"] or "") == "returned":
                moves.append({"date": (s["created_at"] or "")[:19], "kind": "مرتجع بيع آجل",
                              "ref": s["invoice_no"] or "", "debit": 0.0, "credit": unpaid,
                              "user": s["cashier"] or "", "status": "returned"})
        # (2) دفعات على الحساب
        pays = self.conn.execute(
            "SELECT * FROM customer_payments WHERE customer_id=?" + self._esql()
            + " ORDER BY created_at, id", (customer_id,)).fetchall()
        for p in pays:
            moves.append({"date": (p["created_at"] or "")[:19], "kind": "دفعة على الحساب",
                          "ref": "دفعة", "debit": 0.0, "credit": _round(float(p["amount"] or 0)),
                          "user": p["user"] or "", "status": "payment"})
        moves.sort(key=lambda r: (r["date"], r["kind"]))
        total_debit = _round(sum(m["debit"] for m in moves))
        total_credit = _round(sum(m["credit"] for m in moves))
        computed = _round(total_debit - total_credit)
        stored = _round(float(cust["balance"] or 0))
        gap = _round(stored - computed)
        if abs(gap) >= 0.01:
            # فرق بين السجل والرصيد المخزّن (دفعات قديمة قبل v5.7 مثلاً).
            # بنعرضه كسطر واضح بدل ما نخفيه جوه الأرقام.
            moves.append({"date": (moves[-1]["date"] if moves else ""), "kind": "فرق غير مسجل",
                          "ref": "راجع السجل", "debit": max(gap, 0.0),
                          "credit": max(-gap, 0.0), "user": "", "status": "gap"})
        # فلترة المدى (بعد حساب الفرق عشان الإجمالي يفضل مطابق للرصيد)
        lo = (date_from or "")[:10]
        hi = (date_to or "")[:10]
        rows, running = [], 0.0
        for m in moves:
            d = (m["date"] or "")[:10]
            if lo and d and d < lo:
                continue
            if hi and d and d > hi:
                continue
            running = _round(running + m["debit"] - m["credit"])
            m["balance"] = running
            rows.append(m)
        return {
            "customer": dict(cust), "rows": rows,
            "total_debit": _round(sum(r["debit"] for r in rows)),
            "total_credit": _round(sum(r["credit"] for r in rows)),
            "closing": _round(sum(r["debit"] for r in rows) - sum(r["credit"] for r in rows)),
            "stored_balance": stored, "gap": gap,
            "credit_limit": _round(float(cust["credit_limit"] or 0)),
            "warn_days": self._credit_days("credit_warn_days", 30),
            "date_from": lo, "date_to": hi,
        }

    def customer_ledger_check(self, customer_id):
        """v6.63: (رصيد السجل، الرصيد المخزّن، الفرق) — بدون أي تعديل."""
        led = self.customer_ledger(customer_id)
        computed = _round(led["stored_balance"] - led["gap"])
        return computed, led["stored_balance"], led["gap"]

    # ---------- shifts / expenses ----------
    def open_shift(self, cashier, opening_float=0.0):
        # v5.7: a cashier can no longer open a second shift while one
        # is open, and a negative opening float is rejected.
        try:
            opening_float = float(opening_float)
        except (TypeError, ValueError):
            raise ValueError("رصيد بداية الوردية غير صالح")
        if opening_float < 0:
            raise ValueError("رصيد بداية الوردية لا يمكن أن يكون سالباً")
        if self.open_shift_for(cashier):
            raise ValueError("توجد وردية مفتوحة بالفعل لهذا الكاشير")
        bid = self.user_branch_id(cashier)
        # one shared drawer per branch; users with no branch keep the old
        # one-shift-per-cashier behaviour
        other = self.open_branch_shift(bid) if bid is not None else None
        if other:
            raise ValueError("توجد وردية مفتوحة بالفعل في هذا الفرع (#%d). انضم إليها بدل فتح وردية جديدة" % other["id"])
        c = self.conn.cursor()
        c.execute(
            "INSERT INTO shifts (cashier, opened_at, opening_float, status, branch_id) VALUES (?,?,?,?,?)",
            (cashier, _now(), opening_float, "open", bid))
        shift_id = c.lastrowid
        c.execute("INSERT INTO shift_members (shift_id, username, joined_at) VALUES (?,?,?)",
                  (shift_id, cashier, _now()))
        self._link_open_attendance(cashier, shift_id)
        self._audit_row(cashier, "open_shift", "shift %s" % shift_id, entity="shift", entity_id=shift_id,
                        after={"opening_float": opening_float}, branch_id=bid, shift_id=shift_id)
        self.conn.commit()
        return shift_id

    def open_branch_shift(self, branch_id):
        """The open shift (shared drawer) of a branch, or None."""
        if branch_id is None:
            row = self.conn.execute(
                "SELECT * FROM shifts WHERE status='open' AND branch_id IS NULL ORDER BY id DESC LIMIT 1").fetchone()
        else:
            row = self.conn.execute(
                "SELECT * FROM shifts WHERE status='open' AND branch_id=? ORDER BY id DESC LIMIT 1",
                (branch_id,)).fetchone()
        return dict(row) if row else None

    def join_shift(self, username):
        """An employee joins the open shift of his own branch. Several
        employees can work one shift; attendance stays per person."""
        if self.open_shift_for(username):
            raise ValueError("أنت مشترك في وردية مفتوحة بالفعل")
        sh = self.open_branch_shift(self.user_branch_id(username))
        if not sh:
            raise ValueError("لا توجد وردية مفتوحة في فرعك لتنضم إليها")
        self.conn.execute("INSERT OR IGNORE INTO shift_members (shift_id, username, joined_at) VALUES (?,?,?)",
                          (sh["id"], username, _now()))
        self._link_open_attendance(username, sh["id"])
        self._audit_row(username, "join_shift", "shift %s" % sh["id"], entity="shift", entity_id=sh["id"],
                        branch_id=sh.get("branch_id"), shift_id=sh["id"])
        self.conn.commit()
        return sh["id"]

    def shift_members(self, shift_id):
        return [dict(r) for r in self.conn.execute(
            "SELECT username, joined_at FROM shift_members WHERE shift_id=? ORDER BY joined_at",
            (shift_id,)).fetchall()]

    def shift_roster(self, shift_id):
        """v7.24: مين في الوردية دي، وكل واحد قعد كام ساعة فيها.

        بتحسب من سجلات الحضور اللي بتتقاطع مع وقت الوردية (من الفتح لحد
        الإغلاق أو لحد دلوقتي)، ومقطوعة على حدود الوردية. عضو من غير حضور
        مسجّل بيظهر بالساعات None مش بصفر. قراءة فقط.
        """
        try:
            sh = self.conn.execute("SELECT * FROM shifts WHERE id=?", (int(shift_id),)).fetchone()
        except (TypeError, ValueError):
            return []
        if not sh:
            return []
        keys = sh.keys()
        lo_txt = sh["opened_at"] or ""
        hi_txt = (sh["closed_at"] if "closed_at" in keys else "") or _now()
        try:
            lo = datetime.fromisoformat(lo_txt)
        except (ValueError, TypeError):
            return []
        try:
            hi = datetime.fromisoformat(hi_txt)
        except (ValueError, TypeError):
            hi = datetime.now()
        if hi < lo:
            hi = lo
        out = []
        for m in self.conn.execute(
                "SELECT username, joined_at FROM shift_members WHERE shift_id=? ORDER BY joined_at, username",
                (sh["id"],)).fetchall():
            user = self.conn.execute(
                "SELECT COALESCE(full_name,'') AS full_name, COALESCE(role,'') AS role"
                " FROM users WHERE username=?", (m["username"],)).fetchone()
            total = 0.0
            seen = False
            first_in = ""
            last_out = ""
            for a in self.conn.execute(
                    "SELECT check_in, check_out FROM attendance WHERE username=?"
                    " AND (shift_id=? OR shift_id IS NULL) ORDER BY check_in",
                    (m["username"], sh["id"])).fetchall():
                try:
                    a_in = datetime.fromisoformat(a["check_in"])
                except (ValueError, TypeError):
                    continue
                a_out = hi
                if a["check_out"]:
                    try:
                        a_out = datetime.fromisoformat(a["check_out"])
                    except (ValueError, TypeError):
                        a_out = hi
                start = max(a_in, lo)
                end = min(a_out, hi)
                if end <= start:
                    continue
                seen = True
                total += (end - start).total_seconds() / 3600.0
                if not first_in:
                    first_in = start.isoformat(timespec="seconds")
                last_out = end.isoformat(timespec="seconds")
            out.append({
                "username": m["username"],
                "full_name": (user["full_name"] if user else "") or m["username"],
                "role": (user["role"] if user else ""),
                "joined_at": m["joined_at"],
                "check_in": first_in,
                "check_out": last_out if (sh["closed_at"] if "closed_at" in keys else "") else "",
                "hours": round(total, 2) if seen else None,
            })
        return out

    def active_shift_id(self):
        """STEP2 (2A): id of the currently open shift, if any — the
        most recently opened one, whatever cashier opened it (the
        phone has no cashier of its own). None when no shift is open.
        Never invents or closes a shift."""
        row = self.conn.execute(
            "SELECT id FROM shifts WHERE status='open' ORDER BY id DESC LIMIT 1"
        ).fetchone()
        return row["id"] if row else None

    def sales_without_shift(self, day=None):
        """STEP2 (2A): completed sales with shift_id NULL on a day
        (today by default) — sales that no drawer reconciliation
        would otherwise see. PC sales with no open shift and mobile
        sales made while no shift was open land here."""
        day = _validate_day(day) if day else _today()
        rows = self.conn.execute(
            """SELECT s.*, COALESCE(cu.name,'') AS customer_name FROM sales s
            LEFT JOIN customers cu ON cu.id=s.customer_id
            WHERE s.shift_id IS NULL AND s.date=? AND s.status='completed'
            ORDER BY s.id""", (day,)).fetchall()
        return [dict(r) for r in rows]

    def shift_summary(self, shift_id):
        """v5.7: what the drawer SHOULD contain for one shift, computed
        from the shift's own sales (not the whole day, all cashiers).
        Cash sales count net of change; credit sales count only the
        cash actually received; card sales never touch the drawer;
        returned sales' cash is subtracted; this shift's expenses
        are subtracted.
        STEP2 (2B): refunds now come from sale_returns by
        return_shift_id — a sale returned in a LATER shift no longer
        rewrites this shift's history. A returned sale still counts
        in this shift's card total / credit-unpaid when the return
        happened in a DIFFERENT shift (the money was taken here).
        STEP2 (2A): no-shift sales are reported, never counted — the
        "مبيعات بدون وردية" line (same calendar day as the shift
        opened) so they are visible at close time."""
        row = self.conn.execute("SELECT * FROM shifts WHERE id=?", (shift_id,)).fetchone()
        if not row:
            raise ValueError("الوردية غير موجودة")
        c = self.conn.cursor()
        # Cash received counts EVERY sale of the shift (a returned
        # sale's cash was received at sale time AND refunded later —
        # counting only completed sales would lose the receipt and
        # understate the drawer by the full sale amount). Card totals
        # and unpaid credit count completed sales only — plus returned
        # sales whose refund was paid by a DIFFERENT shift.
        sales = c.execute(
            """SELECT s.payment_method, s.total, s.paid, s.change_amount, s.status,
            sr.return_shift_id AS ret_shift FROM sales s
            LEFT JOIN sale_returns sr ON sr.sale_id=s.id
            WHERE s.shift_id=? AND s.status IN ('completed','returned')""",
            (shift_id,)).fetchall()
        cash_collected = 0.0
        card_total = 0.0
        wallet_total = 0.0
        prepaid_total = 0.0
        credit_unpaid = 0.0
        for s_ in sales:
            m = s_["payment_method"]
            returned_elsewhere = (
                s_["status"] == "returned" and s_["ret_shift"] is not None
                and int(s_["ret_shift"]) != int(shift_id))
            if m == "cash":
                cash_collected += float(s_["paid"] or 0) - float(s_["change_amount"] or 0)
            elif m in ("card", "wallet", "prepaid"):
                # v7.01: prepaid زي الكارت — الفلوس اتقبضت قبل التسليم،
                # فمش بتلمس الدرج، وبتظهر في التقارير كبند لوحده.
                if s_["status"] == "completed" or returned_elsewhere:
                    if m == "card":
                        card_total += float(s_["total"] or 0)
                    elif m == "prepaid":
                        prepaid_total += float(s_["total"] or 0)
                    else:
                        wallet_total += float(s_["total"] or 0)
            elif m == "credit":
                cash_collected += float(s_["paid"] or 0)
                if s_["status"] == "completed" or returned_elsewhere:
                    credit_unpaid += float(s_["total"] or 0) - float(s_["paid"] or 0)
        # STEP2 (2B): refunds are subtracted from the shift that PAID
        # them, not from the shift that made the original sale.
        refunds = c.execute(
            "SELECT COALESCE(SUM(total_refunded),0) r FROM sale_returns "
            "WHERE return_shift_id=?", (shift_id,)).fetchone()["r"]
        cash_collected -= float(refunds or 0)
        # v7.3: كاش اتدفع على حساب عميل في الوردية دي — الفلوس في الدرج
        # ومكانت بتتحسب قبل كده. اللي من غير طريقة دفع بيتعامل كاش.
        try:
            pays = c.execute(
                """SELECT COALESCE(SUM(CASE WHEN COALESCE(method,'cash')='cash'
                                     THEN amount ELSE 0 END),0) c,
                          COALESCE(SUM(CASE WHEN COALESCE(method,'cash')<>'cash'
                                     THEN amount ELSE 0 END),0) o
                   FROM customer_payments WHERE shift_id=?""", (shift_id,)).fetchone()
            payments_cash = float(pays["c"] or 0)
            payments_other = float(pays["o"] or 0)
        except Exception:
            payments_cash = payments_other = 0.0
        # v7.3: إيصالات «مدفوع مقدماً» اللي اتقبضت في الوردية دي، ناقص
        # المرتجعات اللي اتدفعت منها — الدرج بيتبع الفلوس.
        try:
            pre = c.execute(
                """SELECT COALESCE(SUM(CASE WHEN kind='in'
                                   AND COALESCE(method,'cash')='cash'
                                   THEN amount ELSE 0 END),0) i,
                          COALESCE(SUM(CASE WHEN kind='in'
                                   AND COALESCE(method,'cash')<>'cash'
                                   THEN amount ELSE 0 END),0) io,
                          COALESCE(SUM(CASE WHEN kind='refund'
                                   AND COALESCE(method,'cash')='cash'
                                   THEN amount ELSE 0 END),0) r,
                          COALESCE(SUM(CASE WHEN kind='refund'
                                   AND COALESCE(method,'cash')<>'cash'
                                   THEN amount ELSE 0 END),0) o
                   FROM prepaid_receipts WHERE shift_id=?""", (shift_id,)).fetchone()
            prepaid_in = float(pre["i"] or 0)
            prepaid_in_other = float(pre["io"] or 0)
            prepaid_refund = float(pre["r"] or 0)
            prepaid_refund_other = float(pre["o"] or 0)
        except Exception:
            prepaid_in = prepaid_in_other = 0.0
            prepaid_refund = prepaid_refund_other = 0.0
        cash_collected += payments_cash + prepaid_in - prepaid_refund
        expenses = c.execute(
            "SELECT COALESCE(SUM(amount),0) e FROM expenses WHERE shift_id=?",
            (shift_id,)).fetchone()["e"]
        expected = _round(float(row["opening_float"] or 0) + cash_collected - float(expenses or 0))
        # STEP2 (2A): sales with no shift at all, same day the shift opened.
        opened_day = (row["opened_at"] or "")[:10] or _today()
        no_shift = c.execute(
            "SELECT COUNT(*) n, COALESCE(SUM(total),0) t FROM sales "
            "WHERE shift_id IS NULL AND date=? AND status='completed'",
            (opened_day,)).fetchone()
        per_emp = [dict(r) for r in c.execute(
            "SELECT cashier AS username, COUNT(*) n, COALESCE(SUM(total),0) total "
            "FROM sales WHERE shift_id=? AND status='completed' GROUP BY cashier ORDER BY cashier",
            (shift_id,)).fetchall()]
        return {"shift_id": shift_id, "cashier": row["cashier"],
                "members": [m["username"] for m in self.shift_members(shift_id)],
                "per_employee": per_emp,
                "opening_float": _round(float(row["opening_float"] or 0)),
                "cash_collected": _round(cash_collected),
                "card_total": _round(card_total),
                "wallet_total": _round(wallet_total),
                "prepaid_total": _round(prepaid_total),
                "payments_cash": _round(payments_cash),
                "payments_other": _round(payments_other),
                "prepaid_in": _round(prepaid_in),
                "prepaid_in_other": _round(prepaid_in_other),
                "prepaid_refund": _round(prepaid_refund),
                "prepaid_refund_other": _round(prepaid_refund_other),
                "credit_unpaid": _round(credit_unpaid),
                "expenses": _round(float(expenses or 0)),
                "expected_cash": expected,
                "no_shift_date": opened_day,
                "no_shift_count": int(no_shift["n"] or 0),
                "no_shift_total": _round(float(no_shift["t"] or 0))}

    def open_shift_for(self, cashier):
        row = self.conn.execute(
            "SELECT sh.* FROM shifts sh JOIN shift_members m ON m.shift_id=sh.id "
            "WHERE m.username=? AND sh.status='open' ORDER BY sh.id DESC LIMIT 1",
            (cashier,)).fetchone()
        return dict(row) if row else None

    def can_close_shift(self, shift_id, actor):
        """Admin, or the employee who opened the shift. Other members can
        only leave it."""
        row = self.conn.execute("SELECT cashier FROM shifts WHERE id=?", (shift_id,)).fetchone()
        if not row:
            return False
        return self.user_role(actor) == "admin" or row["cashier"] == actor

    def leave_shift(self, username, check_out=True):
        """A member leaves the shared shift without closing it for the others.
        Records the person's own departure (attendance check-out) if one is open.
        Any member may leave, including the last one: leaving never needs the
        authority to close. A shift left with no members stays open until the
        opener or an admin closes it (others can still join it)."""
        sh = self.open_shift_for(username)
        if not sh:
            raise ValueError("لست مشتركاً في وردية مفتوحة")
        self.conn.execute("DELETE FROM shift_members WHERE shift_id=? AND username=?",
                          (sh["id"], username))
        self._audit_row(username, "leave_shift", "shift %s" % sh["id"], entity="shift", entity_id=sh["id"],
                        branch_id=sh.get("branch_id"), shift_id=sh["id"])
        self.conn.commit()
        if check_out and self.attendance_open_for(username):
            self.check_out(username)
        return sh["id"]

    def close_shift(self, shift_id, counted_cash=None, actor=None, reason=""):
        """v5.7: closes only an open shift (double-close and closing
        a ghost shift used to be silent no-ops). counted_cash is the
        cash the cashier actually counted; expected/difference are
        computed from shift_summary() and stored for the audit trail.
        Returns the summary dict."""
        if actor is not None and not self.can_close_shift(shift_id, actor):
            raise PermissionError("إغلاق الوردية للمدير أو للموظف الذي فتحها فقط")
        if counted_cash is None:
            raise ValueError("أدخل المبلغ الذي عدّدته في الدرج")
        try:
            counted_cash = float(counted_cash)
        except (TypeError, ValueError):
            raise ValueError("مبلغ الدرج غير صالح")
        if counted_cash < 0:
            raise ValueError("مبلغ الدرج لا يمكن أن يكون سالباً")
        # v7.11: قفل الكتابة قبل قراءة ملخص الوردية. قبل كده كان الملخص
        # بيتقري من غير قفل وبعدين UPDATE، ففاتورة موبايل تقدر تتسجل في
        # النص: تتعلق بوردية اتقفلت، وتفضل بره الأرقام اللي اتخزنت
        # للوردية — الفرق يبان غلط ومحدش يحس.
        try:
            self.conn.execute("BEGIN IMMEDIATE")
        except sqlite3.OperationalError:
            pass
        summ = self.shift_summary(shift_id)
        # v6.65: الفرق بيتسجل دايماً؛ السبب بيتطلب بس لو الصيدلية فعّلت
        # الشرط ده، ولو الفرق عدّى المسموح. مفيش أي تعديل على أي مبلغ.
        diff_now = _round(counted_cash - summ["expected_cash"])
        tol, reason_required = self.shift_count_rules()
        reason = (reason or "").strip()
        if reason_required and abs(diff_now) > tol and not reason:
            raise ValueError("الفرق %s — اكتب سبب الفرق قبل إغلاق الوردية" % _round(diff_now))
        closer = (actor or self.actor or "")
        cur = self.conn.execute(
            """UPDATE shifts SET closed_at=?, cash_total=?, card_total=?,
            wallet_total=?, prepaid_total=?, credit_total=?, expected_cash=?,
            counted_cash=?, difference=?,
            closed_by=?, difference_note=?, status='closed' WHERE id=? AND status='open'""",
            (_now(), counted_cash, summ["card_total"], summ.get("wallet_total", 0.0),
             summ.get("prepaid_total", 0.0), summ["credit_unpaid"],
             summ["expected_cash"], counted_cash,
             _round(counted_cash - summ["expected_cash"]), closer, reason, shift_id))
        if cur.rowcount == 0:
            try:
                self.conn.rollback()
            except Exception:
                pass
            raise ValueError("الوردية غير موجودة أو مغلقة بالفعل")
        self._audit_row(actor or self.actor, "close_shift",
                        "shift %s expected %.2f counted %.2f diff %.2f" % (
                            shift_id, summ["expected_cash"], counted_cash,
                            _round(counted_cash - summ["expected_cash"])),
                        entity="shift", entity_id=shift_id,
                        before={"status": "open"},
                        after={"status": "closed", "expected_cash": summ["expected_cash"],
                               "counted_cash": _round(counted_cash),
                               "difference": _round(counted_cash - summ["expected_cash"]),
                               "closed_by": closer, "reason": reason},
                        branch_id=(self.conn.execute(
                            "SELECT branch_id FROM shifts WHERE id=?", (shift_id,)).fetchone() or [None])[0],
                        shift_id=shift_id)
        self.conn.commit()
        summ["counted_cash"] = _round(counted_cash)
        summ["difference"] = _round(counted_cash - summ["expected_cash"])
        summ["closed_by"] = closer
        summ["difference_note"] = reason
        return summ

    def add_expense(self, kind, amount, notes="", user="", shift_id=None):
        try:
            amount = float(amount)
        except (TypeError, ValueError):
            raise ValueError("مبلغ المصروف غير صالح")
        if amount <= 0:
            raise ValueError("مبلغ المصروف يجب أن يكون أكبر من صفر")
        if not (kind or "").strip():
            raise ValueError("نوع المصروف مطلوب")
        self.conn.execute(
            "INSERT INTO expenses (date, kind, amount, notes, user, shift_id, branch_id) VALUES (?,?,?,?,?,?,?)",
            (_today(), kind.strip(), amount, notes, user, shift_id, self._wb()))
        self._audit_row(user, "expense", "%s %.2f" % (kind.strip(), amount), entity="expense",
                        after={"kind": kind.strip(), "amount": amount, "notes": notes},
                        shift_id=shift_id if shift_id is not None else _AUTO)
        self.conn.commit()

    def expenses_on(self, day=None):
        rows = self.conn.execute(
            "SELECT * FROM expenses WHERE date=?" + self._esql() + " ORDER BY id DESC", (day or _today(),)).fetchall()
        return [dict(r) for r in rows]

    # ---------- reports ----------
    def report_employee_sales(self, date_from, date_to):
        """Current invoice-cohort report, by original sale date/cashier.
        Returned invoices are excluded from eligible completed sales.
        Not a historical payout ledger: edits/returns can change totals.
        """
        date_from, date_to = _validate_day(date_from), _validate_day(date_to)
        if date_from > date_to:
            raise ValueError("تاريخ البداية بعد النهاية")
        rows = self.conn.execute("""
            SELECT s.cashier AS employee, COALESCE(u.full_name,'') AS full_name,
              COUNT(*) AS invoice_count,
              SUM(CASE WHEN s.status='completed' THEN 1 ELSE 0 END) AS completed_count,
              SUM(CASE WHEN s.status='returned' THEN 1 ELSE 0 END) AS returned_count,
              ROUND(SUM(CASE WHEN s.status='completed' THEN s.total ELSE 0 END),2) AS completed_sales,
              ROUND(SUM(CASE WHEN s.status='returned' THEN s.total ELSE 0 END),2) AS returned_sales,
              ROUND(SUM(CASE WHEN s.status='completed' AND s.source='mobile' THEN s.total ELSE 0 END),2) AS mobile_sales,
              SUM(CASE WHEN s.source='mobile' THEN 1 ELSE 0 END) AS mobile_count
            FROM sales s LEFT JOIN users u ON u.username=s.cashier
            WHERE s.date>=? AND s.date<=?""" + self._ssql("s.") + """
            GROUP BY s.cashier ORDER BY s.cashier
        """, (date_from, date_to)).fetchall()
        return [dict(r) for r in rows]

    def report_daily(self, day=None):
        day = _validate_day(day) if day else _today()
        sales = self.conn.execute(
            """SELECT COUNT(*) n, COALESCE(SUM(total),0) total,
            COALESCE(SUM(CASE WHEN payment_method='cash' THEN total ELSE 0 END),0) cash,
            COALESCE(SUM(CASE WHEN payment_method='card' THEN total ELSE 0 END),0) card,
            COALESCE(SUM(CASE WHEN payment_method='credit' THEN total ELSE 0 END),0) credit,
            COALESCE(SUM(CASE WHEN payment_method='wallet' THEN total ELSE 0 END),0) wallet,
            COALESCE(SUM(CASE WHEN payment_method='prepaid' THEN total ELSE 0 END),0) prepaid,
            COALESCE(SUM(COALESCE(delivery_fee,0)),0) fees
            FROM sales WHERE date=? AND status='completed'""" + self._ssql(), (day,)).fetchone()
        # v5.7: profit used to ignore discounts — a 10 EGP discount
        # overstated profit by exactly 10 EGP.
        profit = self.conn.execute(
            """SELECT COALESCE(SUM(line_total - qty_units*buy_price_unit),0) p
            FROM sale_items si JOIN sales s ON s.id=si.sale_id
            WHERE s.date=? AND s.status='completed'""" + self._ssql("s."), (day,)).fetchone()
        disc = self.conn.execute(
            """SELECT COALESCE(SUM(discount),0) d,
            COALESCE(SUM(extra_discount),0) x,
            COALESCE(SUM(ROUND(subtotal*discount_pct/100.0,2)),0) p
            FROM sales WHERE date=? AND status='completed'""" + self._ssql(),
            (day,)).fetchone()
        profit_p = _round(float(profit["p"] or 0) - float(disc["d"] or 0)
                          - float(disc["x"] or 0) - float(disc["p"] or 0))
        exp = self.conn.execute(
            "SELECT COALESCE(SUM(amount),0) e FROM expenses WHERE date=?" + self._esql(), (day,)).fetchone()
        # STEP2 (2C): purchase returns for the day (stock sent back to suppliers).
        pr = self.conn.execute(
            """SELECT COUNT(*) n, COALESCE(SUM(total),0) t FROM purchase_returns
            WHERE date(returned_at)=?""", (day,)).fetchone()
        return {"date": day, "count": sales["n"], "total": _round(sales["total"]),
                "cash": _round(sales["cash"]), "card": _round(sales["card"]),
                "credit": _round(sales["credit"]), "wallet": _round(sales["wallet"]),
                "prepaid": _round(sales["prepaid"]),
                "delivery_fees": _round(sales["fees"]),
                "profit": profit_p,
                "expenses": _round(exp["e"]),
                "net_profit": _round(profit_p - exp["e"]),
                "purchase_returns_count": int(pr["n"] or 0),
                "purchase_returns_total": _round(float(pr["t"] or 0))}

    def report_best_sellers(self, day=None, limit=20):
        # v5.0: the day argument is honoured now (was ignored — the
        # "أكثر مبيعاً اليوم" cards showed all-time totals).
        if day:
            day = _validate_day(day)
        sql = """SELECT d.trade_en, d.trade_ar, SUM(si.qty_units) units,
            SUM(si.line_total) total FROM sale_items si
            JOIN sales s ON s.id=si.sale_id JOIN drugs d ON d.id=si.drug_id
            WHERE s.status='completed'""" + self._ssql("s.")
        params = []
        if day:
            sql += " AND s.date=?"
            params.append(day)
        sql += " GROUP BY si.drug_id ORDER BY total DESC LIMIT ?"
        params.append(limit)
        rows = self.conn.execute(sql, params).fetchall()
        return [dict(r) for r in rows]

    # ---------- extra reports (v6.44) ----------
    def report_customer_sales(self, date_from, date_to, limit=500):
        """Sales per customer over a period: invoices, total, paid and the
        unpaid part. Walk-in sales (no customer) are grouped under one row
        so the totals still match the day's takings."""
        date_from, date_to = _validate_day(date_from), _validate_day(date_to)
        if date_from > date_to:
            raise ValueError("تاريخ البداية بعد النهاية")
        rows = self.conn.execute("""
            SELECT s.customer_id AS customer_id,
              COALESCE(NULLIF(c.name,''),'بدون عميل') AS customer,
              COUNT(*) AS invoices,
              ROUND(SUM(s.total),2) AS total,
              ROUND(SUM(s.paid),2) AS paid,
              ROUND(SUM(s.total - s.paid),2) AS unpaid
            FROM sales s LEFT JOIN customers c ON c.id=s.customer_id
            WHERE s.status='completed' AND s.date>=? AND s.date<=?""" + self._ssql("s.") + """
            GROUP BY s.customer_id ORDER BY total DESC LIMIT ?
        """, (date_from, date_to, int(limit))).fetchall()
        return [dict(r) for r in rows]

    def report_sales_by_manufacturer(self, date_from, date_to, limit=500):
        """Sales grouped by the drug's manufacturer (الشركة المصنعة)."""
        date_from, date_to = _validate_day(date_from), _validate_day(date_to)
        if date_from > date_to:
            raise ValueError("تاريخ البداية بعد النهاية")
        rows = self.conn.execute("""
            SELECT COALESCE(NULLIF(TRIM(d.company),''),'غير محدد') AS company,
              SUM(si.qty_units) AS units,
              ROUND(SUM(si.line_total),2) AS total,
              ROUND(SUM(si.line_total - si.qty_units*si.buy_price_unit),2) AS profit
            FROM sale_items si JOIN sales s ON s.id=si.sale_id
            JOIN drugs d ON d.id=si.drug_id
            WHERE s.status='completed' AND s.date>=? AND s.date<=?""" + self._ssql("s.") + """
            GROUP BY company ORDER BY total DESC LIMIT ?
        """, (date_from, date_to, int(limit))).fetchall()
        return [dict(r) for r in rows]

    def report_item_movement(self, drug_id, date_from, date_to):
        """حركة صنف خلال فترة: opening stock, every movement kind in the
        period, and the closing stock. Opening is derived from the CURRENT
        stock minus the net of the period's movements, so the three numbers
        always reconcile."""
        date_from, date_to = _validate_day(date_from), _validate_day(date_to)
        if date_from > date_to:
            raise ValueError("تاريخ البداية بعد النهاية")
        drug = self.get_drug(int(drug_id))
        if not drug:
            raise ValueError("الدواء غير موجود")
        rows = self.conn.execute("""
            SELECT kind, COALESCE(SUM(qty_units),0) AS qty, COUNT(*) AS times
            FROM stock_movements
            WHERE drug_id=? AND date(created_at)>=? AND date(created_at)<=?
            GROUP BY kind ORDER BY kind
        """, (int(drug_id), date_from, date_to)).fetchall()
        # stock_movements.qty_units is stored signed (sale/purchase_return are
        # negative, purchase/return positive, adjust either), so the period net
        # is simply the sum of the stored quantities.
        movements = [dict(r) for r in rows]
        net = sum(int(m["qty"] or 0) for m in movements)
        closing = int(drug.get("stock_units_on_hand", drug.get("stock_units") or 0) or 0)
        return {"drug": drug, "date_from": date_from, "date_to": date_to,
                "opening": closing - net, "closing": closing, "net": net,
                "movements": movements}

    def report_item_margin(self, date_from, date_to, limit=500):
        """هامش الربح لكل صنف: revenue, cost, profit and margin percent."""
        date_from, date_to = _validate_day(date_from), _validate_day(date_to)
        if date_from > date_to:
            raise ValueError("تاريخ البداية بعد النهاية")
        rows = self.conn.execute("""
            SELECT d.trade_en, d.trade_ar,
              SUM(si.qty_units) AS units,
              ROUND(SUM(si.line_total),2) AS revenue,
              ROUND(SUM(si.qty_units*si.buy_price_unit),2) AS cost,
              ROUND(SUM(si.line_total - si.qty_units*si.buy_price_unit),2) AS profit,
              CASE WHEN SUM(si.line_total)>0
                THEN ROUND(100.0*SUM(si.line_total - si.qty_units*si.buy_price_unit)/SUM(si.line_total),2)
                ELSE 0 END AS margin_pct
            FROM sale_items si JOIN sales s ON s.id=si.sale_id
            JOIN drugs d ON d.id=si.drug_id
            WHERE s.status='completed' AND s.date>=? AND s.date<=?""" + self._ssql("s.") + """
            GROUP BY si.drug_id ORDER BY profit DESC LIMIT ?
        """, (date_from, date_to, int(limit))).fetchall()
        return [dict(r) for r in rows]

    def report_pending_invoices(self):
        """الفواتير المعلقة: phone invoices saved but never closed/printed."""
        rows = self.conn.execute("""
            SELECT s.*, COALESCE(cu.name,'') AS customer_name
            FROM sales s LEFT JOIN customers cu ON cu.id=s.customer_id
            WHERE s.status='completed' AND s.source='mobile'
            AND (s.printed_at IS NULL OR s.printed_at='')""" + self._ssql("s.") + """
            ORDER BY s.id
        """).fetchall()
        out = [dict(r) for r in rows]
        return out, _round(sum(float(r.get("total") or 0) for r in out))

    def close_pending_invoices(self, sale_ids, user=""):
        self._guard_admin()  # v7.27: admin-only surface
        """Close (mark as printed) the given pending invoices. Audited, and
        it only stamps printed_at - no total, item or stock value moves."""
        ids = [int(i) for i in (sale_ids or [])]
        if not ids:
            raise ValueError("لا توجد فواتير محددة")
        closed = 0
        for sid in ids:
            cur = self.conn.execute(
                "UPDATE sales SET printed_at=? WHERE id=? AND status='completed'"
                " AND (printed_at IS NULL OR printed_at='')", (_now(), sid))
            if cur.rowcount:
                closed += 1
        self._audit_row(user or self.actor, "close_pending_invoices",
                        "%d فاتورة معلقة" % closed, entity="sale", entity_id=None,
                        after={"closed": closed, "ids": ids[:50]})
        self.conn.commit()
        return closed

    def report_inventory_value(self):
        rows = self.conn.execute(
            """SELECT d.trade_en, d.trade_ar, SUM(b.qty_units) units,
            SUM(b.qty_units*b.buy_price_unit) cost_value,
            SUM(b.qty_units * d.sell_price / (d.strips_per_box*d.tablets_per_strip)) sell_value
            FROM batches b JOIN drugs d ON d.id=b.drug_id
            WHERE b.qty_units>0""" + self._bsql("b.") + """ GROUP BY b.drug_id ORDER BY cost_value DESC""").fetchall()
        out = [dict(r) for r in rows]
        total_cost = _round(sum(r["cost_value"] or 0 for r in out))
        total_sell = _round(sum(r["sell_value"] or 0 for r in out))
        return out, total_cost, total_sell

    def health_check(self, full=False):
        """v7.13: فحص سلامة ملف قاعدة البيانات.

        المشكلة اللي الدالة دي بتحلها: ملف فيه صفحة تالفة بيفتح عادي جداً،
        والبرنامج بيشتغل عليه — وبيقع بعدين في نص شغل لما استعلام يلمس
        الصفحة التالفة، برسالة عامة ملهاش علاقة بالسبب. الفحص هنا بيقول
        للمستخدم من الأول: الملف فيه مشكلة، وآخر نسخة احتياطية إمتى.

        quick_check على ١٠٠ ألف صنف (١٠٧ ميجا) ≈ ٨٦ مللي، وintegrity_check
        الكامل ≈ ٤٩٠ مللي. بيرجع (سليم؟, التفاصيل).
        """
        pragma = "integrity_check" if full else "quick_check"
        try:
            rows = self.conn.execute("PRAGMA %s" % pragma).fetchall()
        except Exception as exc:
            return False, "%s: %s" % (type(exc).__name__, str(exc)[:200])
        texts = []
        for r in rows:
            try:
                texts.append(str(r[0]))
            except Exception:
                pass
        if not texts:
            return False, "الفحص مرجّعش نتيجة"
        if texts == ["ok"]:
            return True, "ok"
        detail = "; ".join(t for t in texts if t and t != "ok")[:400]
        return False, detail or "الملف مش سليم"

    def inventory_totals(self):
        """v7.12: إجمالي قيمة المخزون بالأرقام بس — من غير صف لكل صنف.

        لوحة البداية كانت بتستدعي report_inventory_value() عشان رقم واحد
        (إجمالي البيع)، وده على ١٠٠ ألف صنف بيكلّف ٢٨٠ مللي في كل تحديث
        (وأكتر بكتير والكاش فاضي). الاستعلام ده بيرجّع نفس الأرقام في ~٤٠ مللي.
        """
        row = self.conn.execute(
            """SELECT COUNT(*) n, COALESCE(SUM(cost),0) cost_total,
                      COALESCE(SUM(sell),0) sell_total FROM (
               SELECT b.drug_id,
                      SUM(b.qty_units*b.buy_price_unit) cost,
                      SUM(b.qty_units*d.sell_price/(d.strips_per_box*d.tablets_per_strip)) sell
               FROM batches b JOIN drugs d ON d.id=b.drug_id
               WHERE b.qty_units>0""" + self._bsql("b.") + """
               GROUP BY b.drug_id)""").fetchone()
        return {"items": int(row["n"] or 0),
                "cost_total": _round(row["cost_total"] or 0),
                "sell_total": _round(row["sell_total"] or 0)}

    def audit_list(self, limit=200):
        self._guard_admin()  # v7.27: admin-only surface
        rows = self.conn.execute(
            "SELECT * FROM audit_log ORDER BY id DESC LIMIT ?", (limit,)).fetchall()
        return [dict(r) for r in rows]

    def audit_query(self, text="", action="", user="", limit=200):
        self._guard_admin()  # v7.27: admin-only surface
        """v6.13: سجل التدقيق بفلاتر — نص حر (في التفاصيل أو المستخدم)،
        نوع الإجراء، المستخدم، وحد أقصى للصفوف (الأحدث أولاً)."""
        sql = "SELECT * FROM audit_log WHERE 1=1"
        args = []
        if text:
            sql += " AND (details LIKE ? OR user LIKE ?)"
            args += ["%" + text + "%", "%" + text + "%"]
        if action:
            sql += " AND action=?"
            args.append(action)
        if user:
            sql += " AND user=?"
            args.append(user)
        sql += " ORDER BY id DESC LIMIT ?"
        args.append(int(limit))
        return [dict(r) for r in self.conn.execute(sql, args).fetchall()]

    def audit_actions(self):
        self._guard_admin()  # v7.27: admin-only surface
        """أنواع الإجراءات الموجودة فعلاً في السجل (لقائمة الفلتر)."""
        rows = self.conn.execute(
            "SELECT DISTINCT action FROM audit_log ORDER BY action").fetchall()
        return [r[0] for r in rows]

    def audit_count(self):
        self._guard_admin()  # v7.27: admin-only surface
        return self.conn.execute("SELECT COUNT(*) c FROM audit_log").fetchone()["c"]

    # ---------- CSV import / export / backup ----------
    def export_drugs_csv(self, path):
        self._guard_admin()  # v7.27: admin-only surface
        rows = self.conn.execute("SELECT * FROM drugs WHERE active=1 ORDER BY trade_en").fetchall()
        with open(path, "w", newline="", encoding="utf-8-sig") as f:
            w = csv.writer(f)
            w.writerow(["trade_en", "trade_ar", "scientific", "company", "form", "strength",
                        "category", "strips_per_box", "tablets_per_strip",
                        "buy_price", "sell_price", "min_stock", "barcode",
                        "discount_type", "discount_value", "stock_units"])
            for r in rows:
                bc = self.conn.execute(
                    "SELECT barcode FROM barcodes WHERE drug_id=? AND pack_level='box' LIMIT 1",
                    (r["id"],)).fetchone()
                stock = self.conn.execute(
                    "SELECT COALESCE(SUM(qty_units),0) s FROM batches WHERE drug_id=? AND qty_units>0" + self._bsql(),
                    (r["id"],)).fetchone()["s"]
                w.writerow([r["trade_en"], r["trade_ar"], r["scientific"], r["company"],
                            r["form"], r["strength"], r["category"], r["strips_per_box"],
                            r["tablets_per_strip"], r["buy_price"], r["sell_price"],
                            r["min_stock"], bc["barcode"] if bc else "",
                            r["discount_type"] if "discount_type" in r.keys() else "none",
                            r["discount_value"] if "discount_value" in r.keys() else 0,
                            int(stock or 0)])
        return len(rows)

    @_atomic
    def import_drugs_csv(self, path, user="", keep_existing_prices=True):
        """v5.0: the WHOLE file is validated first (bad row = nothing
        imported, with the row number in the error), then all rows are
        written in ONE transaction — a bad file can no longer leave a
        half-imported catalogue behind."""
        # v6.90: استيراد ملف أصناف بيغيّر أسعار ومخزون — للمدير بس.
        if (user or getattr(self, "actor", "") or "").strip():
            self._guard_admin()
        parsed = []
        with open(path, newline="", encoding="utf-8-sig") as f:
            reader = csv.DictReader(f)
            for lineno, row in enumerate(reader, start=2):
                name = (row.get("trade_en") or "").strip()
                if not name:
                    # v5.7: skip only a fully blank row; a row with
                    # data but no name used to vanish silently.
                    if not any((v or "").strip() for v in row.values() if v is not None):
                        continue
                    raise ValueError("خطأ في السطر %d: الاسم التجاري مفقود" % lineno)
                try:
                    def _int_field(raw, default):
                        f = float(raw or default)
                        if f != int(f):
                            raise ValueError("يجب أن يكون عدداً صحيحاً")
                        return int(f)
                    fields = {
                        "trade_en": name, "trade_ar": (row.get("trade_ar") or "").strip(),
                        "scientific": (row.get("scientific") or "").strip(),
                        "company": (row.get("company") or "").strip(),
                        "form": (row.get("form") or "").strip(),
                        "strength": (row.get("strength") or "").strip(),
                        "category": (row.get("category") or "").strip(),
                        "strips_per_box": _int_field(row.get("strips_per_box"), 1),
                        "tablets_per_strip": _int_field(row.get("tablets_per_strip"), 1),
                        "buy_price": float(row.get("buy_price") or 0),
                        "sell_price": float(row.get("sell_price") or 0),
                        "min_stock": _int_field(row.get("min_stock"), 5),
                        "barcode": (row.get("barcode") or "").strip(),
                        "discount_type": (row.get("discount_type") or "none").strip().lower(),
                        "discount_value": row.get("discount_value") or 0,
                    }
                    self._validate_drug_fields(fields)
                except ValueError as e:
                    raise ValueError("خطأ في السطر %d (%s): %s" % (lineno, name, e))
                except Exception:
                    raise ValueError("خطأ في السطر %d (%s): قيمة رقمية غير صالحة" % (lineno, name))
                parsed.append(fields)
        try:     # automatic safety copy before anything is written
            self.backup("_pre_import")
        except Exception:
            pass
        added, updated = 0, 0
        for fields in parsed:
            existing = self.conn.execute(
                "SELECT id FROM drugs WHERE trade_en=? AND strength=?",
                (fields["trade_en"], fields["strength"])).fetchone()
            if existing:
                # Safe re-import: a catalog row must never overwrite what the pharmacy already holds.
                # Real costs, edited selling prices and stock limits stay; a missing (0) price is filled in.
                cur = self.conn.execute("SELECT * FROM drugs WHERE id=?", (existing["id"],)).fetchone()
                keep = dict(fields)
                if keep_existing_prices:
                    keep["buy_price"] = cur["buy_price"]
                    keep["min_stock"] = cur["min_stock"]
                    if (cur["sell_price"] or 0) > 0:
                        keep["sell_price"] = cur["sell_price"]
                    for k in ("trade_ar", "scientific", "company", "form", "category"):
                        if not (fields.get(k) or "").strip():
                            keep[k] = cur[k] or ""
                    keep["strips_per_box"] = cur["strips_per_box"]
                    keep["tablets_per_strip"] = cur["tablets_per_strip"]
                    keep["discount_type"] = cur["discount_type"] or "none"
                    keep["discount_value"] = cur["discount_value"] or 0
                self.update_drug(existing["id"], keep, _commit=False)
                if fields["barcode"]:
                    # v5.7: a barcode that belongs to another drug is
                    # now an error, not a silently dropped row.
                    self._link_barcode_checked(self.conn, fields["barcode"], existing["id"])
                updated += 1
            else:
                self.add_drug(fields, _commit=False)
                added += 1
        self._audit_row(user, "import_drugs",
                        "added %d updated %d from %s" % (added, updated, os.path.basename(str(path))),
                        entity="drug", after={"added": added, "updated": updated})
        self.conn.commit()
        return added, updated

    @staticmethod
    def verify_backup(path):
        """Return True only if path is a readable SQLite DB that passes
        integrity_check. Used before any restore."""
        try:
            conn = sqlite3.connect("file:%s?mode=ro" % path, uri=True, timeout=5)
            try:
                row = conn.execute("PRAGMA integrity_check").fetchone()
                conn.execute("SELECT COUNT(*) FROM drugs").fetchone()
                return bool(row and row[0] == "ok")
            finally:
                conn.close()
        except Exception:
            return False

    def backup(self, suffix=""):
        self._guard_admin()  # v7.27: admin-only surface
        """v5.0: atomic backup via the sqlite3 backup API (no torn copy
        of a live DB), integrity-checked, and pruned to the newest 10
        backups (pre-migration backups are always kept). Backups live
        next to the database file itself."""
        base = os.path.dirname(os.path.abspath(self.path))
        folder = os.path.join(base, "backups")
        os.makedirs(folder, exist_ok=True)
        stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        dest = os.path.join(folder, "pharmacy_%s%s.db" % (stamp, suffix))
        self.conn.commit()
        dest_conn = sqlite3.connect(dest)
        try:
            self.conn.backup(dest_conn)
            row = dest_conn.execute("PRAGMA integrity_check").fetchone()
            if not row or row[0] != "ok":
                raise IOError("فشل التحقق من سلامة النسخة الاحتياطية")
        finally:
            dest_conn.close()
        # prune: keep newest 10 regular backups, always keep pre-migration
        try:
            files = [os.path.join(folder, f) for f in os.listdir(folder)
                     if f.startswith("pharmacy_") and f.endswith(".db")
                     and "pre_migration" not in f]
            files.sort(key=lambda p: os.path.getmtime(p), reverse=True)
            for old in files[10:]:
                try:
                    os.remove(old)
                except Exception:
                    pass
        except Exception:
            pass
        return dest

    # ---------- v2: forecast cache (optional, rebuildable) ----------
    def cache_forecast(self, drug_id, horizon_days, predicted_daily,
                       predicted_total, confidence):
        self.conn.execute(
            """INSERT OR REPLACE INTO forecast_cache
            (drug_id, horizon_days, predicted_daily, predicted_total,
            confidence, computed_at) VALUES (?,?,?,?,?,?)""",
            (int(drug_id), int(horizon_days), float(predicted_daily),
             float(predicted_total), int(confidence), _now()))
        self.conn.commit()

    def cached_forecast(self, drug_id):
        row = self.conn.execute(
            "SELECT * FROM forecast_cache WHERE drug_id=?", (int(drug_id),)).fetchone()
        return dict(row) if row else None

    def close(self):
        try:
            self.conn.close()
        except Exception:
            pass


if __name__ == "__main__":
    db = DB()
    print("drugs:", len(db.search_drugs("", limit=10000)))
    print("low stock:", len(db.low_stock()))
    print("near expiry 90d:", len(db.near_expiry(90)))
    db.close()

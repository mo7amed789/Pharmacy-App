# -*- coding: utf-8 -*-
"""v6.69 — الدليفري: السواقين والطلبات.

كل حاجة هنا مبنية على جداول جديدة (delivery_*). مفيش أي كتابة في
sales / sale_items / sale_returns / shifts من الملف ده؛ البيع والمرتجع
بيمشوا من نفس دوال الكاشير القديمة في اللحظة اللي بنستدعيها فيها
(تسليم الطلبية أو رجوعها)، مش من هنا.

قرارات صاحب الصيدلية (مقفولة):
  • التوصيل مجاني (قراره الأخير). الرسوم فاضلة كإعداد بقيمة صفر:
    لو صفر، مفيش سطر رسوم في أي مكان — لا على الإيصال ولا في الفاتورة
    ولا في التسوية ولا في التقارير. ولو حب يحط رسوم يوم، الإعداد
    بيتحرك من غير أي تعديل في الكود.
  • الفاتورة بتتعمل عند التسليم مش عند الخروج.
  • كاش عند التسليم + المدفوع مقدماً على الكاشير. مفيش كارت مع السواق.
  • تسوية السواق آخر كل شيفت (نفس شاشة عدّ الكاش).
  • كود السواق بيتكتب كل مرة عند الاستلام.
"""
import datetime
import hashlib
import hmac
import random
import secrets
import sqlite3
import threading
import time

K_ENABLED = "delivery_enabled"
K_FEE = "delivery_fee_default"
K_REQUIRE_PHONE = "delivery_require_phone"
K_REQUIRE_ADDRESS = "delivery_require_address"
K_SLIP = "delivery_slip"          # 80mm | a4
K_RESERVE_HOURS = "delivery_reserve_hours"   # v6.75: تحرير تلقائي بعد كام ساعة

STATUSES = ("new", "preparing", "ready", "out", "delivered", "refused", "cancelled")

AR_STATUS = {
    "new": "جديد",
    # v7.10: حالة داخلية بس — بتتكتب جوه معاملة التسليم عشان جهازين مايسلّموش
    # نفس الطلبية. مش في STATUSES فمش بتظهر في أي قائمة اختيار.
    "delivering": "جاري التسليم",
    "preparing": "بيتحضّر",
    "ready": "جاهز",
    "out": "مع السواق",
    "delivered": "تم التسليم",
    "refused": "مرتجع",
    "cancelled": "ملغي",
}


def _now():
    return datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def _today():
    return datetime.date.today().strftime("%Y-%m-%d")


# ---------------------------------------------------------------- إعدادات
def enabled(db):
    return (db.get_setting(K_ENABLED, "0") or "0") == "1"


def default_fee(db):
    try:
        return float(db.get_setting(K_FEE, "0") or 0)
    except (TypeError, ValueError):
        return 0.0


def fee_line(order):
    """سطر الرسوم على الفاتورة/الإيصال — ولا حاجة لو الرسوم صفر."""
    try:
        fee = float((order or {}).get("delivery_fee") or 0)
    except (TypeError, ValueError):
        fee = 0.0
    return fee if fee > 0 else 0.0


def slip_size(db):
    v = (db.get_setting(K_SLIP, "80mm") or "80mm").strip().lower()
    return v if v in ("80mm", "a4") else "80mm"


# ---------------------------------------------------------------- سواقين
# v6.82: كود السواق 6 أرقام من secrets، ومخزّن hash — مش نص.
# الكود بيظهر مرة واحدة بس وقت ما بيتولد أو يتغير (شاشة السواقين).
CODE_DIGITS = 6
CODE_PBKDF2_ROUNDS = 120000
CODE_SALT_BYTES = 16


def _clean_code(code):
    code = "".join(ch for ch in str(code or "") if ch.isdigit())
    return code[:CODE_DIGITS]


def _hash_code(code, salt_hex=None):
    """(salt_hex, hash_hex) — PBKDF2-SHA256 مع ملح لكل سواق."""
    salt = bytes.fromhex(salt_hex) if salt_hex else secrets.token_bytes(CODE_SALT_BYTES)
    dk = hashlib.pbkdf2_hmac("sha256", str(code).encode("utf-8"), salt, CODE_PBKDF2_ROUNDS)
    return salt.hex(), dk.hex()


def _code_matches(code, salt_hex, hash_hex):
    try:
        if not (salt_hex and hash_hex):
            return False
        _salt, dk = _hash_code(code, salt_hex)
        return hmac.compare_digest(dk, str(hash_hex))
    except Exception:
        return False


def code_taken(db, code, exclude_id=None):
    """الكود مستخدم عند سواق تاني؟ المقارنة بالـhash، مفيش نص مخزّن."""
    code = _clean_code(code)
    if not code:
        return False
    rows = db.conn.execute(
        "SELECT id, code_salt, code_hash FROM delivery_drivers").fetchall()
    for r in rows:
        if exclude_id is not None and r["id"] == exclude_id:
            continue
        if _code_matches(code, r["code_salt"], r["code_hash"]):
            return True
    return False


def gen_code(db, digits=CODE_DIGITS):
    """كود رقمي مش مستخدم، من secrets (مش random)."""
    digits = int(digits or CODE_DIGITS)
    for _ in range(200):
        code = "%0*d" % (digits, secrets.randbelow(10 ** digits))
        if not code_taken(db, code):
            return code
    raise RuntimeError("مش قادر أولّد كود فاضي — عدد السواقين كبير على %d أرقام" % digits)


def _set_code(db, driver_id, code):
    salt_hex, hash_hex = _hash_code(code)
    db.conn.execute(
        "UPDATE delivery_drivers SET code='', code_salt=?, code_hash=?,"
        " code_legacy=0, code_changed_at=? WHERE id=?",
        (salt_hex, hash_hex, _now(), driver_id))
    db.conn.commit()


def add_driver(db, full_name, alias="", phone="", cash_float=0.0,
               code=None, user="", notes="", branch_id=None):
    """إضافة سواق. الكود بيتولد 6 أرقام لو مش متحدد، وبيتخزن hash بس."""
    did, _code = add_driver_with_code(db, full_name, alias=alias, phone=phone,
                                      cash_float=cash_float, code=code,
                                      user=user, notes=notes, branch_id=branch_id)
    return did


def add_driver_with_code(db, full_name, alias="", phone="", cash_float=0.0,
                         code=None, user="", notes="", branch_id=None):
    """زي add_driver بس بترجع (id, الكود الجديد) — الكود بيتعرض مرة واحدة."""
    full_name = (full_name or "").strip()
    if not full_name:
        raise ValueError("اسم السواق مطلوب")
    code = _clean_code(code) if code else gen_code(db)
    if len(code) != CODE_DIGITS:
        raise ValueError("الكود لازم %d أرقام" % CODE_DIGITS)
    if code_taken(db, code):
        raise ValueError("الكود ده مستخدم بالفعل")
    cur = db.conn.execute(
        """INSERT INTO delivery_drivers
           (full_name, alias, phone, code, cash_float, active, notes,
            created_at, code_changed_at, branch_id)
           VALUES (?,?,?,'',?,1,?,?,?,?)""",
        (full_name, (alias or "").strip(), (phone or "").strip(),
         float(cash_float or 0), (notes or "").strip(), _now(), _now(),
         (int(branch_id) if branch_id not in (None, "", 0, "0") else None)))
    db.conn.commit()
    did = cur.lastrowid
    _set_code(db, did, code)
    if hasattr(db, "audit"):
        # الكود نفسه مبيتكتبش في اللوج — بس إن كود اتعمل.
        db.audit(user or "", "delivery_driver_add", "%s (code issued)" % full_name)
    return did, code


def set_driver_code(db, driver_id, code=None, user=""):
    """تغيير الكود. القديم بيقف على طول، والجديد بيتعرض مرة واحدة.

    الكود بيتخزن hash — القيمة نفسها مبتتكتبش في audit_log ولا في أي لوج،
    اللوج بيقول بس إن الكود اتغير.
    """
    row = db.conn.execute(
        "SELECT id, full_name FROM delivery_drivers WHERE id=?",
        (driver_id,)).fetchone()
    if not row:
        raise ValueError("السواق مش موجود")
    code = _clean_code(code) if code else gen_code(db)
    if len(code) != CODE_DIGITS:
        raise ValueError("الكود لازم %d أرقام" % CODE_DIGITS)
    if code_taken(code=code, db=db, exclude_id=driver_id):
        raise ValueError("الكود ده مستخدم بالفعل")
    _set_code(db, driver_id, code)
    if hasattr(db, "audit"):
        db.audit(user or "", "delivery_driver_code",
                 "%s (code changed)" % row["full_name"])
    return code


def set_driver_active(db, driver_id, active, user=""):
    db.conn.execute("UPDATE delivery_drivers SET active=? WHERE id=?",
                    (1 if active else 0, driver_id))
    db.conn.commit()
    if hasattr(db, "audit"):
        db.audit(user or "", "delivery_driver_active",
                 "%s=%s" % (driver_id, "on" if active else "off"))


def list_drivers(db, active_only=True):
    q = "SELECT * FROM delivery_drivers"
    if active_only:
        q += " WHERE active=1"
    q += " ORDER BY active DESC, full_name"
    return [dict(r) for r in db.conn.execute(q).fetchall()]


def get_driver(db, driver_id):
    r = db.conn.execute("SELECT * FROM delivery_drivers WHERE id=?",
                        (driver_id,)).fetchone()
    return dict(r) if r else None


def driver_by_code(db, code):
    """السواق صاحب الكود ده (السواقين الشغالين بس) — بالـhash مش بالنص."""
    code = _clean_code(code)
    if not code:
        return None
    rows = db.conn.execute(
        "SELECT * FROM delivery_drivers WHERE active=1").fetchall()
    for r in rows:
        if _code_matches(code, r["code_salt"], r["code_hash"]):
            return dict(r)
    return None


def display_name(driver):
    """الاسم اللي بيظهر في الفواتير والتقارير: الاسم المستعار لو موجود."""
    if not driver:
        return ""
    return (driver.get("alias") or "").strip() or (driver.get("full_name") or "").strip()


# ------------------------------------------------ v7.40: فرع السواق وشيفته
def _active_branch_ids(db):
    try:
        return [int(r[0]) for r in db.conn.execute(
            "SELECT id FROM branches WHERE active=1 ORDER BY id").fetchall()]
    except Exception:
        return []


def effective_branch(db, branch_id):
    """الفرع الفعلي لطلبية أو لسواق. NULL معناها «لسه ما اتعيّنش».

    لو الصيدلية على فرع واحد شغّال، NULL بتتحسب الفرع ده، فالصيدلية اللي
    على فرع واحد تفضل شغالة زي ما هي من غير أي إعداد. لو فيه أكتر من فرع،
    NULL بتفضل NULL: مش هتاخد طلبيات لحد ما الصيدلي يعيّن الفرع.
    """
    try:
        if branch_id is not None and int(branch_id) > 0:
            return int(branch_id)
    except (TypeError, ValueError):
        pass
    act = _active_branch_ids(db)
    return act[0] if len(act) == 1 else None


def branch_name(db, branch_id):
    if branch_id is None:
        return ""
    try:
        r = db.conn.execute("SELECT name FROM branches WHERE id=?",
                            (int(branch_id),)).fetchone()
    except Exception:
        return ""
    return str(r["name"] or "") if r else ""


def set_driver_branch(db, driver_id, branch_id, user=""):
    """فرع السواق. الطلبية بتروح لسواق فرعها بس — مش لأي سواق شغّال."""
    d = get_driver(db, driver_id)
    if not d:
        raise ValueError("السواق مش موجود")
    bid = None
    if branch_id not in (None, "", 0, "0"):
        try:
            bid = int(branch_id)
        except (TypeError, ValueError):
            raise ValueError("الفرع غير معروف")
        if not branch_name(db, bid):
            raise ValueError("الفرع غير موجود")
    db.conn.execute("UPDATE delivery_drivers SET branch_id=? WHERE id=?",
                    (bid, driver_id))
    db.conn.commit()
    if hasattr(db, "audit"):
        db.audit(user or "", "delivery_driver_branch",
                 "%s -> %s" % (display_name(d) or driver_id,
                               branch_name(db, bid) or "غير معيّن"))
    return bid


def same_branch(db, driver_branch, order_branch):
    """هل فرع السواق هو فرع الطلبية؟ (شوف effective_branch للاستثناء)"""
    dbid = effective_branch(db, driver_branch)
    obid = effective_branch(db, order_branch)
    if dbid is None and obid is None:
        # مفيش فرع متعيّن على أي من الاتنين: مسموح بس لو مفيش تقسيم فروع أصلاً
        return len(_active_branch_ids(db)) <= 1
    return dbid is not None and dbid == obid


def driver_shift(db, driver_id):
    """الشيفت المفتوح للسواق دلوقتي، أو None لو مش في شيفت."""
    if not driver_id:
        return None
    try:
        r = db.conn.execute(
            "SELECT * FROM delivery_driver_shifts WHERE driver_id=?"
            " AND COALESCE(ended_at,'')='' ORDER BY id DESC LIMIT 1",
            (int(driver_id),)).fetchone()
    except Exception:
        return None
    return dict(r) if r else None


def on_shift(db, driver_id):
    return driver_shift(db, driver_id) is not None


def start_driver_shift(db, driver_id, ip="", user=""):
    """السواق بيبدأ شيفته من صفحته. من غير شيفت مفيش طلبات بتوصل له."""
    d = get_driver(db, driver_id)
    if not d:
        raise ValueError("السواق مش موجود")
    if not int(d.get("active") or 0):
        raise ValueError("حسابك موقوف — كلّم الصيدلية")
    cur = driver_shift(db, driver_id)
    if cur:
        return cur
    db.conn.execute(
        "INSERT INTO delivery_driver_shifts (driver_id, branch_id, started_at, start_ip)"
        " VALUES (?,?,?,?)",
        (int(driver_id), d.get("branch_id"), _now(), ip or ""))
    db.conn.commit()
    if hasattr(db, "audit"):
        db.audit(user or display_name(d), "delivery_driver_shift_start",
                 "%s" % (display_name(d) or driver_id))
    return driver_shift(db, driver_id)


def end_driver_shift(db, driver_id, ip="", user=""):
    """السواق قفل شيفته — الطلبات بقت مش بتوصل له."""
    cur = driver_shift(db, driver_id)
    if not cur:
        return False
    db.conn.execute(
        "UPDATE delivery_driver_shifts SET ended_at=?, end_ip=? WHERE id=?",
        (_now(), ip or "", cur["id"]))
    db.conn.commit()
    if hasattr(db, "audit"):
        d = get_driver(db, driver_id) or {}
        db.audit(user or display_name(d), "delivery_driver_shift_end",
                 "%s" % (display_name(d) or driver_id))
    return True


def shift_summary(db):
    """مين على الشيفت دلوقتي — بيتعرض على شاشة الصيدلية."""
    out = []
    for d in list_drivers(db, active_only=True):
        if on_shift(db, d["id"]):
            out.append(display_name(d) or d.get("full_name") or str(d["id"]))
    return out


# ---------------------------------------------------------------- طلبات
def next_order_no(db, when=None):
    day = (when or _today()).replace("-", "")
    prefix = "DLV-%s-" % day
    row = db.conn.execute(
        "SELECT order_no FROM delivery_orders WHERE order_no LIKE ? ORDER BY id DESC LIMIT 1",
        (prefix + "%",)).fetchone()
    n = 1
    if row and row["order_no"]:
        try:
            n = int(str(row["order_no"]).rsplit("-", 1)[1]) + 1
        except (IndexError, ValueError):
            n = 1
    return prefix + "%04d" % n


def create_order(db, items, customer_name="", phone="", address="", area="",
                 delivery_fee=0.0, payment_mode="cod", notes="",
                 entered_by="", customer_id=None, branch_id=None,
                 shift_id=None, when=None, prepaid_method="cash"):
    """بتعمل طلبية بحالة new. المخزون مش بيتحرك هنا خالص —
    البضاعة بتخرج من الرف وقت ما السواق ياخدها."""
    # v6.93: نفس بوابة الترخيص — طلبية دليفري جديدة بس. تعديل طلبية
    # قايمة أو تسليمها أو إلغاؤها مش بيتلمس.
    try:
        import licensing as _licence
        _licence_block = _licence.sale_blocked_message(db)
    except Exception:
        _licence_block = ""
    if _licence_block:
        raise ValueError(_licence_block)
    if not items:
        raise ValueError("الطلبية فاضية")
    # v7.40: الطلبية بتتسجل على فرع اللي دخلها، عشان تتقدم لسواقين الفرع
    # ده بس. الصيدلية اللي على فرع واحد: الفرع الوحيد. مفيش فروع: NULL.
    if branch_id is None:
        try:
            branch_id = db.user_branch_id(entered_by) if entered_by else None
        except Exception:
            branch_id = None
        if branch_id is None:
            _act = _active_branch_ids(db)
            if len(_act) == 1:
                branch_id = _act[0]
    subtotal = 0.0
    for it in items:
        subtotal += float(it.get("line_total") or 0)
    total = subtotal + float(delivery_fee or 0)
    no = next_order_no(db, when)
    # v7.4: الطلبية المدفوعة مقدماً بتحتفظ بطريقة القبض (كاش/كارت/محفظة)،
    # لأن الاسترداد بيرجع بنفس الطريقة اللي الفلوس جت بيها.
    prepaid_method = (prepaid_method or "cash").strip().lower()
    if prepaid_method not in ("cash", "card", "wallet"):
        prepaid_method = "cash"
    cur = db.conn.execute(
        """INSERT INTO delivery_orders
           (order_no, date, customer_id, customer_name, phone, address, area,
            status, entered_by, entered_at, delivery_fee, payment_mode,
            subtotal, total, notes, branch_id, shift_id, created_at,
            prepaid_method)
           VALUES (?,?,?,?,?,?,?,'new',?,?,?,?,?,?,?,?,?,?,?)""",
        (no, when or _today(), customer_id, customer_name, phone, address, area,
         entered_by, _now(), float(delivery_fee or 0), payment_mode,
         subtotal, total, notes, branch_id, shift_id, _now(), prepaid_method))
    oid = cur.lastrowid
    for it in items:
        db.conn.execute(
            """INSERT INTO delivery_order_items
               (order_id, drug_id, batch_id, pack_level, qty_display, qty_units,
                unit_price, line_total, free_text)
               VALUES (?,?,?,?,?,?,?,?,?)""",
            (oid, it.get("drug_id"), it.get("batch_id"),
             it.get("pack_level", "box"), float(it.get("qty_display") or 0),
             int(it.get("qty_units") or 0), float(it.get("unit_price") or 0),
             float(it.get("line_total") or 0), it.get("free_text", "")))
    db.conn.commit()
    # v7.3: «مدفوع مقدماً» — الفلوس بتتسجل وقت ما تتقبض فعلاً (هنا)،
    # مش وقت التسليم. الفاتورة بتتسجل وقت التسليم وبتفضل prepaid، فالدرج
    # بيشوف الإيصال مرة واحدة والإيراد بيشوف الفاتورة مرة واحدة.
    if (payment_mode or "cod") == "prepaid":
        record_prepaid_receipt(db, oid, entered_by, shift_id, total, no,
                               method=prepaid_method)
    if hasattr(db, "audit"):
        db.audit(entered_by or "", "delivery_order_new", "%s total=%.2f" % (no, total))
    return oid


def record_prepaid_receipt(db, order_id, user, shift_id, amount, order_no="",
                           method="cash"):
    """v7.3: إيصال استلام لطلبية مدفوعة مقدماً — فلوس داخلة، مش بيع."""
    try:
        amount = float(amount or 0)
    except (TypeError, ValueError):
        return None
    if amount <= 0:
        return None
    if not shift_id:
        try:
            sh = db.open_shift_for(user or "") or db.active_shift_id()
            shift_id = sh["id"] if isinstance(sh, dict) else sh
        except Exception:
            shift_id = None
    method = (method or "cash").strip().lower()
    if method not in ("cash", "card", "wallet"):
        method = "cash"
    cur = db.conn.execute(
        """INSERT INTO prepaid_receipts
           (order_id, order_no, shift_id, kind, amount, method, user, created_at,
            note)
           VALUES (?,?,?,'in',?,?,?,?,'')""",
        (order_id, order_no or "", shift_id, amount, method, user or "", _now()))
    db.conn.commit()
    if hasattr(db, "audit"):
        db.audit(user or "", "prepaid_receipt",
                 "%s in %.2f shift=%s" % (order_no or order_id, amount, shift_id))
    return cur.lastrowid


def refund_prepaid_receipt(db, order_id, user, shift_id=None, reason=""):
    """v7.3/v7.4: مرتجع طلبية مدفوعة مقدماً لسه ما اتسلّمتش.

    الفلوس بترجع بنفس الطريقة اللي اتقبضت بيها:
      • كاش: بتخرج من درج وردية الإلغاء (عجز حقيقي، مسجّل، مش مشطوب).
      • كارت/محفظة: الدرج ما بيتلمسش خالص.
    ولو الإيصال الأصلي مش موجود (طلبية قديمة)، بنفترض كاش ونكتبها في
    ملاحظة الإيصال إن ده احتياطي.
    """
    o = get_order(db, order_id)
    if not o or (o.get("payment_mode") or "cod") != "prepaid":
        return None
    if o.get("sale_id"):
        return None                      # اتسلّمت: المرتجع بيمشي على الفاتورة
    rows = db.conn.execute(
        "SELECT * FROM prepaid_receipts WHERE order_id=? ORDER BY id",
        (order_id,)).fetchall()
    paid = 0.0
    original = None
    for r in rows:
        if (r["kind"] or "in") == "in":
            paid += float(r["amount"] or 0)
            if original is None:
                original = r
        else:
            paid -= float(r["amount"] or 0)
    already = db.conn.execute(
        "SELECT COALESCE(SUM(amount),0) s FROM prepaid_receipts"
        " WHERE order_id=? AND kind='refund'", (order_id,)).fetchone()["s"]
    if original is None and not rows:
        # مفيش إيصال أصلي خالص (طلبية قديمة): بنرد قيمة الطلبية كاش
        # ونكتب في الملاحظة إنه احتياطي — مش بنسيب الفلوس معلّقة.
        paid = float(o.get("total") or 0)
    left = round(float(paid or 0) - float(already or 0), 2)
    if left <= 0:
        return None
    if original is not None:
        method = (original["method"] or "cash").strip().lower()
        if method not in ("cash", "card", "wallet"):
            method = "cash"
        orig_shift = original["shift_id"]
        note = reason or ""
        if (orig_shift is not None and shift_id is not None
                and int(orig_shift) != int(shift_id)):
            note = ((note + " — ") if note else "") + (
                "الإيصال الأصلي اتقبض في وردية %s" % orig_shift)
    else:
        method = (o.get("prepaid_method") or "cash").strip().lower()
        if method not in ("cash", "card", "wallet"):
            method = "cash"
        note = ((reason + " — ") if reason else "") + (
            "مفيش إيصال أصلي — اترد بالطريقة المسجلة على الطلبية")
    if not shift_id:
        try:
            sh = db.open_shift_for(user or "") or db.active_shift_id()
            shift_id = sh["id"] if isinstance(sh, dict) else sh
        except Exception:
            shift_id = None
    cur = db.conn.execute(
        """INSERT INTO prepaid_receipts
           (order_id, order_no, shift_id, kind, amount, method, user, created_at,
            note)
           VALUES (?,?,?,'refund',?,?,?,?,?)""",
        (order_id, o.get("order_no") or "", shift_id, left, method,
         user or "", _now(), note))
    db.conn.commit()
    if hasattr(db, "audit"):
        db.audit(user or "", "prepaid_refund",
                 "%s out %.2f (%s) shift=%s %s" % (
                     o.get("order_no") or order_id, left, method, shift_id, note))
    return cur.lastrowid


def get_order(db, order_id):
    r = db.conn.execute("SELECT * FROM delivery_orders WHERE id=?",
                        (order_id,)).fetchone()
    return dict(r) if r else None


def order_by_no(db, order_no):
    r = db.conn.execute("SELECT * FROM delivery_orders WHERE order_no=?",
                        (str(order_no or "").strip(),)).fetchone()
    return dict(r) if r else None


def order_items(db, order_id):
    return [dict(r) for r in db.conn.execute(
        "SELECT * FROM delivery_order_items WHERE order_id=? ORDER BY id",
        (order_id,)).fetchall()]


def list_orders(db, status=None, day=None, limit=300):
    q = "SELECT * FROM delivery_orders WHERE 1=1"
    args = []
    if status:
        q += " AND status=?"
        args.append(status)
    if day:
        q += " AND date=?"
        args.append(day)
    q += " ORDER BY id DESC LIMIT ?"
    args.append(int(limit))
    return [dict(r) for r in db.conn.execute(q, args).fetchall()]


def set_status(db, order_id, status, user="", shift_id=None):
    if status not in STATUSES:
        raise ValueError("حالة غير معروفة: %s" % status)
    db.conn.execute("UPDATE delivery_orders SET status=? WHERE id=?",
                    (status, order_id))
    db.conn.commit()
    if status in ("cancelled", "refused"):
        # v7.3: طلبية مدفوعة مقدماً اتلغت قبل التسليم — الفلوس بترجع من
        # وردية الإلغاء، فدرجها بينقص بقيمتها (مفيش فاتورة تتحاسب).
        try:
            refund_prepaid_receipt(db, order_id, user, shift_id, reason=status)
        except Exception:
            pass
        release_order_reservations(db, order_id, status, user)
    if hasattr(db, "audit"):
        db.audit(user or "", "delivery_order_status", "%s=%s" % (order_id, status))


def mark_prepared(db, order_id, user):
    """مين حضّر الطلبية — لازم يوزر مسجل دخول، مفيش تحضير من غير اسم.

    v6.74: التحضير مرة واحدة بس. الدوسة التانية متأذيش ومبتغيرش اسم
    أول واحد حضّر ولا وقته، والتحضير بعد ما السواق يستلم مرفوض —
    عشان الطلبية مترجعش لـ«جاهزة» بعد ما خرجت من الصيدلية.
    """
    user = (user or "").strip()
    if not user:
        raise ValueError("لازم تسجيل دخول عشان اسم اللي حضّر يتسجل")
    o = get_order(db, order_id)
    if not o:
        raise ValueError("الطلبية مش موجودة")
    if o.get("prepared_by"):
        return {"already": True, "prepared_by": o["prepared_by"],
                "prepared_at": o.get("prepared_at") or ""}
    if o["status"] not in ("new", "preparing"):
        raise ValueError("الطلبية دي حالتها «%s» — مش في مرحلة التحضير خلاص"
                         % AR_STATUS.get(o["status"], o["status"]))
    cur = db.conn.execute(
        "UPDATE delivery_orders SET prepared_by=?, prepared_at=?, status='ready'"
        " WHERE id=? AND (prepared_by IS NULL OR prepared_by='')"
        " AND status IN ('new','preparing')",
        (user, _now(), order_id))
    if cur.rowcount != 1:
        # v7.11: جهاز تاني سبقنا. يا إما حضّرها حد، يا إما السواق خدها
        # في اللحظة اللي بين القراية والتحديث — وممنوع ترجع «جاهزة» بعد
        # ما خرجت من الصيدلية.
        try:
            db.conn.rollback()
        except Exception:
            pass
        fresh = get_order(db, order_id) or {}
        if fresh.get("prepared_by"):
            return {"already": True,
                    "prepared_by": fresh.get("prepared_by") or "",
                    "prepared_at": fresh.get("prepared_at") or ""}
        raise ValueError(
            "الطلبية دي خرجت مع السواق خلاص — مش هترجع «جاهزة» (حالتها: %s)"
            % AR_STATUS.get(fresh.get("status") or "", fresh.get("status") or ""))
    db.conn.commit()
    if hasattr(db, "audit"):
        db.audit(user, "delivery_order_prepared", str(order_id))
    o = get_order(db, order_id)
    return {"already": False, "prepared_by": o.get("prepared_by") or "",
            "prepared_at": o.get("prepared_at") or ""}


def mark_picked(db, order_id, driver_id, ip=""):
    """استلام السواق — بيتسجل بكوده من صفحة الموبايل، مش من الكاشير.

    v6.75: الكمية بتتحجز لحظة الخروج مع السواق (قرار صاحب الصيدلية).
    الحجز مش حركة مخزون ومش بيع: البضاعة لسه على الرف وبتنزل منه
    وقت الفاتورة بس، لكنها بتخرج من «المتاح» للكاشير من اللحظة دي.
    """
    o = get_order(db, order_id)
    if not o:
        raise ValueError("الطلبية مش موجودة")
    # v6.82: الاستلام لطلبية «جاهزة» بس — اللي اتقالت لها «تم التحضير».
    # قبل كده كان بيقبل جديد وبيتحضّر كمان، يعني السواق ياخد طلبية
    # لسه بتتحضّر.
    if o["status"] != "ready":
        raise ValueError("الطلبية دي مش جاهزة للاستلام (حالتها: %s) — "
                         "لازم تتحضّر الأول" %
                         AR_STATUS.get(o["status"], o["status"]))
    reserve_for_order(db, order_id, user=o.get("prepared_by") or "", ip=ip)
    # v6.97: التحديث وسطر الاستلام في معاملة واحدة. قبل كده كان فيه
    # commit في النص: لو الجهاز وقع أو الكهربا قطعت بينهم، الطلبية كانت
    # بتفضل «خرجت مع السواق» من غير أي سطر في سجل الاستلام — يعني مفيش
    # دليل مين خدها. دلوقتي يا الاتنين يا ولا واحد.
    # v7.11: والتحديث نفسه شرطي على status='ready'. سواقين على نفس
    # الطلبية في نفس اللحظة: واحد بس بيكسب، والتاني بياخد جملة واحدة
    # بدل ما الاتنين يفتكروا إنهم شايلين نفس الطلبية.
    try:
        cur = db.conn.execute(
            "UPDATE delivery_orders SET driver_id=?, picked_at=?, status='out'"
            " WHERE id=? AND status='ready'",
            (driver_id, _now(), order_id))
        if cur.rowcount != 1:
            try:
                db.conn.rollback()
            except Exception:
                pass
            fresh = get_order(db, order_id) or {}
            if fresh.get("status") == "out" and fresh.get("driver_id"):
                raise ValueError("الطلبية دي استلمها سواق تاني دلوقتي — مش هتتسجل مرتين")
            raise ValueError(
                "الطلبية دي حالتها اتغيرت (حالتها: %s) — أعد المحاولة"
                % AR_STATUS.get(fresh.get("status") or "", fresh.get("status") or ""))
        db.conn.execute(
            "INSERT INTO delivery_pickup_log (order_id, driver_id, ok, reason, ip, created_at)"
            " VALUES (?,?,1,'',?,?)", (order_id, driver_id, ip or "", _now()))
        db.conn.commit()
    except Exception:
        try:
            db.conn.rollback()
        except Exception:
            pass
        raise


def log_pickup_fail(db, order_no, code, reason, ip=""):
    """محاولة استلام فاشلة — بتتسجل عشان كود مشترك يبان في اللوج."""
    o = order_by_no(db, order_no) or {}
    d = driver_by_code(db, code) or {}
    db.conn.execute(
        "INSERT INTO delivery_pickup_log (order_id, driver_id, ok, reason, ip, created_at)"
        " VALUES (?,?,0,?,?,?)",
        (o.get("id"), d.get("id"), str(reason or "")[:120], ip or "", _now()))
    db.conn.commit()


# ------------------------------------------------- حدود محاولات الاستلام
# v6.82: المحاولات الغلط بقت محسوبة على 3 مستويات: الطلبية، الـIP،
# والكل مع بعض — والعدّ من قاعدة البيانات مش من الذاكرة (الذاكرة
# بتتصفّر مع كل إعادة تشغيل، والكود كان بيتخمّن من غير حد).
PICKUP_WINDOW_MIN = 15
PICKUP_MAX_PER_ORDER = 5
PICKUP_MAX_PER_IP = 10
PICKUP_MAX_GLOBAL = 30


def _pickup_since(minutes=PICKUP_WINDOW_MIN):
    # نفس صيغة delivery_pickup_log.created_at (_now) بالظبط — المقارنة نصية.
    return (datetime.datetime.now()
            - datetime.timedelta(minutes=minutes)).strftime("%Y-%m-%d %H:%M:%S")


def pickup_attempts(db, order_no="", ip="", minutes=PICKUP_WINDOW_MIN):
    """عدّ المحاولات الفاشلة في آخر نافذة زمنية: (per_order, per_ip, global)."""
    since = _pickup_since(minutes)
    per_order = 0
    try:
        if order_no:
            row = db.conn.execute(
                "SELECT COUNT(*) c FROM delivery_pickup_log l"
                " JOIN delivery_orders o ON o.id=l.order_id"
                " WHERE l.ok=0 AND l.created_at>=? AND o.order_no=?",
                (since, order_no)).fetchone()
            per_order = int(row["c"] or 0)
    except Exception:
        per_order = 0
    try:
        row = db.conn.execute(
            "SELECT COUNT(*) c FROM delivery_pickup_log"
            " WHERE ok=0 AND created_at>=? AND ip=?",
            (since, ip or "")).fetchone()
        per_ip = int(row["c"] or 0)
    except Exception:
        per_ip = 0
    try:
        row = db.conn.execute(
            "SELECT COUNT(*) c FROM delivery_pickup_log"
            " WHERE ok=0 AND created_at>=?", (since,)).fetchone()
        global_n = int(row["c"] or 0)
    except Exception:
        global_n = 0
    return per_order, per_ip, global_n


def pickup_blocked(db, order_no="", ip="", minutes=PICKUP_WINDOW_MIN):
    """رسالة عربية لو الحد اتعدّى، أو "" لو لسه مسموح."""
    per_order, per_ip, global_n = pickup_attempts(db, order_no, ip, minutes)
    if per_order >= PICKUP_MAX_PER_ORDER:
        return ("محاولات كتير غلط على الطلبية دي — استنى %d دقيقة أو كلّم الصيدلية"
                % minutes)
    if per_ip >= PICKUP_MAX_PER_IP:
        return ("محاولات كتير غلط من الجهاز ده — استنى %d دقيقة" % minutes)
    if global_n >= PICKUP_MAX_GLOBAL:
        return ("محاولات استلام غلط كتير دلوقتي — استنى %d دقيقة" % minutes)
    return ""


def cash_due_for_driver(db, driver_id, shift_id=None, day=None):
    """اللي المفروض يكون مع السواق: طلبات كاش اتسلمت (رسوم الدليفري داخلة)."""
    q = ("SELECT COALESCE(SUM(total),0) AS s, COUNT(*) AS n FROM delivery_orders"
         " WHERE driver_id=? AND status='delivered' AND payment_mode='cod'")
    args = [driver_id]
    if shift_id is not None:
        q += " AND shift_id=?"
        args.append(shift_id)
    if day:
        q += " AND date=?"
        args.append(day)
    r = db.conn.execute(q, args).fetchone()
    return {"cash": float(r["s"] or 0), "orders": int(r["n"] or 0)}


# ------------------------------------------------------------ حجز الكمية (v6.75)
# الحجز مش حركة مخزون: صف في delivery_reservations بس. البضاعة على الرف
# لحد ما الفاتورة تتعمل عند التسليم، لكنها مش «متاحة» للكاشير.
_RESERVE_LOCK = threading.Lock()


def reserve_hours(db):
    """تحرير تلقائي بعد كام ساعة — إعداد لكل صيدلية، الافتراضي 24."""
    try:
        h = float(str(db.get_setting(K_RESERVE_HOURS, "") or 24))
    except (TypeError, ValueError):
        h = 24.0
    return h if h > 0 else 24.0


def _on_hand(db, drug_id):
    bsql = ""
    try:
        bsql = db._bsql()
    except Exception:
        bsql = ""
    r = db.conn.execute(
        "SELECT COALESCE(SUM(qty_units),0) s FROM batches"
        " WHERE drug_id=? AND qty_units>0" + bsql, (drug_id,)).fetchone()
    return int(r["s"] or 0)



def _norm_text(text):
    """توحيد الألف/الياء/التاء المربوطة في اللي المستخدم بيكتبه."""
    out = str(text or "")
    for a, b in (("أ", "ا"), ("إ", "ا"), ("آ", "ا"), ("ى", "ي"), ("ة", "ه")):
        out = out.replace(a, b)
    return out


def search_suggestions(db, term, limit=8):
    """v6.86: اقتراحات البحث في نافذة الطلبية — اسم + سعر + المتاح.

    - الباركود بالظبط بيرجّع صنف واحد بس (من غير قايمة).
    - الاسم بيتطابق من أي جزء في الكلمة، بعد توحيد الألف/الياء/التاء.
    - المتاح = اللي في المخزن ناقص المحجوز للطلبيات.
    """
    t = (term or "").strip()
    out = []
    if not t:
        return out
    try:
        hit = db.conn.execute(
            "SELECT d.id, d.trade_ar, d.trade_en, d.sell_price FROM barcodes b"
            " JOIN drugs d ON d.id=b.drug_id"
            " WHERE b.barcode=? AND COALESCE(d.active,1)=1", (t,)).fetchone()
        if hit:
            return [{"drug_id": hit["id"],
                     "name": hit["trade_ar"] or hit["trade_en"] or "",
                     "price": float(hit["sell_price"] or 0),
                     "stock": max(0, _on_hand(db, hit["id"]) - reserved_units(db, hit["id"])),
                     "barcode": True}]
    except Exception:
        pass
    if len(t) < 2:
        return out
    pat = "%" + _norm_text(t) + "%"
    try:
        rows = db.conn.execute(
            "SELECT id, trade_ar, trade_en, sell_price FROM drugs"
            " WHERE (" + _NORM_COL("trade_ar") + " LIKE ?"
            "    OR " + _NORM_COL("trade_en") + " LIKE ?)"
            "   AND COALESCE(active,1)=1"
            " ORDER BY trade_ar LIMIT ?", (pat, pat, int(limit))).fetchall()
    except Exception:
        return out
    for r in rows:
        out.append({"drug_id": r["id"],
                    "name": r["trade_ar"] or r["trade_en"] or "",
                    "price": float(r["sell_price"] or 0),
                    "stock": max(0, _on_hand(db, r["id"]) - reserved_units(db, r["id"])),
                    "barcode": False})
    return out

def reserved_units(db, drug_id):
    r = db.conn.execute(
        "SELECT COALESCE(SUM(qty_units),0) s FROM delivery_reservations"
        " WHERE drug_id=? AND (released_at IS NULL OR released_at='')",
        (drug_id,)).fetchone()
    return int(r["s"] or 0)


def reserved_map(db, drug_ids):
    out = {}
    ids = [int(i) for i in drug_ids]
    for i in range(0, len(ids), 900):
        chunk = ids[i:i + 900]
        q = ",".join("?" * len(chunk))
        for r in db.conn.execute(
                "SELECT drug_id, COALESCE(SUM(qty_units),0) s FROM delivery_reservations"
                " WHERE drug_id IN (%s) AND (released_at IS NULL OR released_at='')"
                " GROUP BY drug_id" % q, chunk).fetchall():
            out[r["drug_id"]] = int(r["s"] or 0)
    return out


def reservation_orders(db, drug_id):
    """مين حاجز الصنف ده دلوقتي — للتحذير لما الكاشير يبيع محجوز."""
    rows = db.conn.execute(
        "SELECT r.qty_units, o.id AS order_id, o.order_no, o.customer_name"
        " FROM delivery_reservations r JOIN delivery_orders o ON o.id=r.order_id"
        " WHERE r.drug_id=? AND (r.released_at IS NULL OR r.released_at='')"
        " ORDER BY r.id", (drug_id,)).fetchall()
    return [dict(r) for r in rows]


def _order_reservations(db, order_id, active_only=True):
    q = ("SELECT * FROM delivery_reservations WHERE order_id=?"
         + (" AND (released_at IS NULL OR released_at='')" if active_only else ""))
    return [dict(r) for r in db.conn.execute(q, (order_id,)).fetchall()]


def reserve_for_order(db, order_id, user="", ip=""):
    """بيحجز كمية الطلبية لحظة خروجها مع السواق.

    لو المتاح (على الرف − محجوز) مش كفاية، بيرفض برسالة عادية بتقول
    الصنف — مش بيبيع زيادة ولا بيسيب الطلبية نص محجوزة.
    """
    auto_release_stale(db, user="system")
    with _RESERVE_LOCK:
        existing = _order_reservations(db, order_id)
        if existing:
            return {"reserved": sum(int(r["qty_units"] or 0) for r in existing),
                    "already": True}
        items = order_items(db, order_id)
        need = []
        for it in items:
            if not it.get("drug_id"):
                continue
            qty = int(it.get("qty_units") or 0)
            if qty <= 0:
                continue
            need.append((it["drug_id"], qty, it.get("free_text") or ""))
        if not need:
            return {"reserved": 0, "already": False}
        # تجميع نفس الصنف لو متكرر في الطلبية
        merged = {}
        for did, qty, _name in need:
            merged[did] = merged.get(did, 0) + qty
        try:
            for did, qty in merged.items():
                on_hand = _on_hand(db, did)
                reserved = reserved_units(db, did)
                if on_hand - reserved < qty:
                    d = db.conn.execute("SELECT trade_en, trade_ar FROM drugs WHERE id=?",
                                        (did,)).fetchone()
                    name = (d["trade_ar"] or d["trade_en"]) if d else str(did)
                    raise ValueError(
                        "المتاح من «%s» مش كفاية: المتاح %.0f والمطلوب %d"
                        % (name, max(0, on_hand - reserved), qty))
            now = _now()
            for did, qty in merged.items():
                db.conn.execute(
                    "INSERT INTO delivery_reservations"
                    " (order_id, drug_id, qty_units, created_at, created_by)"
                    " VALUES (?,?,?,?,?)", (order_id, did, qty, now, user or ""))
            db.conn.commit()
        except Exception:
            try:
                db.conn.rollback()
            except Exception:
                pass
            raise
    o = get_order(db, order_id) or {}
    if hasattr(db, "audit"):
        db.audit(user or "", "delivery_reserve",
                 "%s reserved %d units" % (o.get("order_no") or order_id,
                                           sum(merged.values())))
    return {"reserved": sum(merged.values()), "already": False}


def _close_reservations(db, order_id, reason, user):
    rows = _order_reservations(db, order_id)
    if not rows:
        return 0
    db.conn.execute(
        "UPDATE delivery_reservations SET released_at=?, release_reason=?"
        " WHERE order_id=? AND (released_at IS NULL OR released_at='')",
        (_now(), reason, order_id))
    db.conn.commit()
    if hasattr(db, "audit"):
        db.audit(user or "", "delivery_reserve_" + reason, str(order_id))
    return len(rows)


def release_order_reservations(db, order_id, reason="released", user=""):
    """الحجز بيتفك: مرتجع، إلغاء، أو تحرير تلقائي. الكمية بترجع متاحة."""
    return _close_reservations(db, order_id, reason or "released", user)


def consume_order_reservations(db, order_id, user=""):
    """الحجز بيتاكل مع الفاتورة — مش بيتضاف عليها."""
    return _close_reservations(db, order_id, "delivered", user)


def reconcile_reservations(db, drug_id, user=""):
    """بعد بيع من الكاشير: لو باع كمية محجوزة، الحجز بيتقصّر على المتاح.

    الفرق إن البضاعة خرجت فعلاً في فاتورة، فمينفعش تفضل محجوزة لطلبية
    تانية — وإلا الطلبية تفشل عند التسليم بسبب حجز مش حقيقي.
    """
    try:
        on_hand = _on_hand(db, drug_id)
        reserved = reserved_units(db, drug_id)
        excess = reserved - on_hand
        if excess <= 0:
            return 0
        rows = db.conn.execute(
            "SELECT id, qty_units FROM delivery_reservations WHERE drug_id=?"
            " AND (released_at IS NULL OR released_at='') ORDER BY id DESC",
            (drug_id,)).fetchall()
        freed = 0
        now = _now()
        for r in rows:
            if excess <= 0:
                break
            qty = int(r["qty_units"] or 0)
            take = min(qty, excess)
            if take >= qty:
                db.conn.execute(
                    "UPDATE delivery_reservations SET released_at=?,"
                    " release_reason='sold_at_counter' WHERE id=?", (now, r["id"]))
            else:
                db.conn.execute(
                    "UPDATE delivery_reservations SET qty_units=qty_units-? WHERE id=?",
                    (take, r["id"]))
            excess -= take
            freed += take
        db.conn.commit()
        if freed and hasattr(db, "audit"):
            db.audit(user or "", "delivery_reserve_overridden",
                     "drug %s — %d وحدة اتباعت من الكاشير فالحجز اتقصّر"
                     % (drug_id, freed))
        return freed
    except Exception:
        try:
            db.conn.rollback()
        except Exception:
            pass
        return 0


def auto_release_stale(db, user="system"):
    """تحرير تلقائي لأي حجز قعد أكتر من المدة المحددة (24 ساعة افتراضي)."""
    hours = reserve_hours(db)
    cutoff = (datetime.datetime.now() - datetime.timedelta(hours=hours)
              ).strftime("%Y-%m-%d %H:%M:%S")
    rows = db.conn.execute(
        "SELECT id, order_id FROM delivery_reservations"
        " WHERE (released_at IS NULL OR released_at='') AND created_at<>''"
        "   AND created_at < ?", (cutoff,)).fetchall()
    if not rows:
        return 0
    now = _now()
    orders = set()
    for r in rows:
        db.conn.execute(
            "UPDATE delivery_reservations SET released_at=?, release_reason='auto'"
            " WHERE id=?", (now, r["id"]))
        orders.add(r["order_id"])
    db.conn.commit()
    if hasattr(db, "audit"):
        for oid in orders:
            db.audit(user, "delivery_reserve_auto_release",
                     "order %s — تحرير تلقائي بعد %.0f ساعة" % (oid, hours))
    return len(rows)


# ------------------------------------------------------------ لصق الواتساب
import re as _re

_AR_DIGITS = str.maketrans("٠١٢٣٤٥٦٧٨٩", "0123456789")

_ADDRESS_WORDS = ("شارع", "عمارة", "عماره", "الدور", "دور", "شقة", "شقه",
                  "بجوار", "جوار", "أمام", "امام", "خلف", "ميدان",
                  "الحي", "منطقة", "منطقه", "برج", "فيلا", "الزقاق", "زقاق",
                  "المحطة", "محطة", "كوبري", "الكوبري", "تقاطع")

_QTY_WORDS = ("عدد", "كرتونة", "كرتونه", "علبة", "علبه", "شريط", "×", "x")


def _norm_ar(text):
    """توحيد بسيط: أرقام عربية → إنجليزية، وتشكيل وألف/ياء مختلفة."""
    t = (text or "").translate(_AR_DIGITS)
    t = t.replace("أ", "ا").replace("إ", "ا").replace("آ", "ا")
    t = t.replace("ى", "ي").replace("ة", "ه")
    t = _re.sub(r"[\u064B-\u0652]", "", t)      # تشكيل
    return t


def _tokens(line):
    return [w for w in _re.split(r"[\s,،.:;/\-\(\)\[\]]+", line) if len(w) >= 3]


def find_phone(text):
    t = _norm_ar(text)
    m = _re.search(r"(?:\+?20)?0?1[0125]\d{8}", t.replace(" ", "").replace("-", ""))
    if m:
        num = m.group(0)
        if num.startswith("+20"):
            num = "0" + num[3:]
        elif num.startswith("20") and len(num) == 12:
            num = "0" + num[2:]
        elif not num.startswith("0"):
            num = "0" + num
        return num
    m = _re.search(r"\b\d{8,11}\b", t)
    return m.group(0) if m else ""


def find_address(text):
    """آخر سطر فيه كلمة عنوان. مش تخمين: لو مفيش، بيرجع فاضي."""
    best = ""
    for line in (text or "").splitlines():
        low = _norm_ar(line)
        if any(w in low for w in _ADDRESS_WORDS):
            best = line.strip()
    # شيل كلمة «العنوان:» من الأول لو موجودة — العنوان نفسه بس
    best = _re.sub(r"^\s*(?:ال)?عنوان\s*[:\-]\s*", "", best)
    return best


def _qty_of(line):
    t = _norm_ar(line)
    m = _re.match(r"\s*(\d{1,3})\s*[×xX*]?\s+", t)
    if m:
        return max(1, int(m.group(1)))
    m = _re.search(r"[×xX*]\s*(\d{1,3})", t)
    if m:
        return max(1, int(m.group(1)))
    m = _re.search(r"(?:عدد|كرتونه|كرتونة|علبه|علبة)\s*(\d{1,3})", t)
    if m:
        return max(1, int(m.group(1)))
    return 1


def _NORM_COL(col):
    """تعبير SQL بيوحّد الألف/الياء/التاء المربوطة جوه العمود نفسه."""
    out = col
    for a, b in (("أ", "ا"), ("إ", "ا"), ("آ", "ا"), ("ى", "ي"), ("ة", "ه")):
        out = "REPLACE(%s,'%s','%s')" % (out, a, b)
    return out


def _match_drug(db, line, limit=4):
    """بيدور على الدوا بالاسم التجاري أو العلمي. بيرجع أحسن اقتراحات مش قرار."""
    toks = _tokens(_norm_ar(line))
    if not toks:
        return []
    seen = {}
    for tok in toks[:4]:
        pat = "%" + tok + "%"
        # بنوحّد الحروف جوه SQL كمان، عشان «أوجمنتين» في المخزن تتطابق
        # مع «اوجمنتين» اللي بتتكتب في رسالة الواتساب.
        rows = db.conn.execute(
            "SELECT id, trade_ar, trade_en, scientific, sell_price FROM drugs"
            " WHERE (" + _NORM_COL("trade_ar") + " LIKE ?"
            "    OR " + _NORM_COL("trade_en") + " LIKE ?"
            "    OR " + _NORM_COL("scientific") + " LIKE ?)"
            "   AND COALESCE(active,1)=1 LIMIT 12",
            (pat, pat, pat)).fetchall()
        for r in rows:
            name = (r["trade_ar"] or r["trade_en"] or "")
            score = 0
            if _norm_ar(name).strip() == _norm_ar(line).strip():
                score += 5
            if tok in _norm_ar(name):
                score += 2
            score += 1.0 / (1 + len(name))
            key = r["id"]
            if key not in seen or seen[key]["score"] < score:
                seen[key] = {
                    "drug_id": r["id"], "name": name,
                    "price": float(r["sell_price"] or 0), "score": score,
                }
    out = sorted(seen.values(), key=lambda d: -d["score"])[:limit]
    return out


def parse_whatsapp(text, db):
    """بيقرا رسالة واتساب ويطلع اقتراحات — مش بيضيف حاجة لوحده.

    بيرجع dict فيه: phone, address, items (كل واحد فيه السطر الأصلي والاقتراحات
    والكمية)، unmatched (سطور مفيهاش اقتراح)، و raw.
    الصيدلي هو اللي بيأكد كل سطر قبل ما يدخل الطلبية.
    """
    text = text or ""
    items, unmatched = [], []
    skip_words = _ADDRESS_WORDS + ("الطلب", "طلبية", "طلبيه", "الاسم", "اسم",
                                   "تليفون", "موبايل", "شكرا", "شكراً", "لو سمحت")
    for raw_line in text.splitlines():
        line = raw_line.strip(" -•\t")
        if not line or len(line) < 3:
            continue
        low = _norm_ar(line)
        if _re.search(r"(?:\+?20)?0?1[0125]\d{8}", low.replace(" ", "").replace("-", "")):
            continue
        if any(w in low for w in _ADDRESS_WORDS):
            continue
        if any(low.startswith(w) for w in ("الاسم", "اسم", "تليفون", "موبايل")):
            continue
        cands = _match_drug(db, line)
        qty = _qty_of(line)
        if cands:
            items.append({"raw": raw_line.strip(), "qty": qty, "suggestions": cands})
        else:
            unmatched.append(raw_line.strip())
    return {
        "phone": find_phone(text),
        "address": find_address(text),
        "items": items,
        "unmatched": unmatched,
        "raw": text,
    }


# ------------------------------------------------------------ التسليم والمرتجع
def _items_spec(db, order_id):
    """بتحوّل أصناف الطلبية لصيغة دوال البيع القديمة بالظبط.

    أي صنف مش مربوط بدوا في المخزن بيوقف التسليم — مفيش بيع بالاسم بس.
    """
    spec = []
    for it in order_items(db, order_id):
        if not it.get("drug_id"):
            raise ValueError("فيه صنف في الطلبية مش مربوط بدوا في المخزن — "
                             "عدّل الطلبية الأول (اسم: %s)" % (it.get("free_text") or "؟"))
        unit = (it.get("pack_level") or "box").strip() or "box"
        qty = float(it.get("qty_display") or 0)
        if qty <= 0:
            qty = float(it.get("qty_units") or 0)
        if qty <= 0:
            raise ValueError("فيه صنف بكمية صفر")
        # v6.99: الطلبية بتتحاسب بسعرها هي، مش بسعر الرف النهارده.
        # السعر والخصم اتسجلوا وقت الطلبية (اللي العميل اتقاله والسواق
        # بيحصّل عليه)، فبنمرّرهم للفاتورة. تغيير سعر الرف بعد كده
        # مايلزمش يغيّر فاتورة عميل ولا يخلّي درج الشيفت ناقص.
        # لو الطلبية القديمة مفيهاش سعر مسجّل، بنسيب الدالة تاخد سعر
        # الكتالوج — التسليم مايقفش عشان خانة ناقصة.
        spec_item = {"drug_id": it["drug_id"], "unit": unit, "qty": qty}
        try:
            up = float(it.get("unit_price") or 0)
        except (TypeError, ValueError):
            up = 0.0
        qty_disp = float(it.get("qty_display") or 0)
        if up > 0 and qty_disp > 0:
            spec_item["unit_price"] = up
            try:
                lt = float(it.get("line_total") or 0)
            except (TypeError, ValueError):
                lt = up * qty_disp
            gross = round(up * qty_disp, 2)
            disc = round(gross - lt, 2)
            if 0 < disc <= gross:
                spec_item["discount"] = disc
        spec.append(spec_item)
    if not spec:
        raise ValueError("الطلبية فاضية")
    return spec


def _begin_immediate(db):
    """v7.10: خد قفل الكتابة قبل أي قراءة، عشان جهازين مايقراوش نفس الحالة.

    لو الاتصال أصلاً جوه معاملة (نداء قديم أو اختبار) بنكمّل عادي — القفل
    موجود بالفعل."""
    try:
        db.conn.execute("BEGIN IMMEDIATE")
        return True
    except sqlite3.OperationalError:
        return False


def _existing_delivery(db, order):
    """الطلبية اتسلّمت خلاص: نرجّع نفس الفاتورة بدل ما نعمل واحدة تانية."""
    sale_id = order.get("sale_id")
    invoice_no, total = "", 0.0
    try:
        row = db.conn.execute(
            "SELECT invoice_no, total FROM sales WHERE id=?", (int(sale_id),)).fetchone()
        if row:
            invoice_no, total = row[0], float(row[1] or 0)
    except Exception:
        pass
    # لو النصبة اتكتبت والفاتورة موجودة بس الحالة فضلت «جاري التسليم»
    # (البرنامج اتقفل في النص)، بنكمّل التسجيل هنا.
    if order.get("status") != "delivered":
        try:
            db.conn.execute(
                "UPDATE delivery_orders SET status='delivered',"
                " delivered_at=COALESCE(delivered_at, ?) WHERE id=?",
                (_now(), order["id"]))
            db.conn.commit()
        except Exception:
            pass
    return {"sale_id": sale_id, "invoice_no": invoice_no, "total": total,
            "already": True}


DELIVER_WAIT_SECONDS = 5.0      # v7.39: بنستنى الجهاز التاني يخلّص
DELIVER_POLL_SECONDS = 0.15


def _wait_for_other_device(db, order_id, seconds=None):
    """جهاز تاني بيسجل نفس الطلبية دلوقتي — بنستنى نتيجته.

    v7.39: التسليم بيمر بلحظة تكون الطلبية فيها «جاري التسليم» ولسه ملهاش
    فاتورة (جوه create_sale_from_items فيه commit في النص، فالحالة دي
    بتتشوف من جهاز تاني). قبل كده الجهاز التاني كان بيرمي خطأ
    «الطلبية دي مش مع سواق (حالتها: جاري التسليم)» — رسالة مش مفهومة
    لكاشير واقف قدام عميل. دلوقتي بنستنى لحد ما الفاتورة تتسجل، ونرجّع
    نفس الفاتورة بدل الخطأ.
    """
    end = time.time() + (DELIVER_WAIT_SECONDS if seconds is None else float(seconds))
    o = get_order(db, order_id) or {}
    while time.time() < end:
        if o.get("sale_id"):
            return o
        if o.get("status") != "delivering":
            return o
        time.sleep(DELIVER_POLL_SECONDS)
        o = get_order(db, order_id) or {}
    return o


class _DeliveringElsewhere(Exception):
    """جهاز تاني بيسجل نفس الطلبية دلوقتي (الحالة «جاري التسليم»).

    مش خطأ للمستخدم — علامة داخلية إننا نطلع من قفل الكتابة ونستنى
    بره لحد ما الفاتورة تتسجل، وبعدها نرجّع نفس الفاتورة."""


DELIVER_OTHER_DEVICE_TEXT = ("الطلبية دي بيتسجل تسليمها من جهاز تاني دلوقتي — "
                             "استنى لحظة واضغط «تم التسليم» تاني")


def deliver_order(db, order_id, user, shift_id=None, wait_seconds=None):
    """تسليم الطلبية — والجهاز التاني بيستنى بدل ما ياخد خطأ (v7.39).

    لو لقينا الطلبية «جاري التسليم» (جهاز تاني بيسجلها) بنطلع من القفل
    فوراً، بنستنى بره القفل (عشان التاني يقدر يخلّص ويكتب فاتورته)، وبعدها
    بنرجّع نفس الفاتورة. لو محدش خلّص في الوقت المحدد، المستخدم بياخد
    رسالة مفهومة — مش استثناء غامض ولا فاتورة تانية.
    """
    try:
        return _deliver_order_once(db, order_id, user, shift_id, wait_seconds)
    except _DeliveringElsewhere:
        fresh = _wait_for_other_device(db, order_id, wait_seconds)
        if fresh.get("sale_id"):
            res = _existing_delivery(db, fresh)
            if hasattr(db, "audit"):
                db.audit(user or "", "delivery_delivered_twice",
                         "%s — رجّع الفاتورة %s (جهاز تاني كان بيسجلها)"
                         % (fresh.get("order_no"), res["invoice_no"]))
            return res
        raise ValueError(DELIVER_OTHER_DEVICE_TEXT)


def _deliver_order_once(db, order_id, user, shift_id=None, wait_seconds=None):
    """تسليم الطلبية = فاتورة بيع حقيقية.

    مبنعملش حساب تاني: بننادي نفس دالة البيع اللي الكاشير بيستخدمها
    (create_sale_from_items)، فالفيفو والخصم والربح وكاش الوردية
    كلهم من نفس المكان. لو البيع فشل، الطلبية مبتتغيرش.

    v7.10 — تسليم واحد بس: جهازين (لابتوب + موبايل على نفس الشبكة) لو
    سلّموا نفس الطلبية في نفس اللحظة كانوا بيعملوا فاتورتين: مخزون ناقص
    مرتين وكاش زيادة مرتين. دلوقتي:
      1. بناخد قفل الكتابة الأول (BEGIN IMMEDIATE) فالتاني يستنى.
      2. بنعلّم الطلبية «جاري التسليم» بشرط إنها لسه «مع السواق» وملّهاش
         فاتورة — الشرط ده هو اللي بيمنع التكرار، مش فحص في بايثون.
      3. الفاتورة بتتسجل على نفس الاتصال، فأول commit بيحفظ الاتنين مع بعض.
      4. اللي بيوصل متأخر بيلاقي sale_id موجود فيرجّع نفس الفاتورة.
    """
    # v7.39: قبل ما ناخد قفل الكتابة، لو جهاز تاني بيسجلها دلوقتي بنستنى
    # (والقفل مش في إيدينا، فالتاني يقدر يخلّص ويكتب فاتورته).
    _pre = get_order(db, order_id) or {}
    if _pre.get("status") == "delivering" and not _pre.get("sale_id"):
        _pre = _wait_for_other_device(db, order_id, wait_seconds)
        if _pre.get("sale_id"):
            res = _existing_delivery(db, _pre)
            if hasattr(db, "audit"):
                db.audit(user or "", "delivery_delivered_twice",
                         "%s — رجّع الفاتورة %s" % (_pre.get("order_no"), res["invoice_no"]))
            return res
    _begin_immediate(db)
    try:
        o = get_order(db, order_id)
        if not o:
            raise ValueError("الطلبية مش موجودة")
        if o.get("sale_id"):
            res = _existing_delivery(db, o)
            if hasattr(db, "audit"):
                db.audit(user or "", "delivery_delivered_twice",
                         "%s — رجّع الفاتورة %s" % (o["order_no"], res["invoice_no"]))
            return res
        if o["status"] != "out":
            if o["status"] == "delivering":
                # v7.39: جهاز تاني بيسجلها — بنطلع من القفل ونستنى بره
                raise _DeliveringElsewhere(order_id)
            raise ValueError("الطلبية دي مش مع سواق (حالتها: %s)"
                             % AR_STATUS.get(o["status"], o["status"]))
        claimed = db.conn.execute(
            "UPDATE delivery_orders SET status='delivering'"
            " WHERE id=? AND status='out' AND (sale_id IS NULL OR sale_id='')",
            (order_id,))
        if claimed.rowcount != 1:
            # جهاز تاني سبقنا في نفس اللحظة
            db.conn.rollback()
            fresh = get_order(db, order_id)
            if fresh and fresh.get("sale_id"):
                return _existing_delivery(db, fresh)
            # v7.39: سابها «جاري التسليم» وبيخلّص دلوقتي — بنستنى الفاتورة
            if fresh and fresh.get("status") == "delivering":
                fresh = _wait_for_other_device(db, order_id, wait_seconds)
                if fresh.get("sale_id"):
                    return _existing_delivery(db, fresh)
                raise _DeliveringElsewhere(order_id)
            raise ValueError("الطلبية بتتسجل من جهاز تاني دلوقتي — أعد المحاولة")
        spec = _items_spec(db, order_id)
        # ملاحظة: طرق الدفع في شاشة الطلبية «كاش عند التسليم» بس، فالاتنين
        # كاش. لو اتضافت طريقة تانية (فيزا/تحويل) لازم السطر ده يتغيّر قبلها،
        # وإلا الفاتورة هتتسجل كاش وهي مش كاش.
        # v7.01: «مدفوع مقدماً» بقت طريقة دفع حقيقية (prepaid) مش كاش — الفلوس
        # اتقبضت قبل التسليم فمش بتلمس درج الشيفت، وكانت بتتسجل كاش فالدرج
        # يطلع ناقص بقيمة الطلبية. ورسوم التوصيل بتتسجل على الفاتورة بند باسمه،
        # فإجمالي الفاتورة = اللي العميل دفعه بالقرش = اللي السواق بيحصّله.
        method = "prepaid" if (o.get("payment_mode") or "cod") == "prepaid" else "cash"
        fee = float(o.get("delivery_fee") or 0)
        sale_id, invoice_no, total, change = db.create_sale_from_items(
            user, spec, payment_method=method, shift_id=shift_id,
            source="delivery", delivery_fee=fee)
        # v6.99: total بتاع الطلبية مابيتغيّرش — ده رقم العرض اللي العميل
        # وافق عليه واللي السواق حصّل عليه. الفاتورة بقت بتتطابق معاه.
        db.conn.execute(
            "UPDATE delivery_orders SET status='delivered', delivered_at=?,"
            " sale_id=?, deliver_shift_id=? WHERE id=?",
            (_now(), sale_id, shift_id, order_id))
        db.conn.commit()
    except Exception:
        try:
            db.conn.rollback()
        except Exception:
            pass
        raise
    # v6.75: الحجز بيتاكل هنا — البيع نفسه هو اللي حرّك المخزون مرة واحدة،
    # فلو سيبنا الحجز مفتوح كان هيتحسب مرتين.
    consume_order_reservations(db, order_id, user)
    if hasattr(db, "audit"):
        db.audit(user or "", "delivery_delivered",
                 "%s -> %s total=%.2f" % (o["order_no"], invoice_no, float(total)))
    return {"sale_id": sale_id, "invoice_no": invoice_no, "total": float(total)}


def refuse_order(db, order_id, user, shift_id=None, reason=""):
    """مرتجع الطلبية.

    • طلبية اتسلّمت (ليها فاتورة): بترجع بنفس دالة المرتجع القديمة
      (return_sale) — بترجّع البضاعة للمخزون والفلوس مع بعض.
    • طلبية لسه مع السواق: مفيش فاتورة أصلاً، فمفيش بيع ومفيش مخزون
      اتحرك — بنسجل الحالة والسبب بس.
    """
    o = get_order(db, order_id)
    if not o:
        raise ValueError("الطلبية مش موجودة")
    if o["status"] in ("refused", "cancelled"):
        raise ValueError("الطلبية دي متسجلة مرتجع خلاص")
    if o.get("sale_id"):
        # v7.11: الفلوس الأول — return_sale نفسه بقى بيفتح قفل شرطي على
        # الفاتورة (UPDATE ... WHERE status='completed')، فجهازين لو
        # داسوا مرتجع في نفس اللحظة واحد بس بيرجع الفاتورة والتاني بياخد
        # جملة عادية. بعد كده بنسجل حالة الطلبية.
        try:
            db.return_sale(int(o["sale_id"]), user or "",
                           return_shift_id=shift_id,
                           refund_method="cash", reason=reason or "مرتجع دليفري")
        except ValueError:
            raise ValueError("الفاتورة دي اترجعت خلاص من جهاز تاني — مش هتترجع مرتين")
        note = "اترجعت الفاتورة %s" % o["sale_id"]
        cur = db.conn.execute(
            "UPDATE delivery_orders SET status='refused'"
            " WHERE id=? AND status NOT IN ('refused','cancelled')", (order_id,))
        db.conn.commit()
        if cur.rowcount != 1:
            note += " (حالة الطلبية كانت اتغيرت من جهاز تاني)"
    else:
        # v7.11: القفل الأول وبعدين الاسترداد — جهازين على نفس الطلبية
        # ميعملوش إيصال استرداد مرتين.
        cur = db.conn.execute(
            "UPDATE delivery_orders SET status='refused'"
            " WHERE id=? AND status NOT IN ('refused','cancelled')", (order_id,))
        if cur.rowcount != 1:
            try:
                db.conn.rollback()
            except Exception:
                pass
            raise ValueError("الطلبية دي متسجلة مرتجع خلاص")
        db.conn.commit()
        note = "مفيش فاتورة — البضاعة رجعت من غير حركة مخزون"
        # v7.3: لو الطلبية كانت مدفوعة مقدماً والفلوس اتقبضت خلاص،
        # المرتجع بيكتب إيصال استرداد في وردية الإلغاء — الدرج بينقص
        # بقيمتها لأن الفلوس دي كانت دخلت الدرج وقت الحجز.
        try:
            refund_prepaid_receipt(db, order_id, user, shift_id,
                                   reason=reason or "مرتجع دليفري")
        except Exception:
            pass
    release_order_reservations(db, order_id, "refused", user)
    if hasattr(db, "audit"):
        db.audit(user or "", "delivery_refused",
                 "%s — %s — %s" % (o["order_no"], note, reason or ""))
    return {"order_no": o["order_no"], "note": note}


# ------------------------------------------------------------ تسوية السواق
def _settlement_row(db, driver_id, shift_id):
    return db.conn.execute(
        "SELECT * FROM delivery_cash WHERE driver_id=? AND shift_id=?"
        " ORDER BY id DESC LIMIT 1", (driver_id, shift_id)).fetchone()


def cash_due_for_driver_shift(db, driver_id, shift_id):
    """اللي المفروض يكون مع السواق دلوقتي.

    v6.74: بتجمع كل الطلبات المتسلّمة كاش اللي لسه **متسوّتش** للسواق ده،
    مش بس طلبات الوردية الحالية. السبب: طلبية اتسلمت في وردية اتقفلت
    كانت بتضيع من التسوية والفلوس تفضل معلقة. اللي اتسوى خلاص مش
    بيتحسب تاني (settled_cash_id)، وصف التسوية نفسه لو موجود بيتعاد
    حساب المفروض عليه من غير ما يتكرر.
    """
    row = _settlement_row(db, driver_id, shift_id)
    row_id = int(row["id"]) if row else -1
    q = ("SELECT COALESCE(SUM(total),0) AS s, COUNT(*) AS n,"
         " COALESCE(SUM(CASE WHEN COALESCE(deliver_shift_id, shift_id)<>?"
         "               THEN total ELSE 0 END),0) AS carried_cash,"
         " COALESCE(SUM(CASE WHEN COALESCE(deliver_shift_id, shift_id)<>?"
         "               THEN 1 ELSE 0 END),0) AS carried_orders"
         " FROM delivery_orders"
         " WHERE driver_id=? AND status='delivered' AND payment_mode='cod'"
         "   AND (settled_cash_id IS NULL OR settled_cash_id=?)")
    r = db.conn.execute(q, (shift_id, shift_id, driver_id, row_id)).fetchone()
    return {"cash": float(r["s"] or 0), "orders": int(r["n"] or 0),
            "carried_cash": float(r["carried_cash"] or 0),
            "carried_orders": int(r["carried_orders"] or 0),
            "settlement_id": int(row["id"]) if row else None}


def unsettled_orders(db, driver_id=None):
    """الطلبات المتسلّمة كاش اللي لسه متسوّتش — للعرض وللمراجعة."""
    q = ("SELECT id, order_no, date, driver_id, total, deliver_shift_id, delivered_at"
         " FROM delivery_orders WHERE status='delivered' AND payment_mode='cod'"
         "   AND settled_cash_id IS NULL")
    args = []
    if driver_id is not None:
        q += " AND driver_id=?"
        args.append(driver_id)
    q += " ORDER BY id"
    return [dict(r) for r in db.conn.execute(q, args).fetchall()]


def settle_driver(db, driver_id, shift_id, counted_cash, user, note=""):
    """تسوية كاش السواق آخر الشيفت.

    الفرق بيتسجل — مش بيتشطب ولا بيتظبط لوحده. لو مش صفر، بيتسجل
    بردو في audit_log عشان يبان في المراجعة.

    v6.74: تسوية واحدة لكل سواق في الوردية. لو اتحفظت تاني بتتعدّل
    نفس الصف (مش صف جديد) عشان «المفروض» ميتحسبش مرتين. والطلبات
    اللي اتسوت بتتعلم بـ settled_cash_id، فمش بترجع في تسوية تانية.
    """
    d = get_driver(db, driver_id)
    if not d:
        raise ValueError("السواق مش موجود")
    if not shift_id:
        raise ValueError("اختار الوردية الأول")
    due = cash_due_for_driver_shift(db, driver_id, shift_id)
    float_amt = float(d.get("cash_float") or 0)
    expected = due["cash"] + float_amt
    try:
        counted = float(counted_cash)
    except (TypeError, ValueError):
        raise ValueError("المبلغ المستلم غير صالح")
    if counted < 0:
        raise ValueError("المبلغ المستلم مينفعش يكون سالب")
    diff = round(counted - expected, 2)
    existing = due.get("settlement_id")
    if existing:
        db.conn.execute(
            """UPDATE delivery_cash SET collected_cash=?, float_returned=?,
                      counted_cash=?, difference=?, counted_by=?, counted_at=?,
                      note=?
               WHERE id=?""",
            (due["cash"], float_amt, counted, diff, user or "", _now(),
             note or "", int(existing)))
        cash_id = int(existing)
    else:
        cur = db.conn.execute(
            """INSERT INTO delivery_cash
               (driver_id, shift_id, collected_cash, float_returned, counted_cash,
                difference, counted_by, counted_at, note)
               VALUES (?,?,?,?,?,?,?,?,?)""",
            (driver_id, shift_id, due["cash"], float_amt, counted, diff,
             user or "", _now(), note or ""))
        cash_id = cur.lastrowid
    db.conn.commit()
    # تعليم الطلبات اللي اتسوت في التسوية دي (اللي كانت مفتوحة + اللي عليها بالفعل)
    db.conn.execute(
        "UPDATE delivery_orders SET settled_cash_id=?, settled_at=?"
        " WHERE driver_id=? AND status='delivered' AND payment_mode='cod'"
        "   AND (settled_cash_id IS NULL OR settled_cash_id=?)",
        (cash_id, _now(), driver_id, cash_id))
    db.conn.commit()
    if hasattr(db, "audit"):
        db.audit(user or "", "delivery_settle_updated" if existing else "delivery_settle",
                 "%s shift=%s due=%.2f counted=%.2f diff=%.2f"
                 % (display_name(d), shift_id, expected, counted, diff))
    return {"id": cash_id, "due": due["cash"], "orders": due["orders"],
            "carried_cash": due.get("carried_cash", 0.0),
            "carried_orders": due.get("carried_orders", 0),
            "float": float_amt, "expected": round(expected, 2),
            "counted": round(counted, 2), "difference": diff,
            "updated": bool(existing)}


def settlements_for_shift(db, shift_id):
    rows = db.conn.execute(
        "SELECT * FROM delivery_cash WHERE shift_id=? ORDER BY id DESC",
        (shift_id,)).fetchall()
    return [dict(r) for r in rows]


# ------------------------------------------------- العرض والقبول (v7.38)
# الطلبية اللي الصيدلي بيدخلها بقت توصل لموبايل السواق على صفحة /driver،
# وهو اللي بيقبلها. مفيش إنترنت ومفيش خدمة إشعارات: الموبايل بيسأل سيرفر
# الصيدلية نفسه كل ٤ ثواني على شبكة الهوت سبوت. القبول بيتسجل في
# delivery_offers وسطر في سجل النشاط، والكاش لسه بيتحسب وقت التسليم.
K_DISPATCH = "delivery_dispatch"        # broadcast | assign
DISPATCH_BROADCAST = "broadcast"
DISPATCH_ASSIGN = "assign"
DISPATCH_MODES = (DISPATCH_BROADCAST, DISPATCH_ASSIGN)
AR_DISPATCH = {
    DISPATCH_BROADCAST: "كل السواقين الشغالين يشوفوا الطلبية، وأول واحد يقبلها بياخدها",
    DISPATCH_ASSIGN: "الصيدلي بيسند الطلبية لسواق واحد، وهو بس اللي يشوفها",
}
OFFER_OPEN_STATUSES = ("new", "preparing", "ready")


def dispatch_mode(db):
    """طريقة التوزيع للصيدلية دي. الافتراضي: الكل يشوف وأول واحد يقبل."""
    try:
        m = str(db.get_setting(K_DISPATCH, DISPATCH_BROADCAST) or "").strip()
    except Exception:
        m = DISPATCH_BROADCAST
    return m if m in DISPATCH_MODES else DISPATCH_BROADCAST


def set_dispatch_mode(db, mode, user=""):
    mode = str(mode or "").strip()
    if mode not in DISPATCH_MODES:
        raise ValueError("طريقة التوزيع غير معروفة")
    old = dispatch_mode(db)
    db.set_setting(K_DISPATCH, mode)
    if old != mode:
        try:
            db.audit(user or "", "delivery_dispatch_mode", "%s -> %s" % (old, mode))
        except Exception:
            pass
    return mode


def _offer_ids(db, driver_id, action):
    try:
        rows = db.conn.execute(
            "SELECT order_id FROM delivery_offers WHERE driver_id=? AND action=?",
            (driver_id, action)).fetchall()
    except Exception:
        return set()
    return {int(r[0]) for r in rows if r[0] is not None}


def pending_offers(db, driver_id, limit=40):
    """الطلبات اللي السواق ده يقدر يقبلها دلوقتي — الأقدم الأول.

    broadcast: أي طلبية لسه من غير سواق. assign: الطلبات المسندة له بس.
    اللي رفضها أو قبلها مش بترجع له تاني.

    v7.40: وكمان لازم السواق يكون في شيفت مفتوح، والطلبيه تكون من فرعه —
    عشان طلبية فرع تاني (بعنوان العميل وتليفونه وأدويته) ما توصلش لسواق
    مش بتاعها. الحساب الموقوف مش بياخد طلبات زي الأول.
    """
    if not driver_id:
        return []
    drv = get_driver(db, driver_id)
    if not drv or not int(drv.get("active") or 0):
        return []
    if not on_shift(db, driver_id):
        return []
    try:
        if dispatch_mode(db) == DISPATCH_ASSIGN:
            rows = db.conn.execute(
                "SELECT * FROM delivery_orders WHERE driver_id=?"
                " AND status IN ('new','preparing','ready') ORDER BY id ASC LIMIT ?",
                (driver_id, int(limit))).fetchall()
        else:
            rows = db.conn.execute(
                "SELECT * FROM delivery_orders WHERE (driver_id IS NULL OR driver_id=?)"
                " AND status IN ('new','preparing','ready') ORDER BY id ASC LIMIT ?",
                (driver_id, int(limit))).fetchall()
    except Exception:
        return []
    done = _offer_ids(db, driver_id, "accepted") | _offer_ids(db, driver_id, "declined")
    out = []
    for r in rows:
        d = dict(r)
        if int(d["id"]) in done:
            continue
        if not same_branch(db, drv.get("branch_id"), d.get("branch_id")):
            continue
        out.append(d)
    return out


def my_open_orders(db, driver_id, limit=40):
    """الطلبات اللي مع السواق أو مستنية ياخدها — لصفحته."""
    if not driver_id:
        return []
    try:
        rows = db.conn.execute(
            "SELECT * FROM delivery_orders WHERE driver_id=?"
            " AND status IN ('new','preparing','ready','out') ORDER BY id ASC LIMIT ?",
            (driver_id, int(limit))).fetchall()
    except Exception:
        return []
    return [dict(r) for r in rows]


def accept_order(db, order_id, driver_id, user="", ip=""):
    """السواق بيقبل الطلبية من موبايله. أول واحد بس بيكسب.

    التحديث شرطي (driver_id فاضي أو بتاعه هو) فسواقين على نفس الطلبية في
    نفس اللحظة: واحد بس بيتسجل، والتاني بياخد جملة مفهومة بدل ما يفتكر
    إنه شايل طلبية مش بتاعته. الحالة مبتتغيرش هنا — التحضير والاستلام
    زي ما هما، والكاش بيتحسب وقت التسليم بس.
    """
    o = get_order(db, order_id)
    if not o:
        raise ValueError("الطلبية مش موجودة")
    if o["status"] not in OFFER_OPEN_STATUSES:
        raise ValueError("الطلبية دي مش متاحة للقبول (حالتها: %s)"
                         % AR_STATUS.get(o["status"], o["status"]))
    if o.get("driver_id") and int(o["driver_id"]) != int(driver_id):
        other = get_driver(db, o["driver_id"]) or {}
        raise ValueError("الطلبية دي خدها %s قبلك" % (display_name(other) or "سواق تاني"))
    # v7.40: نفس شرط العرض بالظبط — من غير كده سواق على فرع تاني يقدر
    # يقبل طلبية مش بتاعته لو رقمها وصله، أو سواق مش في شيفت يقبل.
    _drv = get_driver(db, driver_id)
    if not _drv:
        raise ValueError("السواق مش موجود")
    if not on_shift(db, driver_id):
        raise ValueError("مش في شيفت — ابدأ الشيفت من صفحتك الأول")
    if not same_branch(db, _drv.get("branch_id"), o.get("branch_id")):
        raise ValueError("الطلبية دي لفرع تاني — مش بتتقدم لك")
    try:
        cur = db.conn.execute(
            "UPDATE delivery_orders SET driver_id=?, accepted_at=?"
            " WHERE id=? AND (driver_id IS NULL OR driver_id=?)"
            " AND status IN ('new','preparing','ready')",
            (driver_id, _now(), order_id, driver_id))
        if cur.rowcount != 1:
            try:
                db.conn.rollback()
            except Exception:
                pass
            fresh = get_order(db, order_id) or {}
            other = get_driver(db, fresh.get("driver_id") or 0) or {}
            raise ValueError("الطلبية دي خدها %s قبلك"
                             % (display_name(other) or "سواق تاني"))
        db.conn.execute(
            "INSERT OR IGNORE INTO delivery_offers (order_id, driver_id, action, ip, created_at)"
            " VALUES (?,?,'accepted',?,?)", (order_id, driver_id, ip or "", _now()))
        db.conn.commit()
    except Exception:
        try:
            db.conn.rollback()
        except Exception:
            pass
        raise
    try:
        db.audit(user or "", "delivery_order_accepted",
                 "%s -> driver %s" % (o.get("order_no") or order_id, driver_id))
    except Exception:
        pass
    return get_order(db, order_id)


def decline_order(db, order_id, driver_id, user="", ip=""):
    """السواق رفض الطلبية — بتتشال من قايمته، وباقي السواقين لسه بيشوفوها."""
    o = get_order(db, order_id)
    if not o:
        raise ValueError("الطلبية مش موجودة")
    if o.get("driver_id") and int(o["driver_id"]) != int(driver_id):
        return False
    db.conn.execute(
        "INSERT OR IGNORE INTO delivery_offers (order_id, driver_id, action, ip, created_at)"
        " VALUES (?,?,'declined',?,?)", (order_id, driver_id, ip or "", _now()))
    db.conn.commit()
    try:
        db.audit(user or "", "delivery_order_declined",
                 "%s <- driver %s" % (o.get("order_no") or order_id, driver_id))
    except Exception:
        pass
    return True


# v7.38: بعد كام دقيقة من غير قبول، الصيدلي لازم يشوف إن الطلبية واقفة.
UNACCEPTED_WARN_MIN = 3


def minutes_since(iso_text):
    """كام دقيقة عدّت من وقت مكتوب ISO (سالب = 0، نص غلط = 0)."""
    try:
        from datetime import datetime as _dt
        t = _dt.fromisoformat(str(iso_text or "").strip()[:19])
        return max(0, int((_dt.now() - t).total_seconds() // 60))
    except Exception:
        return 0


def unaccepted_summary(db, warn_minutes=None):
    """كام طلبية مفتوحة لسه من غير سواق، وأقدمها بقالها قد إيه.

    اللي بيظهر على شاشة الصيدلية: العدد + عمر أقدم طلبية + كام واحدة عدّت
    حد التحذير. مفيش أي إجراء تلقائي — الصيدلي هو اللي بيكلم السواقين.
    """
    warn = int(UNACCEPTED_WARN_MIN if warn_minutes is None else warn_minutes)
    try:
        rows = db.conn.execute(
            "SELECT entered_at, created_at, branch_id FROM delivery_orders"
            " WHERE driver_id IS NULL AND status IN ('new','preparing','ready')").fetchall()
    except Exception:
        return {"count": 0, "oldest_min": 0, "late": 0, "warn_min": warn,
                "no_branch": 0}
    ages = [minutes_since((r["entered_at"] or r["created_at"] or "")) for r in rows]
    # v7.40: طلبية من غير فرع في صيدلية متعددة الفروع مش بتوصل لحد — الصيدلي
    # لازم يشوفها بدل ما تفضل واقفة من غير سبب ظاهر.
    multi = len(_active_branch_ids(db)) > 1
    no_branch = sum(1 for r in rows if multi and r["branch_id"] is None)
    return {"count": len(ages), "oldest_min": max(ages) if ages else 0,
            "late": sum(1 for m in ages if m >= warn), "warn_min": warn,
            "no_branch": no_branch}


def unaccepted_count(db):
    """كام طلبية مفتوحة لسه من غير سواق — للعرض على شاشة الصيدلية."""
    try:
        row = db.conn.execute(
            "SELECT COUNT(*) FROM delivery_orders WHERE driver_id IS NULL"
            " AND status IN ('new','preparing','ready')").fetchone()
    except Exception:
        return 0
    return int(row[0] or 0) if row else 0


def accepted_label(db, order):
    """نص جاهز لشاشة الصيدلية: مين قبل الطلبية وامتى."""
    if not order:
        return ""
    did = order.get("driver_id")
    if not did:
        return ""
    d = get_driver(db, did) or {}
    name = display_name(d) or ("سواق #%s" % did)
    at = str(order.get("accepted_at") or "").strip()
    if at:
        return "%s · %s" % (name, at[11:16] if len(at) >= 16 else at)
    return name

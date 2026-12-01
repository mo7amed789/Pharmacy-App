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
import random
import sqlite3

K_ENABLED = "delivery_enabled"
K_FEE = "delivery_fee_default"
K_REQUIRE_PHONE = "delivery_require_phone"
K_REQUIRE_ADDRESS = "delivery_require_address"
K_SLIP = "delivery_slip"          # 80mm | a4

STATUSES = ("new", "preparing", "ready", "out", "delivered", "refused", "cancelled")

AR_STATUS = {
    "new": "جديد",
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
def _clean_code(code):
    code = "".join(ch for ch in str(code or "") if ch.isdigit())
    return code[:6]


def code_taken(db, code, exclude_id=None):
    row = db.conn.execute(
        "SELECT id FROM delivery_drivers WHERE code=? AND id<>?",
        (code, exclude_id or -1)).fetchone()
    return row is not None


def gen_code(db, digits=4):
    """كود رقمي مش مستخدم. مش تخمين عشوائي أعمى — بنعيد لحد ما نلاقي فاضي."""
    for _ in range(200):
        code = "".join(random.choice("0123456789") for _ in range(digits))
        if not code_taken(db, code):
            return code
    raise RuntimeError("مش قادر أولّد كود فاضي — عدد السواقين كبير على %d أرقام" % digits)


def add_driver(db, full_name, alias="", phone="", cash_float=0.0,
               code=None, user="", notes=""):
    full_name = (full_name or "").strip()
    if not full_name:
        raise ValueError("اسم السواق مطلوب")
    code = _clean_code(code) if code else gen_code(db)
    if not code:
        raise ValueError("الكود لازم أرقام")
    if code_taken(db, code):
        raise ValueError("الكود ده مستخدم بالفعل")
    cur = db.conn.execute(
        """INSERT INTO delivery_drivers
           (full_name, alias, phone, code, cash_float, active, notes,
            created_at, code_changed_at)
           VALUES (?,?,?,?,?,1,?,?,?)""",
        (full_name, (alias or "").strip(), (phone or "").strip(), code,
         float(cash_float or 0), (notes or "").strip(), _now(), _now()))
    db.conn.commit()
    did = cur.lastrowid
    if hasattr(db, "audit"):
        db.audit(user or "", "delivery_driver_add", "%s (%s)" % (full_name, code))
    return did


def set_driver_code(db, driver_id, code=None, user=""):
    """تغيير الكود. القديم بيقف على طول. التغيير بيتكتب في audit_log."""
    row = db.conn.execute(
        "SELECT id, full_name FROM delivery_drivers WHERE id=?",
        (driver_id,)).fetchone()
    if not row:
        raise ValueError("السواق مش موجود")
    code = _clean_code(code) if code else gen_code(db)
    if not code:
        raise ValueError("الكود لازم أرقام")
    if code_taken(db, code, exclude_id=driver_id):
        raise ValueError("الكود ده مستخدم بالفعل")
    db.conn.execute(
        "UPDATE delivery_drivers SET code=?, code_changed_at=? WHERE id=?",
        (code, _now(), driver_id))
    db.conn.commit()
    if hasattr(db, "audit"):
        db.audit(user or "", "delivery_driver_code", "%s -> %s" % (row["full_name"], code))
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
    code = _clean_code(code)
    if not code:
        return None
    r = db.conn.execute(
        "SELECT * FROM delivery_drivers WHERE code=? AND active=1",
        (code,)).fetchone()
    return dict(r) if r else None


def display_name(driver):
    """الاسم اللي بيظهر في الفواتير والتقارير: الاسم المستعار لو موجود."""
    if not driver:
        return ""
    return (driver.get("alias") or "").strip() or (driver.get("full_name") or "").strip()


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
                 shift_id=None, when=None):
    """بتعمل طلبية بحالة new. المخزون مش بيتحرك هنا خالص —
    البضاعة بتخرج من الرف وقت ما السواق ياخدها."""
    if not items:
        raise ValueError("الطلبية فاضية")
    subtotal = 0.0
    for it in items:
        subtotal += float(it.get("line_total") or 0)
    total = subtotal + float(delivery_fee or 0)
    no = next_order_no(db, when)
    cur = db.conn.execute(
        """INSERT INTO delivery_orders
           (order_no, date, customer_id, customer_name, phone, address, area,
            status, entered_by, entered_at, delivery_fee, payment_mode,
            subtotal, total, notes, branch_id, shift_id, created_at)
           VALUES (?,?,?,?,?,?,?,'new',?,?,?,?,?,?,?,?,?,?)""",
        (no, when or _today(), customer_id, customer_name, phone, address, area,
         entered_by, _now(), float(delivery_fee or 0), payment_mode,
         subtotal, total, notes, branch_id, shift_id, _now()))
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
    if hasattr(db, "audit"):
        db.audit(entered_by or "", "delivery_order_new", "%s total=%.2f" % (no, total))
    return oid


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


def set_status(db, order_id, status, user=""):
    if status not in STATUSES:
        raise ValueError("حالة غير معروفة: %s" % status)
    db.conn.execute("UPDATE delivery_orders SET status=? WHERE id=?",
                    (status, order_id))
    db.conn.commit()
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
    db.conn.execute(
        "UPDATE delivery_orders SET prepared_by=?, prepared_at=?, status='ready'"
        " WHERE id=? AND (prepared_by IS NULL OR prepared_by='')",
        (user, _now(), order_id))
    db.conn.commit()
    if hasattr(db, "audit"):
        db.audit(user, "delivery_order_prepared", str(order_id))
    o = get_order(db, order_id)
    return {"already": False, "prepared_by": o.get("prepared_by") or "",
            "prepared_at": o.get("prepared_at") or ""}


def mark_picked(db, order_id, driver_id, ip=""):
    """استلام السواق — بيتسجل بكوده من صفحة الموبايل، مش من الكاشير."""
    o = get_order(db, order_id)
    if not o:
        raise ValueError("الطلبية مش موجودة")
    if o["status"] not in ("ready", "preparing", "new"):
        raise ValueError("الطلبية دي مش جاهزة للاستلام (حالتها: %s)" %
                         AR_STATUS.get(o["status"], o["status"]))
    db.conn.execute(
        "UPDATE delivery_orders SET driver_id=?, picked_at=?, status='out' WHERE id=?",
        (driver_id, _now(), order_id))
    db.conn.commit()
    db.conn.execute(
        "INSERT INTO delivery_pickup_log (order_id, driver_id, ok, reason, ip, created_at)"
        " VALUES (?,?,1,'',?,?)", (order_id, driver_id, ip or "", _now()))
    db.conn.commit()


def log_pickup_fail(db, order_no, code, reason, ip=""):
    """محاولة استلام فاشلة — بتتسجل عشان كود مشترك يبان في اللوج."""
    o = order_by_no(db, order_no) or {}
    d = driver_by_code(db, code) or {}
    db.conn.execute(
        "INSERT INTO delivery_pickup_log (order_id, driver_id, ok, reason, ip, created_at)"
        " VALUES (?,?,0,?,?,?)",
        (o.get("id"), d.get("id"), str(reason or "")[:120], ip or "", _now()))
    db.conn.commit()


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
        spec.append({"drug_id": it["drug_id"], "unit": unit, "qty": qty})
    if not spec:
        raise ValueError("الطلبية فاضية")
    return spec


def deliver_order(db, order_id, user, shift_id=None):
    """تسليم الطلبية = فاتورة بيع حقيقية.

    مبنعملش حساب تاني: بننادي نفس دالة البيع اللي الكاشير بيستخدمها
    (create_sale_from_items)، فالفيفو والخصم والربح وكاش الوردية
    كلهم من نفس المكان. لو البيع فشل، الطلبية مبتتغيرش.
    """
    o = get_order(db, order_id)
    if not o:
        raise ValueError("الطلبية مش موجودة")
    if o["status"] != "out":
        raise ValueError("الطلبية دي مش مع سواق (حالتها: %s)"
                         % AR_STATUS.get(o["status"], o["status"]))
    if o.get("sale_id"):
        raise ValueError("الطلبية دي اتسجلت فاتورة خلاص")
    spec = _items_spec(db, order_id)
    method = "cash" if (o.get("payment_mode") or "cod") == "cod" else "cash"
    sale_id, invoice_no, total, change = db.create_sale_from_items(
        user, spec, payment_method=method, shift_id=shift_id,
        source="delivery")
    db.conn.execute(
        "UPDATE delivery_orders SET status='delivered', delivered_at=?,"
        " sale_id=?, deliver_shift_id=?, total=? WHERE id=?",
        (_now(), sale_id, shift_id, float(total), order_id))
    db.conn.commit()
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
        db.return_sale(int(o["sale_id"]), user or "",
                       return_shift_id=shift_id,
                       refund_method="cash", reason=reason or "مرتجع دليفري")
        note = "اترجعت الفاتورة %s" % o["sale_id"]
    else:
        note = "مفيش فاتورة — البضاعة رجعت من غير حركة مخزون"
    db.conn.execute(
        "UPDATE delivery_orders SET status='refused' WHERE id=?", (order_id,))
    db.conn.commit()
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

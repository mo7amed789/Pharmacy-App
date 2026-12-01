# -*- coding: utf-8 -*-
"""v6.70 — إيصال طلبية الدليفري (80مم) والـQR اللي جواه.

الإيصال بيتبني كسطور نص + أمر QR أصلي في ESC/POS، وبيمشي على نفس
مسار طباعة إيصالات الكاشير (_print_lines)، فمفيش طابعة جديدة ولا إعداد
جديد على ويندوز.
"""
import datetime

import delivery


def driver_url(db, order_no):
    """رابط صفحة السواق على شبكة الصيدلية — نفس السيرفر اللي شغال أصلاً."""
    order_no = (order_no or "").strip()
    try:
        import mobile_server
        ip = mobile_server.get_lan_ip()
    except Exception:
        ip = ""
    if not ip:
        return ""
    try:
        port = int(mobile_server.HTTPS_PORT)
    except Exception:
        port = 8443
    return "https://%s:%d/driver?o=%s" % (ip, port, order_no)


def qr_payload(db, order):
    """اللي بيتحط جوه الـQR: الرابط لو الشبكة شغالة، وإلا رقم الطلبية نفسه."""
    no = (order or {}).get("order_no") or ""
    url = driver_url(db, no)
    return url or no


def slip_lines(db, order, items, pharmacy="", phone="", width=48):
    """سطور الإيصال. مفيش سطر رسوم لو الرسوم صفر (التوصيل مجاني)."""
    order = order or {}
    out = []
    if pharmacy:
        out.append(pharmacy)
    out.append("طلبية دليفري")
    out.append("=" * min(width, 32))
    out.append("رقم الطلبية: %s" % (order.get("order_no") or ""))
    when = order.get("entered_at") or datetime.datetime.now().strftime("%Y-%m-%d %H:%M")
    out.append("الوقت: %s" % when)
    if order.get("customer_name"):
        out.append("العميل: %s" % order["customer_name"])
    if order.get("phone"):
        out.append("تليفون: %s" % order["phone"])
    if order.get("area"):
        out.append("المنطقة: %s" % order["area"])
    if order.get("address"):
        out.append("العنوان: %s" % order["address"])
    out.append("-" * min(width, 32))
    total = 0.0
    for it in (items or []):
        name = it.get("name") or it.get("free_text") or ""
        qty = it.get("qty_display") or it.get("qty_units") or 1
        price = float(it.get("unit_price") or 0)
        line_total = float(it.get("line_total") or 0)
        total += line_total
        out.append(("%s" % name)[:width])
        out.append("   %s x %.2f = %.2f" % (qty, price, line_total))
    out.append("-" * min(width, 32))
    out.append("الإجمالي: %.2f ج.م" % (total if total else float(order.get("subtotal") or 0)))
    fee = delivery.fee_line(order)
    if fee > 0:
        out.append("رسوم التوصيل: %.2f ج.م" % fee)
    out.append("الدفع عند التسليم" if (order.get("payment_mode") or "cod") == "cod"
               else "مدفوع مقدماً")
    out.append("")
    out.append("امسح الكود عند الاستلام")
    out.append("واكتب كودك على صفحة السواق")
    return out


def print_slip(win, order, items):
    """بيطبع الإيصال من نفس مسار إيصالات الكاشير. بيرجع (ok, msg)."""
    from app_helpers import BASE  # noqa: F401  (مسار حفظ نسخة نصية زي باقي الإيصالات)
    try:
        import printer as receipt_printer
    except Exception as e:
        return False, "تعذر تحميل الطباعة: %s" % e
    ps = win._printer_settings()
    width = receipt_printer.width_chars_for(ps.get("width"))
    pharmacy = win.db.get_setting("pharmacy_name", "") or "صيدلية المؤسسة"
    phone = win.db.get_setting("pharmacy_phone", "") or ""
    lines = slip_lines(win.db, order, items, pharmacy=pharmacy, phone=phone, width=width)
    payload = qr_payload(win.db, order)
    escpos = None
    try:
        escpos = receipt_printer.build_escpos_delivery_slip(
            lines, payload, width_chars=width,
            cp864_page=ps.get("cp864"), cp1256_page=ps.get("cp1256"))
    except Exception:
        escpos = None
    filename = "delivery_%s.txt" % ((order or {}).get("order_no") or "slip")
    return win._print_lines(lines, filename, is_cash=False, escpos_data=escpos)

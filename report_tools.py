# -*- coding: utf-8 -*-
"""report_tools.py — v6.43: print variants and Excel export for the
report screens, in one place so every report behaves the same way.

Variants offered for each report (the four the pharmacy actually uses):
  * A4       — full page, right-to-left, pharmacy header, title, date,
               table, totals row. Printed through Qt's print dialog.
  * مختصر    — the same A4 page but totals only (no rows), for a quick
               summary to hand over or sign.
  * 80mm     — plain text lines for the thermal printer, reusing the
               existing printer path (ESC/POS when configured).
  * Excel    — a real .xlsx (see excel_export.py), not a renamed CSV.

Nothing here touches the database; callers pass rows they already have.
"""
import datetime
import html

from excel_export import write_xlsx  # noqa: F401  (re-exported for callers)


def _stamp(day=None):
    """v6.63: تاريخ الطباعة بصيغة يوم/شهر/سنة زي باقي الشاشات (كان ISO)."""
    if day:
        return day
    return datetime.date.today().strftime("%d/%m/%Y")


def a4_html(title, header, rows, totals=None, subtitle="", pharmacy="صيدلية المؤسسة"):
    """A right-to-left A4 HTML document. Qt renders Arabic correctly, so
    this is the path that prints Arabic properly on any Windows printer."""
    esc = html.escape
    head = "".join('<th style="border:1px solid #999;padding:6px;background:#eee;">%s</th>'
                   % esc(str(h)) for h in header)
    body = []
    for r in rows:
        body.append("<tr>%s</tr>" % "".join(
            '<td style="border:1px solid #bbb;padding:5px;">%s</td>' % esc("" if v is None else str(v))
            for v in r))
    totals_html = ""
    if totals:
        totals_html = ("<table style='margin-top:12px;border-collapse:collapse;'>%s</table>"
                       % "".join("<tr><td style='padding:3px 10px;font-weight:bold;'>%s</td>"
                                 "<td style='padding:3px 10px;'>%s</td></tr>" % (esc(str(k)), esc(str(v)))
                                 for k, v in totals))
    return """<html dir="rtl"><head><meta charset="utf-8"><style>
body { font-family: 'Segoe UI', Tahoma, sans-serif; font-size: 11pt; }
h1 { font-size: 15pt; margin: 0 0 4px 0; }
.small { color: #555; font-size: 9pt; }
table { border-collapse: collapse; width: 100%%; }
</style></head><body>
<h1>%s</h1>
<div class="small">%s — %s</div>
<h2 style="font-size:13pt;margin:14px 0 6px 0;">%s</h2>
<table><thead><tr>%s</tr></thead><tbody>%s</tbody></table>
%s
<div class="small" style="margin-top:16px;">طُبع في %s</div>
</body></html>""" % (esc(pharmacy), esc(subtitle or ""), esc(_stamp()), esc(title), head,
                    "".join(body), totals_html,
                    datetime.datetime.now().strftime("%Y-%m-%d %H:%M"))


def thermal_lines(title, header, rows, totals=None, subtitle="", width=42, pharmacy="صيدلية المؤسسة"):
    """Plain text lines for the 80mm printer path (printer.py shapes and
    encodes Arabic for ESC/POS). Columns are separated by ' | ' and the
    whole line is trimmed to the paper width."""
    out = [pharmacy, title]
    if subtitle:
        out.append(subtitle)
    out.append(_stamp())
    out.append("-" * width)
    if header:
        out.append(" | ".join(str(h) for h in header)[:width])
    for r in rows:
        out.append(" | ".join("" if v is None else str(v) for v in r)[:width])
    out.append("-" * width)
    for k, v in (totals or []):
        out.append("%s: %s" % (k, v))
    return out


# ---------------------------------------------------------------- v6.66
# ملصقات الرفوف: ورقة كاملة من ملصقات الأصناف (اسم + سعر + باركود).
# الدوال دي نقية (HTML/نص/صور) عشان تتختبر من غير شاشة ولا طابعة.

SHEET_PRESETS = {
    # الاسم: (أعمدة، صفوف، عرض الملصق مم، ارتفاع الملصق مم)
    "a4_3x8": (3, 8, 70, 36),    # ورقة 70×36 — 24 ملصق
    "a4_4x10": (4, 10, 48, 25),  # ورقة 48×25 — 40 ملصق
    "a4_2x7": (2, 7, 99, 38),    # ملصقات كبيرة 99×38 — 14 ملصق
}


def sheet_grid(preset="a4_3x8"):
    """(أعمدة، صفوف) للورقة. أي اسم مش معروف يرجع للافتراضي 3×8."""
    cols, rows, _w, _h = SHEET_PRESETS.get(preset, SHEET_PRESETS["a4_3x8"])
    return int(cols), int(rows)


def sheet_pages(items, preset="a4_3x8"):
    """يقسّم الملصقات على ورقات (كل ورقة = أعمدة × صفوف)."""
    cols, rows = sheet_grid(preset)
    per = max(1, cols * rows)
    items = list(items or [])
    if not items:
        return []
    return [items[i:i + per] for i in range(0, len(items), per)]


def _bc_name(code):
    """اسم صورة الباركود جوه مستند الطباعة (مورد، مش رابط)."""
    return "barcode_%s" % "".join(ch for ch in str(code or "") if ch.isdigit())


def labels_doc(items, preset="a4_3x8", pharmacy="صيدلية المؤسسة", phone="",
               show_price=True, show_name_ar=True, copies=1, code_of=None,
               render_label=None):
    """(html, resources) لورقة ملصقات A4.

    items: [(الاسم إنجليزي، الاسم عربي، سعر البيع، الباركود)].
    resources: {اسم الصورة: PNG bytes} — لازم تتحط في QTextDocument قبل
    setHtml، فالصورة جزء من المستند والطباعة مش محتاجة إنترنت.
    الباركود اللي رقم تحققه غلط بيتطبع أرقامه من غير خطوط — مش بنرسم
    باركود مش صالح يضلّل اللي بيمسح.

    render_label: دالة اختيارية بترسم الملصق كصورة (report_tools.label_png).
    لما تتحدد، كل خانة بتبقى صورة بمقاس الملصق الحقيقي — ودي الطريقة اللي
    بتضمن إن كل ملصق يقع في خانته على ورق الملصقات الجاهز (Qt بيتجاهل
    ارتفاع الخانة في HTML، فالمحتوى النصي لوحده مش بيحافظ على المقاس).
    """
    esc = html.escape
    cols, rows = sheet_grid(preset)
    _c, _r, w_mm, h_mm = SHEET_PRESETS.get(preset, SHEET_PRESETS["a4_3x8"])
    try:
        copies = max(1, int(copies))
    except (TypeError, ValueError):
        copies = 1
    bar_w = max(70, int((w_mm - 8) * 3.78))
    bar_h = int(bar_w * 0.30)
    resources = {}
    expanded = []
    for it in (items or []):
        name_en, name_ar, price, code = (list(it) + ["", "", 0, ""])[:4]
        if code_of is not None and not code:
            try:
                code = code_of(it) or ""
            except Exception:
                code = ""
        code = str(code or "")
        img = ""
        if code and render_label is None:
            name = _bc_name(code)
            if name not in resources:
                try:
                    from database import ean13_png_bytes
                    resources[name] = ean13_png_bytes(code, scale=3, height=64)
                except Exception:
                    resources[name] = b""
            if resources.get(name):
                img = name
        for _n in range(copies):
            expanded.append((str(name_en or ""), str(name_ar or ""), price, code, img))

    head = str(pharmacy or "") + ((" — " + str(phone)) if phone else "")
    cell_w = int(round(w_mm * 3.7795))
    cell_h = int(round(h_mm * 3.7795))
    label_src = {}
    if render_label is not None:
        for it in expanded:
            key = (it[0], it[1], str(it[2]), it[3])
            if key in label_src:
                continue
            try:
                png = render_label((it[0], it[1], it[2], it[3]), w_mm, h_mm)
            except Exception:
                png = b""
            name = "label_%d" % len(label_src)
            if png:
                resources[name] = png
                label_src[key] = name
            else:
                label_src[key] = ""
    pages = sheet_pages(expanded, preset)
    out = []
    for page_no, page in enumerate(pages, 1):
        cells = []
        for idx in range(cols * rows):
            if idx >= len(page):
                cells.append('<td class="lblimg empty"></td>' if render_label is not None
                             else '<td class="lbl empty"></td>')
                continue
            name_en, name_ar, price, code, img = page[idx]
            if render_label is not None:
                src = label_src.get((name_en, name_ar, str(price), code), "")
                if src:
                    cells.append('<td class="lblimg"><img src="%s" width="%d" height="%d"></td>'
                                 % (src, cell_w, cell_h))
                else:
                    cells.append('<td class="lblimg empty"></td>')
                continue
            bits = []
            if name_en:
                bits.append('<div class="nm">%s</div>' % esc(name_en[:60]))
            if show_name_ar and name_ar:
                bits.append('<div class="ar">%s</div>' % esc(name_ar[:60]))
            if show_price:
                try:
                    bits.append('<div class="pr">%s ج.م</div>' % ("%.2f" % float(price or 0)))
                except (TypeError, ValueError):
                    bits.append('<div class="pr">—</div>')
            if img:
                bits.append('<img class="bc" src="%s" width="%d" height="%d">'
                            % (img, bar_w, bar_h))
            if code:
                bits.append('<div class="cd">%s</div>' % esc(code))
            cells.append('<td class="lbl">%s</td>' % "".join(bits))
        trs = ["<tr>%s</tr>" % "".join(cells[r * cols:(r + 1) * cols]) for r in range(rows)]
        out.append('<div class="page"><div class="hd">%s — ورقة %d من %d</div>'
                   '<table class="grid">%s</table></div>'
                   % (esc(head), page_no, len(pages), "".join(trs)))
    css = ("<style>"
           "body { font-family: 'Segoe UI', Tahoma, sans-serif; margin: 0; }"
           ".page { page-break-after: always; padding: %s; }"
           ".hd { font-size: 8pt; color: #666; margin-bottom: 2mm; }"
           "table.grid { border-collapse: collapse; width: 100%%; }"
           "td.lbl { border: 1px dashed #bbb; width: %dmm; height: %dmm;"
           " vertical-align: middle; text-align: center; padding: 1mm; }"
           "td.empty { border: 1px dashed #eee; }"
           "td.lblimg { padding: 0; border: 0; }"
           "td.lblimg.empty { width: %dpx; height: %dpx; }"
           ".nm { font-size: 8pt; font-weight: bold; }"
           ".ar { font-size: 8pt; }"
           ".pr { font-size: 10pt; font-weight: bold; margin-top: 1mm; }"
           ".cd { font-size: 7pt; letter-spacing: 1px; }"
           "</style>" % ("0" if render_label is not None else "6mm",
                          int(w_mm), int(h_mm), cell_w, cell_h))
    doc = ('<html dir="rtl"><head><meta charset="utf-8">' + css +
           '</head><body>' + "".join(out) + '</body></html>')
    return doc, resources


def label_png(item, w_mm=70, h_mm=36, dpi=300, show_price=True, show_name_ar=True,
              border=True, pharmacy=""):
    """صورة ملصق واحد (PNG) بمقاس الملصق الحقيقي، النص والباركود مرسومين.

    item: (الاسم إنجليزي، الاسم عربي، السعر، الباركود).
    بترجع b"" لو Qt مش متاح. الرسم بـQPainter على 300dpi، فالملصق
    يطبع حاد وبمقاسه بالظبط مهما كان مقاس الورقة.
    """
    try:
        from PySide6.QtCore import QRect, Qt
        from PySide6.QtGui import (QColor, QFont, QFontMetrics, QGuiApplication,
                                   QImage, QPainter, QPen)
        if QGuiApplication.instance() is None:
            return b""      # مفيش تطبيق Qt شغال — مفيش رسم نصوص
    except Exception:  # pragma: no cover - Qt missing
        return b""
    name_en, name_ar, price, code = (list(item) + ["", "", 0, ""])[:4]
    try:
        w_mm = float(w_mm or 70)
        h_mm = float(h_mm or 36)
    except (TypeError, ValueError):
        w_mm, h_mm = 70.0, 36.0
    px_w = max(60, int(round(w_mm / 25.4 * dpi)))
    px_h = max(60, int(round(h_mm / 25.4 * dpi)))
    img = QImage(px_w, px_h, QImage.Format_RGB32)
    img.fill(QColor("#ffffff"))
    p = QPainter(img)
    try:
        p.setRenderHint(QPainter.Antialiasing, True)
        p.setRenderHint(QPainter.TextAntialiasing, True)
        if border:
            # دليل قص خفيف جوه الملصق نفسه — مش بيزوّد مقاس الخانة
            p.setPen(QPen(QColor("#d9d9d9"), max(1, dpi // 300)))
            p.drawRect(0, 0, px_w - 1, px_h - 1)
        ink = QColor("#111111")
        pad = max(4, int(px_w * 0.03))

        def _font(px, bold=False):
            f = QFont()
            f.setPixelSize(max(7, int(px)))
            f.setBold(bold)
            return f

        def _line(text, font, top, height, colour=ink):
            if not str(text or ""):
                return
            p.setFont(font)
            p.setPen(colour)
            fm = QFontMetrics(font)
            txt = fm.elidedText(str(text), Qt.ElideRight, px_w - 2 * pad)
            p.drawText(QRect(pad, top, px_w - 2 * pad, height),
                       Qt.AlignHCenter | Qt.AlignVCenter, txt)

        # المساحة: نص فوق (سطر ورا سطر)، وبعديه الباركود، وبعديه الرقم
        lines = [(name_en, _font(px_h * 0.125, True))]
        if show_name_ar and name_ar:
            lines.append((name_ar, _font(px_h * 0.115)))
        if show_price:
            try:
                price_txt = "%.2f ج.م" % float(price or 0)
            except (TypeError, ValueError):
                price_txt = "—"
            lines.append((price_txt, _font(px_h * 0.155, True)))
        y = pad
        for txt, font in lines:
            if not str(txt or ""):
                continue
            lh = max(int(font.pixelSize() * 1.25), int(px_h * 0.10))
            _line(txt, font, y, lh)
            y += lh

        code_txt = str(code or "")
        digits_h = int(px_h * 0.115) if code_txt else 0
        bar_top = y + max(2, int(px_h * 0.02))
        bar_h = px_h - pad - digits_h - bar_top
        if code_txt and bar_h >= 24:
            target_w = px_w - 2 * pad
            modules = 95 + 20          # 95 موديول + هامش 10 على كل ناحية
            scale = max(1, int(target_w // modules))
            bar_png = b""
            try:
                from database import ean13_png_bytes
                bar_png = ean13_png_bytes(code_txt, scale=scale, height=bar_h)
            except Exception:
                bar_png = b""
            bar_img = QImage.fromData(bar_png) if bar_png else QImage()
            if not bar_img.isNull():
                p.drawImage(int((px_w - bar_img.width()) / 2), bar_top, bar_img)
        if code_txt:
            _line(code_txt, _font(px_h * 0.10),
                  px_h - digits_h - max(1, pad // 2), digits_h, QColor("#333333"))
    finally:
        p.end()
    from PySide6.QtCore import QBuffer, QByteArray
    ba = QByteArray()
    buf = QBuffer(ba)
    buf.open(QBuffer.WriteOnly)
    img.save(buf, "PNG")
    buf.close()
    return bytes(ba.data())


def labels_thermal(items, width=42, pharmacy="صيدلية المؤسسة", show_price=True, code_of=None):
    """قائمة الملصقات على 80مم — سطرين لكل صنف، للمراجعة السريعة جنب الرف.

    دي مش بديل عن الملصق نفسه: دي قائمة اللي هيتلزق (اسم + سعر + باركود).
    """
    out = [(pharmacy or "")[:width], "ملصقات الرفوف", _stamp(), "-" * width]
    n = 0
    for it in (items or []):
        name_en, name_ar, price, code = (list(it) + ["", "", 0, ""])[:4]
        if code_of is not None and not code:
            try:
                code = code_of(it) or ""
            except Exception:
                code = ""
        n += 1
        out.append(("%d) %s" % (n, name_en))[:width])
        second = []
        if show_price:
            try:
                second.append("%.2f ج.م" % float(price or 0))
            except (TypeError, ValueError):
                pass
        if code:
            second.append(str(code))
        if second:
            out.append(("   " + " | ".join(second))[:width])
    out.append("-" * width)
    out.append(("عدد الملصقات: %d" % n)[:width])
    return out


# ---------------------------------------------------------------- v7.09 ----
# v7.02 قررت إن البرنامج ما يقولش «طُبعت» وهو مش متأكد: اللي إحنا متأكدين
# منه إن الملف اتبعت للطابعة. الرسايل دي بتتقال في كل مسارات الطباعة
# (HTML وA4) عشان الكاشير ياخد جملة واحدة صادقة في كل مرة.
PRINT_CANCELLED_MESSAGE = "أُلغيت الطباعة — مفيش حاجة اتبعتت للطابعة"


def print_sent_message(title):
    """جملة النجاح: اتبعتت للطباعة + تذكير إنه يراجع الطابعة."""
    return "اتبعتت للطباعة: %s — راجع الطابعة قبل ما تسلّم" % title


def print_failed_message(exc):
    """جملة الفشل: مفيش حاجة اتطبعت، ويقدر يجرّب تاني."""
    return "تعذرت الطباعة: %s — مفيش حاجة اتطبعت، جرّب تاني" % exc


def print_html(parent, title, doc_html, resources=None):
    """يطبع HTML جاهز عبر حوار الطباعة (نفس مسار print_a4).

    resources: {اسم الصورة: PNG bytes} — بتتحط في المستند قبل setHtml،
    عشان الباركود يطلع في الطباعة من غير أي ملفات خارجية."""
    try:
        from PySide6.QtGui import QImage, QTextDocument
        from PySide6.QtCore import QUrl
        from PySide6.QtPrintSupport import QPrinter, QPrintDialog
    except Exception as e:  # pragma: no cover - Qt print support missing
        return False, "تعذر تحميل الطباعة: %s" % e
    try:
        printer = QPrinter(QPrinter.HighResolution)
        printer.setPageSize(QPrinter.A4)
        dlg = QPrintDialog(printer, parent)
        dlg.setWindowTitle("طباعة %s" % title)
        if not dlg.exec():
            return False, PRINT_CANCELLED_MESSAGE
        doc = QTextDocument()
        for name, png in (resources or {}).items():
            if not png:
                continue
            img = QImage.fromData(png)
            if not img.isNull():
                doc.addResource(QTextDocument.ImageResource, QUrl(name), img)
        doc.setHtml(doc_html)
        doc.print_(printer)
        return True, print_sent_message(title)
    except Exception as e:
        return False, print_failed_message(e)


def print_a4(parent, title, header, rows, totals=None, subtitle="", pharmacy="صيدلية المؤسسة"):
    """Print the A4 variant through Qt's print dialog. Returns (ok, msg)."""
    try:
        from PySide6.QtGui import QTextDocument
        from PySide6.QtPrintSupport import QPrinter, QPrintDialog
    except Exception as e:  # pragma: no cover - Qt print support missing
        return False, "تعذر تحميل الطباعة: %s" % e
    try:
        printer = QPrinter(QPrinter.HighResolution)
        printer.setPageSize(QPrinter.A4)
        dlg = QPrintDialog(printer, parent)
        dlg.setWindowTitle("طباعة %s" % title)
        if not dlg.exec():
            return False, PRINT_CANCELLED_MESSAGE
        doc = QTextDocument()
        doc.setHtml(a4_html(title, header, rows, totals, subtitle, pharmacy))
        doc.print_(printer)
        return True, print_sent_message(title)
    except Exception as e:
        return False, print_failed_message(e)

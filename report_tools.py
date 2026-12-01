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
            return False, "أُلغيت الطباعة"
        doc = QTextDocument()
        doc.setHtml(a4_html(title, header, rows, totals, subtitle, pharmacy))
        doc.print_(printer)
        return True, "طُبعت %s" % title
    except Exception as e:
        return False, "تعذرت الطباعة: %s" % e

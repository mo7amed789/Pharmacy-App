# -*- coding: utf-8 -*-
"""excel_export.py — v6.43: write a real .xlsx workbook with no extra
dependency (stdlib zipfile + XML only, like printer.py).

Why hand-rolled: the app ships with PySide6 only, and adding openpyxl
would mean a new package on every pharmacy laptop. A .xlsx file is a zip
of XML parts, so we write exactly the parts Excel needs:

    [Content_Types].xml, _rels/.rels, xl/workbook.xml,
    xl/_rels/workbook.xml.rels, xl/styles.xml, xl/worksheets/sheetN.xml

What it supports (enough for every report in the app):
  * several sheets in one file
  * a bold title row and a bold header row
  * right-to-left sheets (Arabic reports open reading right to left)
  * column widths, money number format (#,##0.00), frozen header
  * text, numbers, None/"" (left as an empty cell)

Everything is written as inline strings, so no shared-string table is
needed and any cell can be written without a second pass.
"""
import datetime
import re
import zipfile

MONEY_FMT = "#,##0.00"

_STYLE_DEFAULT = 0
_STYLE_BOLD = 1
_STYLE_MONEY = 2
_STYLE_TITLE = 3


def _xml_text(value):
    s = "" if value is None else str(value)
    s = (s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;"))
    # strip control chars Excel refuses
    return re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f]", "", s)


def _col_letter(idx):
    """1 -> A, 27 -> AA."""
    out = ""
    while idx > 0:
        idx, rem = divmod(idx - 1, 26)
        out = chr(65 + rem) + out
    return out


def _is_number(v):
    return isinstance(v, (int, float)) and not isinstance(v, bool)


def _cell(ref, value, style):
    if value is None or value == "":
        return '<c r="%s" s="%d"/>' % (ref, style)
    if _is_number(value):
        return '<c r="%s" s="%d"><v>%s</v></c>' % (ref, style, repr(float(value)))
    return '<c r="%s" s="%d" t="inlineStr"><is><t xml:space="preserve">%s</t></is></c>' % (
        ref, style, _xml_text(value))


def _sheet_xml(sheet):
    header = list(sheet.get("header") or [])
    rows = list(sheet.get("rows") or [])
    title = sheet.get("title") or ""
    money_cols = set(sheet.get("money_cols") or [])
    widths = list(sheet.get("widths") or [])
    rtl = bool(sheet.get("rtl", True))

    ncols = max([len(header)] + [len(r) for r in rows] + [1])
    out = ['<?xml version="1.0" encoding="UTF-8" standalone="yes"?>',
           '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">']
    if rtl:
        out.append('<sheetViews><sheetView rightToLeft="1" workbookViewId="0">'
                   '<pane ySplit="%d" topLeftCell="A%d" activePane="bottomLeft" state="frozen"/>'
                   '</sheetView></sheetViews>' % (2 if title else 1, 3 if title else 2))
    else:
        out.append('<sheetViews><sheetView workbookViewId="0"/></sheetViews>')
    out.append('<sheetFormatPr defaultRowHeight="15"/>')
    # always emit column widths: without them Excel opens every column at
    # its default and an Arabic report reads cramped
    cols = []
    for i in range(ncols):
        w = widths[i] if i < len(widths) else 18
        cols.append('<col min="%d" max="%d" width="%s" customWidth="1"/>' % (i + 1, i + 1, w))
    out.append("<cols>%s</cols>" % "".join(cols))
    out.append("<sheetData>")
    r = 1
    if title:
        out.append('<row r="1" ht="22" customHeight="1">%s</row>'
                   % _cell("A1", title, _STYLE_TITLE))
        r = 2
    if header:
        cells = "".join(_cell("%s%d" % (_col_letter(i + 1), r), h, _STYLE_BOLD)
                        for i, h in enumerate(header))
        out.append('<row r="%d">%s</row>' % (r, cells))
        r += 1
    for row in rows:
        cells = []
        for i, v in enumerate(row):
            style = _STYLE_MONEY if i in money_cols else _STYLE_DEFAULT
            cells.append(_cell("%s%d" % (_col_letter(i + 1), r), v, style))
        out.append('<row r="%d">%s</row>' % (r, "".join(cells)))
        r += 1
    out.append("</sheetData></worksheet>")
    return "".join(out)


_STYLES_XML = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<styleSheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">
<numFmts count="1"><numFmt numFmtId="164" formatCode="%s"/></numFmts>
<fonts count="3">
<font><sz val="11"/><name val="Calibri"/></font>
<font><b/><sz val="11"/><name val="Calibri"/></font>
<font><b/><sz val="14"/><name val="Calibri"/></font>
</fonts>
<fills count="2"><fill><patternFill patternType="none"/></fill>
<fill><patternFill patternType="gray125"/></fill></fills>
<borders count="1"><border><left/><right/><top/><bottom/><diagonal/></border></borders>
<cellStyleXfs count="1"><xf numFmtId="0" fontId="0" fillId="0" borderId="0"/></cellStyleXfs>
<cellXfs count="4">
<xf numFmtId="0" fontId="0" fillId="0" borderId="0" xfId="0"/>
<xf numFmtId="0" fontId="1" fillId="0" borderId="0" xfId="0" applyFont="1"/>
<xf numFmtId="164" fontId="0" fillId="0" borderId="0" xfId="0" applyNumberFormat="1"/>
<xf numFmtId="0" fontId="2" fillId="0" borderId="0" xfId="0" applyFont="1"/>
</cellXfs>
<cellStyles count="1"><cellStyle name="Normal" xfId="0" builtinId="0"/></cellStyles>
</styleSheet>""" % MONEY_FMT


def write_xlsx(path, sheets):
    """Write one workbook. sheets = [{"name", "header", "rows",
    "widths", "money_cols", "title", "rtl"}] -> the path written."""
    if not sheets:
        raise ValueError("لا توجد بيانات للتصدير")
    n = len(sheets)
    ct = ['<?xml version="1.0" encoding="UTF-8" standalone="yes"?>',
          '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">',
          '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>',
          '<Default Extension="xml" ContentType="application/xml"/>',
          '<Override PartName="/xl/workbook.xml" '
          'ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>',
          '<Override PartName="/xl/styles.xml" '
          'ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.styles+xml"/>']
    for i in range(1, n + 1):
        ct.append('<Override PartName="/xl/worksheets/sheet%d.xml" '
                  'ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>' % i)
    ct.append("</Types>")

    rels = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            '<Relationship Id="rId1" '
            'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" '
            'Target="xl/workbook.xml"/></Relationships>')

    wb = ['<?xml version="1.0" encoding="UTF-8" standalone="yes"?>',
          '<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" '
          'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"><sheets>']
    wb_rels = ['<?xml version="1.0" encoding="UTF-8" standalone="yes"?>',
               '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">']
    for i, sh in enumerate(sheets, start=1):
        name = _xml_text((sh.get("name") or "Sheet%d" % i)[:31]) or "Sheet%d" % i
        wb.append('<sheet name="%s" sheetId="%d" r:id="rId%d"/>' % (name, i, i))
        wb_rels.append('<Relationship Id="rId%d" '
                       'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" '
                       'Target="worksheets/sheet%d.xml"/>' % (i, i))
    wb.append("</sheets></workbook>")
    wb_rels.append('<Relationship Id="rId%d" '
                   'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/styles" '
                   'Target="styles.xml"/>' % (n + 1))
    wb_rels.append("</Relationships>")

    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("[Content_Types].xml", "".join(ct))
        z.writestr("_rels/.rels", rels)
        z.writestr("xl/workbook.xml", "".join(wb))
        z.writestr("xl/_rels/workbook.xml.rels", "".join(wb_rels))
        z.writestr("xl/styles.xml", _STYLES_XML)
        for i, sh in enumerate(sheets, start=1):
            z.writestr("xl/worksheets/sheet%d.xml" % i, _sheet_xml(sh))
    return path


def default_name(prefix, day=None):
    """sales_2026-12-01.xlsx — a name a pharmacy can file by date."""
    stamp = day or datetime.date.today().isoformat()
    safe = re.sub(r"[^0-9A-Za-z_.-]+", "_", str(stamp))
    return "%s_%s.xlsx" % (prefix, safe)

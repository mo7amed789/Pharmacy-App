"""v6.43 — real Excel export (dependency-free .xlsx) and the report print
variants (A4 / brief / 80mm).

    python3 -m unittest discover -s tests -p "test_export_v643.py" -v
"""
import os
import sys
import tempfile
import unittest
import zipfile
from datetime import date, timedelta

HERE = os.path.dirname(os.path.abspath(__file__))
APP = os.path.abspath(os.path.join(HERE, ".."))
sys.path.insert(0, APP)

import excel_export  # noqa: E402
import report_tools  # noqa: E402
from database import DB  # noqa: E402

FUT = (date.today() + timedelta(days=365)).isoformat()


def fresh_db():
    d = tempfile.mkdtemp(prefix="pe_v643_")
    return DB(path=os.path.join(d, "pharmacy.db")), d


def mkdrug(db, name, sell=100.0, buy=50.0):
    return db.get_drug(db.add_drug({
        "trade_en": name, "trade_ar": "دواء", "scientific": "Test", "company": "Co",
        "form": "Tabs", "strength": "500", "category": "T", "strips_per_box": 2,
        "tablets_per_strip": 10, "buy_price": buy, "sell_price": sell, "min_stock": 5}))


class XlsxTest(unittest.TestCase):
    def test_file_is_a_valid_xlsx_package(self):
        path = os.path.join(tempfile.mkdtemp(prefix="pe_xlsx_"), "t.xlsx")
        excel_export.write_xlsx(path, [
            {"name": "ملخص", "title": "تقرير", "header": ("البند", "القيمة"),
             "rows": [("عدد الفواتير", "3"), ("الإجمالي", 478.2)], "money_cols": (1,)},
            {"name": "الفواتير", "header": ("فاتورة", "الإجمالي"),
             "rows": [("INV-000001", 210.0)], "money_cols": (1,)},
        ])
        self.assertTrue(os.path.exists(path))
        with zipfile.ZipFile(path) as z:
            names = set(z.namelist())
            for part in ("[Content_Types].xml", "_rels/.rels", "xl/workbook.xml",
                         "xl/_rels/workbook.xml.rels", "xl/styles.xml",
                         "xl/worksheets/sheet1.xml", "xl/worksheets/sheet2.xml"):
                self.assertIn(part, names)
            wb = z.read("xl/workbook.xml").decode("utf-8")
            self.assertIn('name="ملخص"', wb)
            self.assertIn('name="الفواتير"', wb)
            s1 = z.read("xl/worksheets/sheet1.xml").decode("utf-8")
            self.assertIn('rightToLeft="1"', s1)
            self.assertIn("478.2", s1)
            self.assertIn("عدد الفواتير", s1)
            self.assertIn('s="1"', s1)
            self.assertIn('s="2"', s1)
            self.assertIn("<cols>", s1)
        self.assertIn("#,##0.00", excel_export.MONEY_FMT)

    def test_escaping_and_empty_cells(self):
        path = os.path.join(tempfile.mkdtemp(prefix="pe_xlsx2_"), "t.xlsx")
        excel_export.write_xlsx(path, [{
            "name": "S", "header": ("a", "b"), "rows": [("x & y < z", None), ("", 0)]}])
        with zipfile.ZipFile(path) as z:
            xml = z.read("xl/worksheets/sheet1.xml").decode("utf-8")
        self.assertIn("x &amp; y &lt; z", xml)
        self.assertIn('t="inlineStr"', xml)

    def test_empty_export_is_refused(self):
        with self.assertRaises(ValueError):
            excel_export.write_xlsx("/tmp/never.xlsx", [])

    def test_default_name_carries_the_day(self):
        self.assertEqual(excel_export.default_name("daily_sales", "2026-12-01"),
                         "daily_sales_2026-12-01.xlsx")


class PrintVariantsTest(unittest.TestCase):
    def test_a4_html_is_rtl_and_has_the_rows(self):
        html = report_tools.a4_html("تقرير اليوم", ("فاتورة", "الإجمالي"),
                                    [("INV-1", "210.00")], [("الإجمالي", "210.00")],
                                    subtitle="2026-12-01")
        self.assertIn('dir="rtl"', html)
        self.assertIn("تقرير اليوم", html)
        self.assertIn("INV-1", html)
        self.assertIn("210.00", html)

    def test_thermal_lines_fit_the_paper(self):
        lines = report_tools.thermal_lines(
            "تقرير اليوم", ("فاتورة", "الإجمالي"),
            [("INV-%04d" % i, "100.00") for i in range(5)],
            [("الإجمالي", "500.00")], subtitle="2026-12-01", width=32)
        self.assertTrue(all(len(l) <= 32 for l in lines), [l for l in lines if len(l) > 32])
        self.assertEqual(lines[0], "صيدلية المؤسسة")
        self.assertIn("الإجمالي: 500.00", lines)


class ReportsDataTest(unittest.TestCase):
    def setUp(self):
        self.db, self.dir = fresh_db()
        self.drug = mkdrug(self.db, "Panadol")
        self.db.conn.execute(
            "INSERT INTO batches (drug_id, batch_no, expiry, qty_units, buy_price_unit, created_at)"
            " VALUES (?,?,?,?,?,?)", (self.drug["id"], "B1", FUT, 100, 5.0, "2026-01-01T00:00:00"))
        self.db.conn.commit()
        self.db.set_actor("admin", "test")
        self.db.open_shift("admin", 0.0)

    def tearDown(self):
        self.db.close()

    def test_daily_report_feeds_the_sheet(self):
        self.db.create_sale_from_items("admin", [
            {"drug_id": self.drug["id"], "unit": "box", "qty": 1}], payment_method="wallet")
        day = date.today().isoformat()
        rep = self.db.report_daily(day)
        sales = [s for s in self.db.sales_on(day) if s.get("status") == "completed"]
        self.assertEqual(len(sales), 1)
        self.assertAlmostEqual(float(rep["total"]), 100.0, places=2)
        self.assertAlmostEqual(float(rep.get("wallet") or 0), 100.0, places=2)


if __name__ == "__main__":
    unittest.main()

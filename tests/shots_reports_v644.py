"""Screenshot the v6.44 extra-reports dialog, one PNG per report.

    python3 tests/shots_reports_v644.py /tmp/shots_b4 [/path/to/eg_drugs.csv]

Builds a throw-away database (never the real pharmacy.db) with a few real
catalog rows, a sale and a phone invoice, then grabs the dialog with each of
the five reports loaded.
"""
import os
import sys
import tempfile
import time

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

HERE = os.path.dirname(os.path.abspath(__file__))
SRC = os.path.abspath(os.path.join(HERE, ".."))
OUT = os.path.abspath(sys.argv[1] if len(sys.argv) > 1 else "/tmp/shots_b4")
CATALOG = sys.argv[2] if len(sys.argv) > 2 else ""
os.makedirs(OUT, exist_ok=True)
WORK = tempfile.mkdtemp(prefix="pe_shots_b4_")
os.chdir(WORK)
sys.path.insert(0, SRC)

from PySide6.QtWidgets import QApplication, QDialog  # noqa: E402
from qfluentwidgets import ComboBox  # noqa: E402

QAPP = QApplication.instance() or QApplication(sys.argv[:1])

import ui_dialogs  # noqa: E402

ui_dialogs.showinfo = lambda *a, **k: None
ui_dialogs.showwarning = lambda *a, **k: None
ui_dialogs.showerror = lambda *a, **k: None
ui_dialogs.askyesno = lambda *a, **k: False

import automation  # noqa: E402
import remote_monitor  # noqa: E402
automation.Automation.start = lambda self: None
remote_monitor.Monitor.start = lambda self: None

import main as M  # noqa: E402
from database import DB  # noqa: E402

WANTED = ("panadol extra", "augmentin 1 gm", "concor 5 mg", "cataflam 50",
          "flagyl 500", "zithromax 500")


def seed(db):
    rows = []
    if CATALOG and os.path.exists(CATALOG):
        import csv
        with open(CATALOG, encoding="utf-8-sig") as f:
            for r in csv.DictReader(f):
                name = (r.get("name") or "").strip().lower()
                if any(name.startswith(w) for w in WANTED):
                    try:
                        price = float(r.get("price") or 0)
                    except ValueError:
                        continue
                    if price <= 0:
                        continue
                    rows.append({"trade_en": r["name"].strip(),
                                 "trade_ar": (r.get("arabic") or "").strip(),
                                 "scientific": (r.get("active") or "").strip(),
                                 "company": (r.get("company") or "").strip(),
                                 "form": "Tablets", "strength": "",
                                 "buy_price": round(price * 0.8, 2),
                                 "sell_price": price,
                                 "barcode": (r.get("barcode") or "").strip(),
                                 "strips_per_box": 2, "tablets_per_strip": 10})
    if not rows:
        rows = [{"trade_en": "panadol extra 24 tablets", "trade_ar": "بنادول اكسترا",
                 "company": "glaxosmithkline", "buy_price": 27.0, "sell_price": 36.0,
                 "strips_per_box": 2, "tablets_per_strip": 12}]
    ids, seen = [], set()
    for r in rows:
        bc = (r.get("barcode") or "").strip()
        if bc and bc in seen:      # the catalog repeats a barcode across pack sizes
            r["barcode"] = ""
        seen.add(bc)
        r.setdefault("min_stock", 5)
        ids.append(db.add_drug(r))
    for did in ids:
        d = db.get_drug(did)
        per_box = max(1, int(d["strips_per_box"] or 1) * int(d["tablets_per_strip"] or 1))
        unit_buy = round(float(d["buy_price"] or 0) / per_box, 4) or 0.01
        db.conn.execute(
            "INSERT INTO batches (drug_id, batch_no, expiry, qty_units, buy_price_unit, created_at)"
            " VALUES (?,?,?,?,?,?)", (did, "B-2026", "2027-06-30", 3000, unit_buy, "2026-11-01T09:00:00"))
    db.conn.commit()
    return ids


KEEP = []


def shoot(dlg):
    dlg.show()
    QApplication.processEvents()
    combos = dlg.findChildren(ComboBox)
    rep = combos[0]
    names = {0: "10-customer-sales", 1: "11-sales-by-manufacturer",
             2: "12-item-movement", 3: "13-item-margin", 4: "14-pending-invoices"}
    for i in range(rep.count()):
        rep.setCurrentIndex(i)
        for _ in range(6):
            QApplication.processEvents()
            time.sleep(0.03)
        path = os.path.join(OUT, names.get(i, "report-%d" % i) + ".png")
        dlg.grab().save(path)
        print(path)
    KEEP.append(dlg)
    dlg.hide()
    return 0


QDialog.exec = shoot


def main():
    dbdir = tempfile.mkdtemp(prefix="pe_shots_b4_db_")
    db = DB(path=os.path.join(dbdir, "pharmacy.db"))
    ids = seed(db)
    db.set_actor("admin", "shots")
    db.open_shift("admin", 500.0)
    cust = db.add_customer("أحمد محمود")
    db.create_sale_from_items("admin", [
        {"drug_id": ids[0], "unit": "box", "qty": 2},
        {"drug_id": ids[1 % len(ids)], "unit": "box", "qty": 1},
    ], customer_id=cust, payment_method="cash", source="pc")
    db.create_sale_from_items("admin", [
        {"drug_id": ids[min(2, len(ids) - 1)], "unit": "box", "qty": 3},
    ], payment_method="cash", source="pc")
    db.create_sale_from_items("admin", [
        {"drug_id": ids[0], "unit": "box", "qty": 1},
    ], source="mobile", payment_method="cash")

    user = dict(db.conn.execute("SELECT * FROM users WHERE username='admin'").fetchone())
    app = M.App(db, user)
    app._live_timer.stop()
    try:
        app.stackedWidget.setAnimationEnabled(False)
    except Exception:
        pass
    app.hide()
    QApplication.processEvents()
    app.extra_reports_dialog()
    sys.stdout.flush()
    os._exit(0)


if __name__ == "__main__":
    main()

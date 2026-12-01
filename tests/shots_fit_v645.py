"""Render the main screens at the current display size, for the v6.45
text-fitting batch. Run it under two different xvfb screen sizes to compare.

    python3 tests/shots_fit_v645.py /tmp/fit_before_small /tmp/eg_drugs.csv
    xvfb-run -s "-screen 0 1024x600x24" python3 tests/shots_fit_v645.py OUT CATALOG
"""
import os
import sys
import tempfile
import time

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

HERE = os.path.dirname(os.path.abspath(__file__))
SRC = os.path.abspath(os.path.join(HERE, ".."))
OUT = os.path.abspath(sys.argv[1] if len(sys.argv) > 1 else "/tmp/fit_shots")
CATALOG = sys.argv[2] if len(sys.argv) > 2 else ""
os.makedirs(OUT, exist_ok=True)
WORK = tempfile.mkdtemp(prefix="pe_fit_")
os.chdir(WORK)
sys.path.insert(0, SRC)

from PySide6.QtWidgets import QApplication, QDialog  # noqa: E402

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
          "flagyl 500", "zithromax 500", "voltaren emulgel", "ventolin inhaler")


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
        if bc and bc in seen:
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
SHOTS = []


def grab(widget, name, width=None, height=None):
    widget.show()
    if width and height:
        widget.resize(width, height)
    for _ in range(8):
        QApplication.processEvents()
        time.sleep(0.04)
    path = os.path.join(OUT, name + ".png")
    widget.grab().save(path)
    SHOTS.append(path)
    print(path)
    return path


def auto_shot(dlg):
    dlg.show()
    QApplication.processEvents()
    for _ in range(6):
        QApplication.processEvents()
        time.sleep(0.04)
    path = os.path.join(OUT, "dlg-" + "".join(
        "_" if ch in '\\/:*?"<>| ' else ch for ch in (dlg.windowTitle() or "dialog"))[:60] + ".png")
    dlg.grab().save(path)
    SHOTS.append(path)
    print(path)
    KEEP.append(dlg)
    dlg.hide()
    return 0


QDialog.exec = auto_shot


def _win_size():
    raw = os.environ.get("FIT_SIZE", "").lower().replace("x", " ")
    parts = [int(x) for x in raw.split() if x.isdigit()]
    if len(parts) == 2:
        return parts[0], parts[1]
    return None, None


def main():
    WW, WH = _win_size()
    dbdir = tempfile.mkdtemp(prefix="pe_fit_db_")
    db = DB(path=os.path.join(dbdir, "pharmacy.db"))
    ids = seed(db)
    db.set_actor("admin", "shots")
    db.open_shift("admin", 500.0)
    cust = db.add_customer("أحمد محمود عبد الرحمن السيد")
    db.create_sale_from_items("admin", [
        {"drug_id": ids[0], "unit": "box", "qty": 2},
        {"drug_id": ids[1 % len(ids)], "unit": "box", "qty": 1},
    ], customer_id=cust, payment_method="cash", source="pc")
    db.create_sale_from_items("admin", [
        {"drug_id": ids[min(2, len(ids) - 1)], "unit": "box", "qty": 3},
    ], source="mobile", payment_method="cash")

    user = dict(db.conn.execute("SELECT * FROM users WHERE username='admin'").fetchone())
    app = M.App(db, user)
    app._live_timer.stop()
    try:
        app.stackedWidget.setAnimationEnabled(False)
    except Exception:
        pass
    print("screen:", QAPP.primaryScreen().size().width(), "x", QAPP.primaryScreen().size().height())
    app.goto_tab(0)
    grab(app, "01-dashboard", WW, WH)
    app.goto_tab(2)
    grab(app, "02-inventory", WW, WH)
    app.goto_tab(1)
    app.pos_add_drug(db.get_drug(ids[0]), "box", 2)
    app.refresh_pos_totals()
    grab(app, "03-pos", WW, WH)
    # tabs 5-7 crash the offscreen renderer while grabbing (qfluentwidgets
    # scroll-bar paint); they are not needed for this comparison
    for t in range(3, 5):
        try:
            app.goto_tab(t)
            QApplication.processEvents()
            grab(app, "04-tab%d" % t, WW, WH)
        except Exception as e:
            print("tab", t, "failed:", e)
    app.hide()
    QApplication.processEvents()
    app.extra_reports_dialog()
    sys.stdout.flush()
    os._exit(0)


if __name__ == "__main__":
    main()

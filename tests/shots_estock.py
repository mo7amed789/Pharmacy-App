"""Render the new / changed screens to PNG files (development tool).

    python3 tests/shots_estock.py /tmp/shots [/path/to/eg_drugs.csv]

It builds a throw-away database in a temp folder (never the real
pharmacy.db), fills it with a few real catalog rows, opens the real
PySide6 application off-screen and grabs each screen. Dialog titles
become the file names, so a screenshot can always be traced to a screen.
"""
import os
import shutil
import sys
import tempfile
import time

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

HERE = os.path.dirname(os.path.abspath(__file__))
SRC = os.path.abspath(os.path.join(HERE, ".."))
OUT = os.path.abspath(sys.argv[1] if len(sys.argv) > 1 else "/tmp/shots")
CATALOG = sys.argv[2] if len(sys.argv) > 2 else ""

WORK = tempfile.mkdtemp(prefix="pe_shots_")
os.makedirs(OUT, exist_ok=True)
for f in os.listdir(SRC):
    if f.endswith((".py", ".html", ".js", ".png", ".ico", ".json")):
        try:
            shutil.copy(os.path.join(SRC, f), os.path.join(WORK, f))
        except Exception:
            pass
for d in ("assets",):
    src_d = os.path.join(SRC, d)
    if os.path.isdir(src_d):
        shutil.copytree(src_d, os.path.join(WORK, d), dirs_exist_ok=True)
sys.path.insert(0, WORK)
os.chdir(WORK)

from PySide6.QtCore import Qt  # noqa: E402
from PySide6.QtWidgets import QApplication, QDialog, QScrollArea  # noqa: E402

QAPP = QApplication.instance() or QApplication(sys.argv[:1])

import ui_dialogs  # noqa: E402

# never block on a message box while shooting
ui_dialogs.showinfo = lambda *a, **k: None
ui_dialogs.showwarning = lambda *a, **k: None
ui_dialogs.showerror = lambda *a, **k: None
ui_dialogs.askyesno = lambda *a, **k: False
ui_dialogs.askstring = lambda *a, **k: ""

import automation  # noqa: E402
import remote_monitor  # noqa: E402
automation.Automation.start = lambda self: None
remote_monitor.Monitor.start = lambda self: None

import main as M  # noqa: E402
from database import DB  # noqa: E402

DRUGS = [
    # (trade_en, trade_ar, scientific, company, form, strength, buy, sell, strips, tabs, barcode)
    ("panadol extra 24 tablets", "بنادول اكسترا ٢٤ قرص", "paracetamol+ caffeine",
     "glaxosmithkline", "Tablets", "500mg", 27.0, 36.0, 2, 12, "6221000003295"),
    ("augmentin 1 gm 14 tablets", "اوجمنتين ١ جم ١٤ قرص", "amoxicillin+clavulanic acid",
     "glaxosmithkline", "Tablets", "1gm", 105.0, 130.0, 2, 7, "6223005440983"),
    ("concor 5 mg 30 tablets", "كونكور ٥ مجم ٣٠ قرص", "bisoprolol",
     "merck", "Tablets", "5mg", 42.0, 55.0, 3, 10, "6221000004520"),
    ("ventolin inhaler 100 mcg", "فنتولين بخاخ ١٠٠ ميكروجرام", "salbutamol",
     "glaxosmithkline", "Inhaler", "100mcg", 38.0, 48.0, 1, 1, "6221000001239"),
    ("cataflam 50 mg 20 tablets", "كاتافلام ٥٠ مجم ٢٠ قرص", "diclofenac potassium",
     "novartis", "Tablets", "50mg", 30.0, 40.0, 2, 10, "6221000008891"),
    ("flagyl 500 mg 20 tablets", "فلاجيل ٥٠٠ مجم ٢٠ قرص", "metronidazole",
     "sanofi", "Tablets", "500mg", 24.0, 32.0, 2, 10, "6221000003318"),
    ("zithromax 500 mg 3 tablets", "زيثروماكس ٥٠٠ مجم ٣ أقراص", "azithromycin",
     "pfizer", "Tablets", "500mg", 66.0, 82.0, 1, 3, "6221000005541"),
    ("voltaren emulgel 50 gm", "فولتارين جيل ٥٠ جم", "diclofenac diethylamine",
     "novartis", "Gel", "1%", 58.0, 72.0, 1, 1, "6221000006616"),
]


def seed(db):
    """Real catalog rows when a catalog CSV is given, else the short list."""
    rows = []
    if CATALOG and os.path.exists(CATALOG):
        import csv
        wanted = ("panadol extra", "augmentin 1 gm", "concor 5 mg", "ventolin inhaler",
                  "cataflam 50", "flagyl 500", "zithromax 500", "voltaren emulgel")
        with open(CATALOG, encoding="utf-8-sig") as f:
            for r in csv.DictReader(f):
                name = (r.get("name") or "").strip().lower()
                if any(name.startswith(w) for w in wanted):
                    try:
                        price = float(r.get("price") or 0)
                    except ValueError:
                        continue
                    if price <= 0:
                        continue
                    rows.append({
                        "trade_en": r["name"].strip(),
                        "trade_ar": (r.get("arabic") or "").strip(),
                        "scientific": (r.get("active") or "").strip(),
                        "company": (r.get("company") or "").strip(),
                        "form": "Tablets",
                        "strength": "",
                        "buy_price": round(price * 0.8, 2),
                        "sell_price": price,
                        "barcode": (r.get("barcode") or "").strip(),
                        "strips_per_box": 2, "tablets_per_strip": 10,
                    })
                    if len(rows) >= len(wanted):
                        break
    if not rows:
        for (en, ar, sci, co, form, strength, buy, sell, strips, tabs, bc) in DRUGS:
            rows.append({"trade_en": en, "trade_ar": ar, "scientific": sci, "company": co,
                         "form": form, "strength": strength, "buy_price": buy,
                         "sell_price": sell, "barcode": bc,
                         "strips_per_box": strips, "tablets_per_strip": tabs})
    ids = []
    for r in rows:
        r.setdefault("min_stock", 5)
        ids.append(db.add_drug(r))
    for did in ids:
        db.conn.execute(
            "INSERT INTO batches (drug_id, batch_no, expiry, qty_units, buy_price_unit, created_at)"
            " VALUES (?,?,?,?,?,?)", (did, "B-2026", "2027-06-30", 3000, 5.0, "2026-11-01T09:00:00"))
    db.conn.commit()
    return ids


def slug(title):
    bad = '\\/:*?"<>| '
    out = "".join("_" if ch in bad else ch for ch in (title or "screen"))
    return out.strip("_")[:80] or "screen"


SHOTS = []
KEEP = []


DIALOG_NAMES = (
    ("إيصال", "05-receipt-dosage-discount"),
    ("أماكن الأصناف", "06-locations-tree"),
    ("الجرعات", "07-dosages-master"),
    ("وحدات البيع", "09-units-dialog"),
    ("تعديل دواء", "08-drug-form-master"),
    ("إضافة دواء", "08-drug-form-master"),
)


def _dialog_name(title):
    for key, name in DIALOG_NAMES:
        if key in (title or ""):
            return name
    return slug(title)


def _auto_shot(dlg):
    dlg.show()
    QApplication.processEvents()
    for area in dlg.findChildren(QScrollArea):
        area.verticalScrollBar().setValue(area.verticalScrollBar().maximum())
    QApplication.processEvents()
    path = os.path.join(OUT, _dialog_name(dlg.windowTitle()) + ".png")
    dlg.grab().save(path)
    SHOTS.append(path)
    # keep the dialog alive and only hide it: closing it while Qt is still
    # painting the window behind it crashed the off-screen renderer
    KEEP.append(dlg)
    dlg.hide()
    return 0


QDialog.exec = _auto_shot


def grab(widget, name, width=1500, height=950):
    widget.show()
    widget.resize(width, height)
    for _ in range(8):
        QApplication.processEvents()
        time.sleep(0.04)
    path = os.path.join(OUT, name + ".png")
    widget.grab().save(path)
    SHOTS.append(path)
    return path


def main():
    dbdir = tempfile.mkdtemp(prefix="pe_shots_db_")
    db = DB(path=os.path.join(dbdir, "pharmacy.db"))
    ids = seed(db)
    # a little master data so the screens are not empty
    shelf = db.add_location("رف A")
    drawer = db.add_location("درج 2", parent_id=shelf)
    box = db.add_location("علبة 3", parent_id=drawer)
    db.add_location("رف B")
    db.add_location("درج 1", parent_id=None)
    for did in ids[:4]:
        db.conn.execute("UPDATE drugs SET location_id=? WHERE id=?", (drawer, did))
    for did in ids[4:6]:
        db.conn.execute("UPDATE drugs SET location_id=? WHERE id=?", (box, did))
    db.conn.commit()
    dos = db.add_dosage(code="D-12", name_ar="مرتين يومياً", name_en="Twice daily",
                        values_text="كل 12 ساعة\nكل 8 ساعات")
    db.add_dosage(code="D-8", name_ar="ثلاث مرات يومياً", name_en="Three times daily",
                  values_text="كل 8 ساعات")
    db.add_dosage(code="D-1", name_ar="مرة يومياً", name_en="Once daily",
                  values_text="مرة يومياً قبل النوم")
    db.conn.execute("UPDATE drugs SET dosage_id=?, dosage_value=? WHERE id=?",
                    (dos, "كل 12 ساعة", ids[0]))
    db.conn.commit()
    # v6.42: sale units with their own conversion factor and sell price,
    # derived from the drug's own pack so the numbers are consistent
    _d0 = db.get_drug(ids[0])
    _tabs = int(_d0["tablets_per_strip"] or 10)
    _strips = max(1, int(_d0["strips_per_box"] or 1))
    _per_box = _tabs * _strips
    _box_price = float(_d0["sell_price"] or 0)
    db.add_drug_unit(ids[0], "شريط", _tabs, round(_box_price / _strips, 2))
    db.add_drug_unit(ids[0], "علبة كبيرة (5 علب)", _per_box * 5, round(_box_price * 5 * 0.95, 2))
    db.add_drug_unit(ids[0], "كرتونة (12 علبة)", _per_box * 12, round(_box_price * 12 * 0.9, 2))
    db.set_actor("admin", "shots")
    db.open_shift("admin", 500.0)

    user = dict(db.conn.execute("SELECT * FROM users WHERE username='admin'").fetchone())
    app = M.App(db, user)
    app._live_timer.stop()
    try:
        app.stackedWidget.setAnimationEnabled(False)
    except Exception:
        pass
    app.goto_tab(0)
    grab(app, "01-dashboard")
    app.goto_tab(2)
    grab(app, "02-inventory-locations")

    # POS with the three discount fields + e-wallet, then the receipt
    app.goto_tab(1)
    app.pos_add_drug(db.get_drug(ids[0]), "box", 2)
    app.pos_add_drug(db.get_drug(ids[3]), "box", 1)
    # one line sold by the drug's own unit (a strip), at its own price
    _u = db.drug_units(ids[0])[0]
    app._fill_pos_units(db.get_drug(ids[0]))
    app.pos_add_drug(db.get_drug(ids[0]), "u:%d" % _u["id"], 3)
    _idx = [i for i in range(app.cb_pos_unit.count())
            if app.cb_pos_unit.itemData(i) == "u:%d" % _u["id"]]
    if _idx:
        app.cb_pos_unit.setCurrentIndex(_idx[0])
    app.e_disc_pct.setText("5")
    app.e_extra_discount.setText("2.5")
    for btn in app._pos_pay_group.buttons():
        if "محفظة" in btn.text():
            btn.setChecked(True)
    app.refresh_pos_totals()
    grab(app, "03-pos-discounts-wallet")
    app.pos_complete_sale()
    # hide the main window before the dialog grabs: repainting the POS table
    # behind a dialog while grabbing crashed the off-screen renderer
    app.hide()
    QApplication.processEvents()
    app.pos_show_receipt()

    # master-data dialogs
    app.locations_dialog()
    app.dosages_dialog()
    app.units_dialog(ids[0], db.get_drug(ids[0])["trade_en"])
    app.drug_dialog(drug=db.get_drug(ids[0]))

    for p in SHOTS:
        print(p)
    print("total:", len(SHOTS))
    # Qt objects are still alive; skip interpreter finalisation (it aborts)
    sys.stdout.flush()
    os._exit(0)


if __name__ == "__main__":
    main()

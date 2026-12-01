# -*- coding: utf-8 -*-
"""
Master-data screens (v6.41):
  - Item locations (أماكن الأصناف): a parent/child place tree
    (shelf / drawer / box) that every drug can be assigned to.
  - Dosages (الجرعات الدوائية): an Arabic + English dosage master
    with its own list of dosage values, picked per drug and printed
    on the receipt.

Both screens are opened from the Inventory tab. Nothing here touches
stock, prices or an existing invoice.
"""
from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QAbstractItemView,
    QDialog,
    QHBoxLayout,
    QHeaderView,
    QPlainTextEdit,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
)

from qfluentwidgets import (
    BodyLabel,
    CaptionLabel,
    ComboBox,
    EditableComboBox,
    LineEdit,
    PrimaryPushButton,
    PushButton,
    StrongBodyLabel,
    TableWidget,
)

import ui_dialogs as messagebox
import ui_theme
from app_helpers import money


class MasterDataMixin:
    """Mixed into the main window; uses self.db, self.pal, self.is_admin."""

    # =====================================================================
    # Item locations
    # =====================================================================
    def locations_dialog(self):
        if not self.is_admin:
            messagebox.showerror("صلاحيات", "أماكن الأصناف صلاحية مدير فقط", parent=self)
            return
        win = QDialog(self)
        win.setWindowTitle("📍 أماكن الأصناف")
        win.setLayoutDirection(Qt.RightToLeft)
        win.setStyleSheet(ui_theme.window_qss())
        ui_theme.fit_dialog_widget(win, 720, 560)
        lay = QVBoxLayout(win)
        lay.setContentsMargins(16, 14, 16, 14)
        lay.setSpacing(8)

        lay.addWidget(StrongBodyLabel("شجرة أماكن التخزين"))
        hint = CaptionLabel(
            "اعمل رفوفك وأدراجك هنا مرة واحدة، وبعدها اختار مكان كل صنف من شاشة الصنف. "
            "المكان اللي فيه أصناف أو أماكن فرعية لا يُحذف."
        )
        hint.setWordWrap(True)
        lay.addWidget(hint)

        tree = QTreeWidget()
        tree.setColumnCount(3)
        tree.setHeaderLabels(["المكان", "الكود", "عدد الأصناف"])
        tree.setLayoutDirection(Qt.RightToLeft)
        tree.setRootIsDecorated(True)
        tree.setAlternatingRowColors(True)
        tree.setSelectionMode(QAbstractItemView.SingleSelection)
        tree.setStyleSheet("QTreeWidget { border: 1px solid rgba(128,128,128,0.35); border-radius: 8px; }")
        hdr = tree.header()
        hdr.setSectionResizeMode(0, QHeaderView.Stretch)
        hdr.setSectionResizeMode(1, QHeaderView.ResizeToContents)
        hdr.setSectionResizeMode(2, QHeaderView.ResizeToContents)
        lay.addWidget(tree, 1)

        def rebuild(select_id=None):
            tree.clear()
            usage = self.db.location_usage()
            rows = self.db.locations(active_only=False)
            # two passes: the list is sorted by name, so a child can come
            # before its parent — attach only after every item exists
            items = {}
            for r in rows:
                # a depth prefix keeps the hierarchy readable in RTL,
                # where the indentation itself is drawn from the right
                it = QTreeWidgetItem([
                    r["name"] if not r.get("depth") else r["path"],
                    r["code"] or "—", str(usage.get(r["id"], 0)),
                ])
                it.setData(0, Qt.UserRole, r["id"])
                it.setToolTip(0, r["path"])
                items[r["id"]] = it
            for r in rows:
                parent = items.get(r["parent_id"]) if r["parent_id"] else None
                if parent is None:
                    tree.addTopLevelItem(items[r["id"]])
                else:
                    parent.addChild(items[r["id"]])
                if select_id and r["id"] == select_id:
                    tree.setCurrentItem(items[r["id"]])
            tree.expandAll()

        def selected():
            it = tree.currentItem()
            return it.data(0, Qt.UserRole) if it is not None else None

        def add_root():
            name = messagebox.askstring("مكان جديد", "اسم المكان الرئيسي (مثال: رف A):", parent=win)
            if not name:
                return
            try:
                new_id = self.db.add_location(name)
            except ValueError as e:
                messagebox.showerror("خطأ", str(e), parent=win)
                return
            rebuild(new_id)

        def add_child():
            pid = selected()
            if pid is None:
                messagebox.showinfo("تنبيه", "اختر المكان الأب أولاً", parent=win)
                return
            name = messagebox.askstring("مكان فرعي", "اسم المكان الفرعي (مثال: درج 2):", parent=win)
            if not name:
                return
            try:
                new_id = self.db.add_location(name, parent_id=pid)
            except ValueError as e:
                messagebox.showerror("خطأ", str(e), parent=win)
                return
            rebuild(new_id)

        def rename():
            lid = selected()
            if lid is None:
                messagebox.showinfo("تنبيه", "اختر مكاناً أولاً", parent=win)
                return
            cur = [r for r in self.db.locations(active_only=False) if r["id"] == lid]
            name = messagebox.askstring(
                "تعديل المكان", "اسم المكان:", initialvalue=(cur[0]["name"] if cur else ""), parent=win)
            if not name:
                return
            try:
                self.db.update_location(lid, name=name)
            except ValueError as e:
                messagebox.showerror("خطأ", str(e), parent=win)
                return
            rebuild(lid)

        def delete():
            lid = selected()
            if lid is None:
                messagebox.showinfo("تنبيه", "اختر مكاناً أولاً", parent=win)
                return
            if not messagebox.askyesno("حذف مكان", "حذف هذا المكان؟ لا يمكن التراجع.", parent=win):
                return
            try:
                self.db.delete_location(lid)
            except ValueError as e:
                messagebox.showerror("لا يمكن الحذف", str(e), parent=win)
                return
            rebuild()

        btns = QHBoxLayout()
        btns.setSpacing(8)
        for text, fn, prim in (
            ("➕ مكان رئيسي", add_root, True),
            ("↳ مكان فرعي للمحدد", add_child, False),
            ("✏️ تعديل الاسم", rename, False),
            ("🗑 حذف", delete, False),
        ):
            b = PrimaryPushButton(text) if prim else PushButton(text)
            b.clicked.connect(fn)
            btns.addWidget(b)
        btns.addStretch(1)
        lay.addLayout(btns)

        b_close = PushButton("إغلاق")
        b_close.clicked.connect(win.accept)
        lay.addWidget(b_close, 0, Qt.AlignLeft)

        rebuild()
        win.exec()

    # =====================================================================
    # Dosages
    # =====================================================================
    def dosages_dialog(self):
        if not self.is_admin:
            messagebox.showerror("صلاحيات", "الجرعات الدوائية صلاحية مدير فقط", parent=self)
            return
        win = QDialog(self)
        win.setWindowTitle("💊 الجرعات الدوائية")
        win.setLayoutDirection(Qt.RightToLeft)
        win.setStyleSheet(ui_theme.window_qss())
        ui_theme.fit_dialog_widget(win, 860, 580)
        lay = QVBoxLayout(win)
        lay.setContentsMargins(16, 14, 16, 14)
        lay.setSpacing(8)

        lay.addWidget(StrongBodyLabel("جدول الجرعات (عربي / إنجليزي + قيم الجرعة)"))
        hint = CaptionLabel(
            "كل جرعة لها اسم عربي وإنجليزي وقائمة قيم (مثال: «كل 12 ساعة» و«كل 8 ساعات»). "
            "بتختار الجرعة والقيمة على الصنف، وبتطبع على الإيصال."
        )
        hint.setWordWrap(True)
        lay.addWidget(hint)

        tree = TableWidget()
        ui_theme.configure_table(
            tree, ("الكود", "الاسم العربي", "الاسم الإنجليزي", "قيم الجرعة"),
            (110, 220, 220, 300), stretch_cols=(3,), min_height=260)
        lay.addWidget(tree, 1)

        rows_cache = {"rows": []}

        def refresh(select_id=None):
            rows = self.db.dosages()
            rows_cache["rows"] = rows
            ui_theme.set_table_rows(tree, [
                (r["code"] or "—", r["name_ar"] or "—", r["name_en"] or "—",
                 " • ".join([v for v in (r["values_text"] or "").split("\n") if v.strip()]) or "—")
                for r in rows
            ])
            if select_id:
                for i, r in enumerate(rows):
                    if r["id"] == select_id:
                        tree.selectRow(i)
                        break

        def selected():
            idx = ui_theme.selected_row_index(tree)
            rows = rows_cache["rows"]
            if idx is None or idx >= len(rows):
                return None
            return rows[idx]

        def form(dosage=None):
            dlg = QDialog(win)
            dlg.setWindowTitle("تعديل جرعة" if dosage else "جرعة جديدة")
            dlg.setLayoutDirection(Qt.RightToLeft)
            dlg.setStyleSheet(ui_theme.window_qss())
            ui_theme.fit_dialog_widget(dlg, 460, 430)
            f = QVBoxLayout(dlg)
            f.setContentsMargins(16, 14, 16, 14)
            f.setSpacing(6)
            f.addWidget(CaptionLabel("الكود (اختياري):"))
            e_code = LineEdit()
            e_code.setText((dosage or {}).get("code", "") if dosage else "")
            f.addWidget(e_code)
            f.addWidget(CaptionLabel("الاسم العربي *:"))
            e_ar = LineEdit()
            e_ar.setText((dosage or {}).get("name_ar", "") if dosage else "")
            f.addWidget(e_ar)
            f.addWidget(CaptionLabel("الاسم الإنجليزي:"))
            e_en = LineEdit()
            e_en.setText((dosage or {}).get("name_en", "") if dosage else "")
            f.addWidget(e_en)
            f.addWidget(CaptionLabel("قيم الجرعة — كل قيمة في سطر:"))
            e_vals = QPlainTextEdit()
            e_vals.setPlaceholderText("كل 12 ساعة\nكل 8 ساعات\nمرة يومياً")
            if dosage:
                e_vals.setPlainText(dosage.get("values_text") or "")
            f.addWidget(e_vals, 1)

            def save():
                try:
                    if dosage:
                        self.db.update_dosage(
                            dosage["id"], code=e_code.text(), name_ar=e_ar.text(),
                            name_en=e_en.text(), values_text=e_vals.toPlainText().strip())
                        new_id = dosage["id"]
                    else:
                        new_id = self.db.add_dosage(
                            code=e_code.text(), name_ar=e_ar.text(),
                            name_en=e_en.text(), values_text=e_vals.toPlainText().strip())
                except ValueError as e:
                    messagebox.showerror("خطأ", str(e), parent=dlg)
                    return
                dlg.accept()
                refresh(new_id)

            b = PrimaryPushButton("💾 حفظ")
            b.clicked.connect(save)
            f.addWidget(b)
            dlg.exec()

        def add():
            form(None)

        def edit():
            row = selected()
            if not row:
                messagebox.showinfo("تنبيه", "اختر جرعة أولاً", parent=win)
                return
            form(row)

        def delete():
            row = selected()
            if not row:
                messagebox.showinfo("تنبيه", "اختر جرعة أولاً", parent=win)
                return
            if not messagebox.askyesno("حذف جرعة", "حذف هذه الجرعة؟", parent=win):
                return
            try:
                self.db.delete_dosage(row["id"])
            except ValueError as e:
                messagebox.showerror("لا يمكن الحذف", str(e), parent=win)
                return
            refresh()

        btns = QHBoxLayout()
        btns.setSpacing(8)
        b_add = PrimaryPushButton("➕ جرعة جديدة")
        b_add.clicked.connect(add)
        b_edit = PushButton("✏️ تعديل المحدد")
        b_edit.clicked.connect(edit)
        b_del = PushButton("🗑 حذف")
        b_del.clicked.connect(delete)
        for b in (b_add, b_edit, b_del):
            btns.addWidget(b)
        btns.addStretch(1)
        lay.addLayout(btns)

        b_close = PushButton("إغلاق")
        b_close.clicked.connect(win.accept)
        lay.addWidget(b_close, 0, Qt.AlignLeft)

        refresh()
        win.exec()

    # =====================================================================
    # Sale units with their own conversion and price (v6.42)
    # =====================================================================
    def units_dialog(self, drug_id, drug_name=""):
        """The drug's own sale units: a name, a conversion factor (how many
        smallest units it holds) and its own sell price. A drug with no rows
        here keeps the old box / strip / pill split, unchanged."""
        if not self.is_admin:
            messagebox.showerror("صلاحيات", "وحدات البيع صلاحية مدير فقط", parent=self)
            return
        if not drug_id:
            messagebox.showinfo("تنبيه", "احفظ الصنف أولاً ثم أضف وحداته", parent=self)
            return
        win = QDialog(self)
        win.setWindowTitle("وحدات البيع — %s" % (drug_name or drug_id))
        win.setLayoutDirection(Qt.RightToLeft)
        win.setStyleSheet(ui_theme.window_qss())
        ui_theme.fit_dialog_widget(win, 820, 540)
        lay = QVBoxLayout(win)
        lay.setContentsMargins(16, 14, 16, 14)
        lay.setSpacing(8)

        lay.addWidget(StrongBodyLabel("وحدات البيع الخاصة بالصنف (كبيرة / وسطى / صغيرة)"))
        hint = CaptionLabel(
            "معامل التحويل = عدد الوحدات الصغرى داخل الوحدة (مثال: علبة فيها 20 حبة → 20، "
            "شريط فيه 10 حبات → 10). لكل وحدة سعر بيعها المستقل، والمخزون يتخصم بالسعر "
            "والوحدات الصغرى. الصنف اللي مفيش له وحدات هنا يفضل زي ما هو: علبة/شريط/حبة."
        )
        hint.setWordWrap(True)
        lay.addWidget(hint)

        tree = TableWidget()
        ui_theme.configure_table(
            tree, ("الوحدة", "معامل التحويل", "الوحدات الصغرى", "سعر البيع"),
            (240, 140, 150, 160), stretch_cols=(0,), min_height=220)
        lay.addWidget(tree, 1)

        rows_cache = {"rows": []}

        def refresh(select_id=None):
            rows = self.db.drug_units(drug_id)
            rows_cache["rows"] = rows
            ui_theme.set_table_rows(tree, [
                (r["name"] or "—", str(r["factor"]),
                 "%d وحدة" % int(r["factor"] or 0), money(r["sell_price"]))
                for r in rows
            ])
            if select_id:
                for i, r in enumerate(rows):
                    if r["id"] == select_id:
                        tree.selectRow(i)
                        break

        def selected():
            idx = ui_theme.selected_row_index(tree)
            rows = rows_cache["rows"]
            if idx is None or idx >= len(rows):
                return None
            return rows[idx]

        def form(unit=None):
            dlg = QDialog(win)
            dlg.setWindowTitle("تعديل وحدة" if unit else "وحدة جديدة")
            dlg.setLayoutDirection(Qt.RightToLeft)
            dlg.setStyleSheet(ui_theme.window_qss())
            ui_theme.fit_dialog_widget(dlg, 460, 330)
            f = QVBoxLayout(dlg)
            f.setContentsMargins(16, 14, 16, 14)
            f.setSpacing(6)
            f.addWidget(CaptionLabel("اسم الوحدة * (مثال: كرتونة / علبة كبيرة / شريط):"))
            e_name = LineEdit()
            e_name.setText((unit or {}).get("name", "") if unit else "")
            f.addWidget(e_name)
            f.addWidget(CaptionLabel("معامل التحويل (عدد الوحدات الصغرى داخلها) *:"))
            e_factor = LineEdit()
            e_factor.setText(str((unit or {}).get("factor", 1)) if unit else "1")
            f.addWidget(e_factor)
            f.addWidget(CaptionLabel("سعر بيع الوحدة (ج.م) — صفر يعني يُحسب من سعر العلبة:"))
            e_price = LineEdit()
            e_price.setText("%.2f" % float((unit or {}).get("sell_price") or 0))
            f.addWidget(e_price)

            def save():
                try:
                    if unit:
                        self.db.update_drug_unit(unit["id"], name=e_name.text(),
                                                 factor=e_factor.text(),
                                                 sell_price=e_price.text())
                        new_id = unit["id"]
                    else:
                        new_id = self.db.add_drug_unit(drug_id, e_name.text(),
                                                       e_factor.text(), e_price.text())
                except ValueError as e:
                    messagebox.showerror("خطأ", str(e), parent=dlg)
                    return
                dlg.accept()
                refresh(new_id)

            b = PrimaryPushButton("💾 حفظ")
            b.clicked.connect(save)
            f.addWidget(b)
            dlg.exec()

        def add():
            form(None)

        def edit():
            row = selected()
            if not row:
                messagebox.showinfo("تنبيه", "اختر وحدة أولاً", parent=win)
                return
            form(row)

        def delete():
            row = selected()
            if not row:
                messagebox.showinfo("تنبيه", "اختر وحدة أولاً", parent=win)
                return
            if not messagebox.askyesno("حذف وحدة", "حذف هذه الوحدة؟ الفواتير القديمة تحتفظ باسمها.", parent=win):
                return
            try:
                self.db.delete_drug_unit(row["id"])
            except ValueError as e:
                messagebox.showerror("لا يمكن الحذف", str(e), parent=win)
                return
            refresh()

        btns = QHBoxLayout()
        btns.setSpacing(8)
        b_add = PrimaryPushButton("➕ وحدة جديدة")
        b_add.clicked.connect(add)
        b_edit = PushButton("✏️ تعديل المحدد")
        b_edit.clicked.connect(edit)
        b_del = PushButton("🗑 حذف")
        b_del.clicked.connect(delete)
        for b in (b_add, b_edit, b_del):
            btns.addWidget(b)
        btns.addStretch(1)
        lay.addLayout(btns)

        b_close = PushButton("إغلاق")
        b_close.clicked.connect(win.accept)
        lay.addWidget(b_close, 0, Qt.AlignLeft)

        refresh()
        win.exec()

    # =====================================================================
    # Drug form fields: place + dosage
    # =====================================================================
    def add_master_fields(self, form, drug=None):
        """Add the place / dosage controls to the drug form and return a
        dict whose "values" callable yields the three fields to save."""
        locs = self.db.locations()
        form.addWidget(CaptionLabel("مكان الصنف (رف / درج):"))
        loc_row = QHBoxLayout()
        cb_loc = ComboBox()
        cb_loc.addItem("بدون مكان")
        loc_ids = [None] + [r["id"] for r in locs]
        for r in locs:
            cb_loc.addItem(("    " * r["depth"]) + r["path"])
        cur_loc = (drug or {}).get("location_id")
        cb_loc.setCurrentIndex(loc_ids.index(cur_loc) if cur_loc in loc_ids else 0)
        loc_row.addWidget(cb_loc, 1)
        b_locs = PushButton("إدارة الأماكن")
        b_locs.clicked.connect(self.locations_dialog)
        loc_row.addWidget(b_locs)
        form.addLayout(loc_row)

        dos_list = self.db.dosages()
        form.addWidget(CaptionLabel("الجرعة الدوائية:"))
        dos_row = QHBoxLayout()
        cb_dos = ComboBox()
        cb_dos.addItem("بدون جرعة")
        dos_ids = [None] + [d["id"] for d in dos_list]
        for d in dos_list:
            cb_dos.addItem(d["name_ar"] or d["name_en"])
        cur_dos = (drug or {}).get("dosage_id")
        cb_dos.setCurrentIndex(dos_ids.index(cur_dos) if cur_dos in dos_ids else 0)
        dos_row.addWidget(cb_dos, 1)
        b_dos = PushButton("إدارة الجرعات")
        b_dos.clicked.connect(self.dosages_dialog)
        dos_row.addWidget(b_dos)
        form.addLayout(dos_row)

        form.addWidget(CaptionLabel("قيمة الجرعة (تظهر على الإيصال):"))
        cb_val = EditableComboBox()
        cb_val.setPlaceholderText("اختر قيمة أو اكتبها")

        def fill_values(*_a):
            idx = cb_dos.currentIndex()
            did = dos_ids[idx] if 0 <= idx < len(dos_ids) else None
            keep = cb_val.currentText()
            cb_val.clear()
            if did:
                cb_val.addItems(self.db.dosage_values(did))
            if keep:
                cb_val.setText(keep)

        cb_dos.currentIndexChanged.connect(fill_values)
        if drug and drug.get("dosage_value"):
            cb_val.setText(drug["dosage_value"])
        fill_values()
        form.addWidget(cb_val)

        # v6.42: the drug's own sale units (large / middle / small), each
        # with its own conversion factor and its own sell price.
        units_row = QHBoxLayout()
        b_units = PushButton("وحدات البيع (كبيرة / وسطى / صغيرة)")
        units_lbl = CaptionLabel("")
        units_row.addWidget(b_units, 1)
        units_row.addWidget(units_lbl)
        form.addLayout(units_row)

        def refresh_units_lbl():
            did = (drug or {}).get("id")
            n = len(self.db.drug_units(did)) if did else 0
            units_lbl.setText(
                ("عدد الوحدات: %d" % n) if n
                else "بدون وحدات مخصصة — البيع بالعلبة / الشريط / الحبة")

        def open_units():
            did = (drug or {}).get("id")
            if not did:
                messagebox.showinfo("تنبيه", "احفظ الصنف أولاً ثم أضف وحداته", parent=None)
                return
            self.units_dialog(did, (drug or {}).get("trade_en") or "")
            refresh_units_lbl()

        b_units.clicked.connect(open_units)
        refresh_units_lbl()

        def values():
            li = cb_loc.currentIndex()
            di = cb_dos.currentIndex()
            return {
                "location_id": loc_ids[li] if 0 <= li < len(loc_ids) else None,
                "dosage_id": dos_ids[di] if 0 <= di < len(dos_ids) else None,
                "dosage_value": cb_val.currentText().strip(),
            }

        return {"location": cb_loc, "dosage": cb_dos, "value": cb_val, "values": values}

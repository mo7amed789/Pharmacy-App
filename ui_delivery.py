# -*- coding: utf-8 -*-
"""v6.69 — تاب الدليفري (الدفعة أ): سجلات السواقين + لستة الطلبات.

الدفعات الجاية بتضيف: طلب جديد + لصق رسالة الواتساب + إيصال 80مم بالـQR،
زرار «تم التحضير»، صفحة السواق على الموبايل، والفاتورة/المرتجع/التسوية.

كل اللي هنا بيقرا ويكتب في جداول delivery_* بس. مفيش أي لمسة على
sales / sale_returns / shifts من التاب ده.
"""
import os

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QComboBox, QDialog, QHBoxLayout, QInputDialog, QLabel, QVBoxLayout, QWidget,
)

from qfluentwidgets import (
    CaptionLabel, CardWidget, CheckBox, ComboBox, LineEdit, PrimaryPushButton,
    PushButton, SearchLineEdit, StrongBodyLabel, TableWidget, BodyLabel,
)

import delivery
import ui_theme
from app_helpers import ar_date, money, safe_float  # noqa: F401


class DeliveryTabsMixin:
    """تاب «🛵 الدليفري» — الطلبات والسواقين."""

    # ------------------------------------------------------------ بناء التاب
    def build_delivery(self, outer=None):
        container = outer or self._tab_widgets[10]
        outer_lay = QVBoxLayout(container)
        outer_lay.setContentsMargins(0, 0, 0, 0)
        scroll, _inner, tab = ui_theme.make_scroll_page("dlvInner")
        outer_lay.addWidget(scroll)

        # ---------- الطلبات
        top_card = CardWidget()
        top = QHBoxLayout(top_card)
        top.setContentsMargins(12, 10, 12, 10)
        top.setSpacing(8)
        top.addWidget(StrongBodyLabel("الطلبات:"))
        self.cb_dlv_status = ComboBox()
        self.cb_dlv_status.addItem("الكل", userData="")
        for k in ("new", "preparing", "ready", "out", "delivered", "refused", "cancelled"):
            self.cb_dlv_status.addItem(delivery.AR_STATUS[k], userData=k)
        self.cb_dlv_status.currentIndexChanged.connect(lambda _i: self.dlv_refresh())
        top.addWidget(self.cb_dlv_status)
        b_ref = PushButton("🔄 تحديث")
        b_ref.clicked.connect(self.dlv_refresh)
        top.addWidget(b_ref)
        top.addStretch(1)
        self.lbl_dlv_count = CaptionLabel("")
        top.addWidget(self.lbl_dlv_count)
        tab.addWidget(top_card)

        self.tree_dlv = TableWidget()
        ui_theme.configure_table(
            self.tree_dlv,
            ("رقم الطلبية", "الوقت", "العميل", "الهاتف", "المنطقة", "الحالة",
             "السواق", "الإجمالي"),
            (205, 95, 140, 140, 105, 110, 115, 118),
            stretch_cols=(2,), min_height=260)
        tab.addWidget(self.tree_dlv, 1)

        # ---------- السواقين
        drv_card = CardWidget()
        drv = QVBoxLayout(drv_card)
        drv.setContentsMargins(12, 10, 12, 10)
        drv.setSpacing(6)
        head = QHBoxLayout()
        head.addWidget(StrongBodyLabel("السواقين:"))
        b_add = PrimaryPushButton("➕ سواق جديد")
        b_add.clicked.connect(self.dlv_add_driver)
        b_code = PushButton("🔑 تغيير الكود")
        b_code.clicked.connect(self.dlv_change_code)
        b_float = PushButton("💰 العهدة")
        b_float.clicked.connect(self.dlv_set_float)
        b_act = PushButton("⏸ إيقاف / تشغيل")
        b_act.clicked.connect(self.dlv_toggle_active)
        head.addStretch(1)
        for b in (b_add, b_code, b_float, b_act):
            head.addWidget(b)
        drv.addLayout(head)
        drv.addWidget(CaptionLabel(
            "الاسم المستعار هو اللي بيظهر في الفواتير والتقارير. الكود بيتكتب كل مرة "
            "السواق يستلم طلبية — تغييره بيوقف القديم على طول، والتغيير بيتسجل في اللوج."))
        self.tree_drv = TableWidget()
        ui_theme.configure_table(
            self.tree_drv, ("#", "الاسم الحقيقي", "الاسم المستعار", "الموبايل",
                            "الكود", "العهدة", "الحالة"),
            (45, 150, 120, 140, 65, 110, 110), stretch_cols=(1,), min_height=200)
        drv.addWidget(self.tree_drv, 1)
        tab.addWidget(drv_card)

        # ---------- إعدادات الدليفري
        set_card = CardWidget()
        sl = QVBoxLayout(set_card)
        sl.setContentsMargins(12, 10, 12, 10)
        sl.setSpacing(6)
        sl.addWidget(StrongBodyLabel("إعدادات الدليفري (للصيدلية دي):"))
        row1 = QHBoxLayout()
        self.chk_dlv_enabled = CheckBox("الدليفري مفعّل")
        self.chk_dlv_enabled.stateChanged.connect(lambda _s: self.dlv_save_settings())
        row1.addWidget(self.chk_dlv_enabled)
        row1.addSpacing(16)
        row1.addWidget(BodyLabel("رسوم التوصيل الافتراضية:"))
        self.e_dlv_fee = LineEdit()
        self.e_dlv_fee.setFixedWidth(90)
        self.e_dlv_fee.editingFinished.connect(self.dlv_save_settings)
        row1.addWidget(self.e_dlv_fee)
        row1.addSpacing(16)
        row1.addWidget(BodyLabel("مقاس الإيصال:"))
        self.cb_dlv_slip = ComboBox()
        self.cb_dlv_slip.addItem("80 مم", userData="80mm")
        self.cb_dlv_slip.addItem("A4", userData="a4")
        self.cb_dlv_slip.currentIndexChanged.connect(lambda _i: self.dlv_save_settings())
        row1.addWidget(self.cb_dlv_slip)
        row1.addStretch(1)
        sl.addLayout(row1)
        self.lbl_dlv_hint = CaptionLabel("")
        sl.addWidget(self.lbl_dlv_hint)
        tab.addWidget(set_card)

        self.dlv_load_settings()
        self.dlv_refresh()

    # ------------------------------------------------------------ إعدادات
    def dlv_load_settings(self):
        try:
            self.chk_dlv_enabled.blockSignals(True)
            self.chk_dlv_enabled.setChecked(delivery.enabled(self.db))
            self.chk_dlv_enabled.blockSignals(False)
            fee = delivery.default_fee(self.db)
            self.e_dlv_fee.setText("%.2f" % fee if fee else "0")
            idx = self.cb_dlv_slip.findData(delivery.slip_size(self.db))
            if idx >= 0:
                self.cb_dlv_slip.blockSignals(True)
                self.cb_dlv_slip.setCurrentIndex(idx)
                self.cb_dlv_slip.blockSignals(False)
            self.lbl_dlv_hint.setText(
                "التوصيل مجاني دلوقتي — سيبه 0 ومفيش سطر رسوم هيظهر في أي فاتورة أو إيصال."
                if fee <= 0 else
                "رسوم التوصيل بتتحسب دخل للصيدلية وسطر لوحدها في الفاتورة.")
        except Exception as e:
            if hasattr(self, "lbl_dlv_hint"):
                self.lbl_dlv_hint.setText("تعذر تحميل الإعدادات: %s" % e)

    def dlv_save_settings(self):
        try:
            self.db.set_setting(delivery.K_ENABLED,
                                "1" if self.chk_dlv_enabled.isChecked() else "0")
            fee = safe_float(self.e_dlv_fee.text())
            if fee < 0:
                fee = 0
            self.db.set_setting(delivery.K_FEE, "%.2f" % fee)
            slip = self.cb_dlv_slip.currentData() or "80mm"
            self.db.set_setting(delivery.K_SLIP, slip)
            self.dlv_load_settings()
        except Exception as e:
            self.lbl_dlv_hint.setText("تعذر الحفظ: %s" % e)

    # ------------------------------------------------------------ الطلبات
    def dlv_refresh(self):
        if not hasattr(self, "tree_dlv"):
            return
        st = self.cb_dlv_status.currentData() if hasattr(self, "cb_dlv_status") else ""
        rows = delivery.list_orders(self.db, status=st or None)
        drv_names = {d["id"]: delivery.display_name(d)
                     for d in delivery.list_drivers(self.db, active_only=False)}
        out = []
        for o in rows:
            out.append((
                o["order_no"],
                (o["entered_at"] or "")[5:16],
                o["customer_name"] or "",
                o["phone"] or "",
                o["area"] or "",
                delivery.AR_STATUS.get(o["status"], o["status"]),
                drv_names.get(o["driver_id"], ""),
                money(o["total"]),
            ))
        ui_theme.set_table_rows(self.tree_dlv, out)
        if hasattr(self, "lbl_dlv_count"):
            self.lbl_dlv_count.setText("%d طلبية" % len(out))
        self.dlv_refresh_drivers()

    def dlv_refresh_drivers(self):
        if not hasattr(self, "tree_drv"):
            return
        rows = delivery.list_drivers(self.db, active_only=False)
        ui_theme.set_table_rows(self.tree_drv, [
            (d["id"], d["full_name"], d["alias"] or "—", d["phone"] or "",
             d["code"], money(d["cash_float"]),
             "شغّال" if d["active"] else "موقوف")
            for d in rows])

    def _dlv_selected_driver(self):
        idx = ui_theme.selected_row_index(self.tree_drv)
        rows = delivery.list_drivers(self.db, active_only=False)
        if idx is None or idx >= len(rows):
            self._dlv_info("اختر سواق الأول من الجدول.")
            return None
        return rows[idx]

    def _dlv_info(self, msg, title="تنبيه"):
        from PySide6.QtWidgets import QMessageBox
        QMessageBox.information(self, title, msg)

    def _dlv_err(self, msg):
        from PySide6.QtWidgets import QMessageBox
        QMessageBox.showerror(self, "خطأ", msg)

    def dlv_add_driver(self):
        win = QDialog(self)
        win.setWindowTitle("سواق جديد")
        win.setLayoutDirection(Qt.RightToLeft)
        win.setStyleSheet(ui_theme.window_qss())
        lay = QVBoxLayout(win)
        lay.setContentsMargins(18, 14, 18, 14)
        lay.setSpacing(8)
        ents = {}
        for key, lbl in (("full_name", "الاسم الحقيقي *"), ("alias", "الاسم المستعار"),
                         ("phone", "الموبايل"), ("cash_float", "العهدة اللي معاه (ج.م)"),
                         ("code", "الكود (سيبه فاضي والنظام يولّد واحد)")):
            lay.addWidget(CaptionLabel(lbl))
            e = LineEdit()
            lay.addWidget(e)
            ents[key] = e

        def save():
            try:
                code = ents["code"].text().strip()
                did = delivery.add_driver(
                    self.db, ents["full_name"].text(), ents["alias"].text(),
                    ents["phone"].text(), safe_float(ents["cash_float"].text()),
                    code=code or None, user=self.username)
            except ValueError as e:
                self._dlv_err(str(e))
                return
            d = delivery.get_driver(self.db, did)
            win.accept()
            self.dlv_refresh_drivers()
            self._dlv_info("تمت إضافة السواق.\nالكود بتاعه: %s\n\n"
                           "الكود ده هو اللي بيكتبه كل مرة يستلم طلبية." % d["code"],
                           title="تم")

        b = PrimaryPushButton("حفظ")
        b.clicked.connect(save)
        lay.addWidget(b)
        ui_theme.fit_dialog_widget(win, 420, 400)
        win.exec()

    def dlv_change_code(self):
        d = self._dlv_selected_driver()
        if not d:
            return
        code, ok = QInputDialog.getText(
            self, "تغيير كود السواق",
            "الكود الجديد لـ %s (أرقام، سيبه فاضي والنظام يولّد واحد):" % delivery.display_name(d))
        if not ok:
            return
        try:
            new = delivery.set_driver_code(self.db, d["id"], code.strip() or None,
                                           user=self.username)
        except ValueError as e:
            self._dlv_err(str(e))
            return
        self.dlv_refresh_drivers()
        self._dlv_info("الكود اتغير.\nالجديد: %s\nالقديم وقف على طول." % new, title="تم")

    def dlv_set_float(self):
        d = self._dlv_selected_driver()
        if not d:
            return
        val, ok = QInputDialog.getDouble(
            self, "عهدة السواق",
            "العهدة اللي مع %s (ج.م):" % delivery.display_name(d),
            float(d["cash_float"] or 0), 0, 100000, 2)
        if not ok:
            return
        self.db.conn.execute("UPDATE delivery_drivers SET cash_float=? WHERE id=?",
                             (float(val), d["id"]))
        self.db.conn.commit()
        if hasattr(self.db, "audit"):
            self.db.audit(self.username, "delivery_driver_float",
                          "%s=%.2f" % (d["full_name"], val))
        self.dlv_refresh_drivers()

    def dlv_toggle_active(self):
        d = self._dlv_selected_driver()
        if not d:
            return
        delivery.set_driver_active(self.db, d["id"], not bool(d["active"]),
                                   user=self.username)
        self.dlv_refresh_drivers()

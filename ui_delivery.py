# -*- coding: utf-8 -*-
"""v6.69 — تاب الدليفري (الدفعة أ): سجلات السواقين + لستة الطلبات.

الدفعات الجاية بتضيف: طلب جديد + إيصال 80مم بالـQR،
زرار «تم التحضير»، صفحة السواق على الموبايل، والفاتورة/المرتجع/التسوية.

كل اللي هنا بيقرا ويكتب في جداول delivery_* بس. مفيش أي لمسة على
sales / sale_returns / shifts من التاب ده.
"""
import os

from PySide6.QtCore import Qt, QTimer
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
import ui_failures


class DeliveryTabsMixin:
    """تاب «🛵 الدليفري» — الطلبات والسواقين."""

    # ------------------------------------------------------------ بناء التاب
    def build_delivery(self, outer=None):
        container = outer or self._tab_widgets[10]
        outer_lay = QVBoxLayout(container)
        outer_lay.setContentsMargins(0, 0, 0, 0)
        scroll, _inner, tab = ui_theme.make_scroll_page("dlvInner")
        outer_lay.addWidget(scroll)

        _hdr, _ = ui_theme.page_header(
            "الدليفري",
            "طلبات جديدة ← تحضير ← خروج ← تسليم، وكل طلب ليه إيصاله.",
        )
        tab.addWidget(_hdr)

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
        b_new = PrimaryPushButton("➕ طلب جديد")
        b_new.clicked.connect(self.dlv_new_order)
        top.addWidget(b_new)
        b_prep = PushButton("✅ تم التحضير")
        b_prep.clicked.connect(self.dlv_mark_prepared)
        top.addWidget(b_prep)
        b_slip = PushButton("🖨️ إيصال الطلبية")
        b_slip.clicked.connect(self.dlv_print_selected)
        top.addWidget(b_slip)
        b_detail = PushButton("👁 تفاصيل الطلبية")
        b_detail.clicked.connect(self.dlv_order_detail)
        top.addWidget(b_detail)
        b_done = PushButton("✔ تم التسليم")
        b_done.clicked.connect(self.dlv_mark_delivered)
        top.addWidget(b_done)
        b_ref2 = PushButton("↩ مرتجع")
        b_ref2.clicked.connect(self.dlv_mark_refused)
        top.addWidget(b_ref2)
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
             "حضّرها", "السواق", "القبول", "الإجمالي"),
            (195, 90, 120, 130, 95, 100, 100, 95, 120, 105),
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
        b_branch = PushButton("🏥 الفرع")
        b_branch.clicked.connect(self.dlv_set_driver_branch)
        b_act = PushButton("⏸ إيقاف / تشغيل")
        b_act.clicked.connect(self.dlv_toggle_active)
        b_settle = PushButton("🧾 تسوية كاش السواق")
        b_settle.clicked.connect(self.dlv_settle_driver)
        b_ack = PushButton("✔ بلّغت السواقين")
        b_ack.clicked.connect(self.dlv_ack_reissued)
        head.addStretch(1)
        for b in (b_add, b_code, b_branch, b_float, b_act, b_settle, b_ack):
            head.addWidget(b)
        drv.addLayout(head)
        self.lbl_drv_note = CaptionLabel(
            "الاسم المستعار هو اللي بيظهر في الفواتير والتقارير. الكود ٦ أرقام "
            "وبيتكتب كل مرة السواق يستلم طلبية — بيتعرض مرة واحدة وقت ما بيتولد "
            "أو يتغير، ومبيتخزنش كنص. تغييره بيوقف القديم على طول.")
        self.lbl_drv_note.setWordWrap(True)
        drv.addWidget(self.lbl_drv_note)
        self.tree_drv = TableWidget()
        ui_theme.configure_table(
            self.tree_drv, ("#", "الاسم الحقيقي", "الاسم المستعار", "الموبايل",
                            "الفرع", "الكود", "العهدة", "الشيفت", "الحالة"),
            (45, 150, 130, 130, 135, 100, 95, 95, 95),
            stretch_cols=(1,), min_height=200)
        drv.addWidget(self.tree_drv, 1)
        tab.addWidget(drv_card)

        # ---------- إعدادات الدليفري
        set_card = CardWidget()
        sl = QVBoxLayout(set_card)
        sl.setContentsMargins(12, 10, 12, 10)
        sl.setSpacing(6)
        sl.addWidget(StrongBodyLabel("إعدادات الدليفري (للصيدلية دي):"))
        self.lbl_net = CaptionLabel("الشبكات المسموحة للدريفر: —")
        self.lbl_net.setWordWrap(True)
        sl.addWidget(self.lbl_net)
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
        # v7.38: طريقة وصول الطلبية للسواقين
        row2 = QHBoxLayout()
        row2.addWidget(BodyLabel("توزيع الطلبات على السواقين:"))
        self.cb_dlv_dispatch = ComboBox()
        self.cb_dlv_dispatch.addItem("الكل يشوف، أول واحد يقبل",
                                     userData=delivery.DISPATCH_BROADCAST)
        self.cb_dlv_dispatch.addItem("إسناد لسواق واحد",
                                     userData=delivery.DISPATCH_ASSIGN)
        self.cb_dlv_dispatch.currentIndexChanged.connect(lambda _i: self.dlv_save_settings())
        row2.addWidget(self.cb_dlv_dispatch)
        row2.addStretch(1)
        sl.addLayout(row2)
        self.lbl_dlv_hint = CaptionLabel("")
        sl.addWidget(self.lbl_dlv_hint)
        tab.addWidget(set_card)

        self.dlv_load_settings()
        # v7.42: أول ملء للجدولين بيستنى دورة الحدث اللي بعدها، فأول ضغطة
        # على التاب مش بتستنى ملء 200+ صف قبل ما الصفحة تظهر.
        QTimer.singleShot(0, self.dlv_refresh)

    # ------------------------------------------------------------ إعدادات
    def dlv_load_settings(self):
        try:
            self.chk_dlv_enabled.blockSignals(True)
            self.chk_dlv_enabled.setChecked(delivery.enabled(self.db))
            self.chk_dlv_enabled.blockSignals(False)
            fee = delivery.default_fee(self.db)
            self.e_dlv_fee.setText("%.2f" % fee if fee else "0")
            if hasattr(self, "cb_dlv_dispatch"):
                didx = self.cb_dlv_dispatch.findData(delivery.dispatch_mode(self.db))
                if didx >= 0:
                    self.cb_dlv_dispatch.blockSignals(True)
                    self.cb_dlv_dispatch.setCurrentIndex(didx)
                    self.cb_dlv_dispatch.blockSignals(False)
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
            if hasattr(self, "cb_dlv_dispatch"):
                delivery.set_dispatch_mode(
                    self.db, self.cb_dlv_dispatch.currentData() or
                    delivery.DISPATCH_BROADCAST, user=getattr(self.db, "actor", "") or "")
            self.dlv_load_settings()
        except Exception as e:
            self.lbl_dlv_hint.setText("تعذر الحفظ: %s" % e)

    # ------------------------------------------------------------ الطلبات
    def _dlv_refresh_body(self):
        if not hasattr(self, "tree_dlv"):
            return
        delivery.auto_release_stale(self.db)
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
                o["prepared_by"] or "",
                drv_names.get(o["driver_id"], ""),
                # v7.38: مين قبل الطلبية من موبايله وامتى — أو إنها لسه مستنية
                (delivery.accepted_label(self.db, o)
                 or (self._dlv_waiting_text(o) if o["status"] in
                     ("new", "preparing", "ready") else "—")),
                money(o["total"]),
            ))
        ui_theme.set_table_rows(self.tree_dlv, out)
        if hasattr(self, "lbl_dlv_count"):
            # v7.38: كام واحدة لسه محدش قبلها — الصيدلي بيشوفها من بعيد
            try:
                summ = delivery.unaccepted_summary(self.db)
            except Exception:
                summ = {"count": 0, "oldest_min": 0, "late": 0, "warn_min": 5}
            extra = ""
            if summ["count"]:
                extra = " · %d بانتظار قبول سواق · أقدمها %d دقيقة" % (
                    summ["count"], summ["oldest_min"])
                if summ["late"]:
                    extra += " · ⚠ %d عدّت %d دقايق — كلّم السواقين" % (
                        summ["late"], summ["warn_min"])
                # v7.40: الطلبيه بتروح لسواقين فرعها اللي في شيفت — لو مفيش
                # حد في شيفت أو الطلبيه من غير فرع، الصيدلي لازم يعرف السبب.
                if summ.get("no_branch"):
                    extra += " · ⚠ %d بدون فرع — مش بتوصل لسواقين" % summ["no_branch"]
                try:
                    if not delivery.shift_summary(self.db):
                        extra += " · ⚠ مفيش سواق في شيفت — الطلبات مش بتوصل لحد"
                except Exception:
                    pass
            self.lbl_dlv_count.setText("%d طلبية%s" % (len(out), extra))
        self.dlv_refresh_drivers()

    def _dlv_waiting_text(self, o):
        """نص خانة «القبول» لطلبية لسه محدش قبلها: بقالها قد إيه، وعلامة
        تحذير بعد حد التحذير — عشان الطلبية الواقفة تبان من غير ما يفتحها."""
        mins = delivery.minutes_since(o.get("entered_at") or o.get("created_at") or "")
        warn = int(getattr(delivery, "UNACCEPTED_WARN_MIN", 5))
        if mins >= warn:
            return "⚠ بانتظار سواق · %d دقيقة" % mins
        return "بانتظار سواق · %d دقيقة" % mins if mins else "بانتظار سواق"

    def dlv_refresh(self, *args, **kwargs):
        """v7.32: كل الشاشة تحت حماية واحدة — أي فشل في أول استعلام أو في آخره
        بيتسجل في error.log وبيظهر بكود على الشاشة، والشاشة بتفضل شغالة بآخر
        قيم صح. قبل كده كان `except Exception: pass` بيغطي نص الجسم بس."""
        try:
            return self._dlv_refresh_body(*args, **kwargs)
        except Exception as exc:
            return ui_failures.screen_failed(self, exc, "ui_delivery.dlv_refresh", caption="lbl_dlv_count")

    def dlv_refresh_drivers(self):
        if not hasattr(self, "tree_drv"):
            return
        rows = delivery.list_drivers(self.db, active_only=False)
        # v6.82: أكواد السواقين القديمة (٤ أرقام) اتبدلت بأكواد ٦ أرقام
        # مخزّنة hash. بنقول للصيدلي بالاسم لحد ما يأكد إنه بلّغهم.
        try:
            reissued = (self.db.get_setting("delivery_codes_legacy", "") or "").strip()
        except Exception:
            reissued = ""
        # v6.82: شبكة مسموحة + أي محاولة اتصال اترفضت — عشان الصيدلي يعرف
        # في لمحة إن سواق على شبكة مش مسموحة بدل ما الموضوع يفضل صامت.
        try:
            import firewall as _fw
            nets = "، ".join(_fw.allowed_subnets())
            refusals = _fw.refusal_summary(self.db)
        except Exception:
            nets, refusals = "", ""
        if hasattr(self, "lbl_net"):
            self.lbl_net.setText("الشبكات المسموحة للدريفر: %s" % (nets or "—"))
        if hasattr(self, "lbl_drv_note"):
            base = ("الاسم المستعار هو اللي بيظهر في الفواتير والتقارير. الكود ٦ أرقام "
                    "وبيتكتب كل مرة السواق يستلم طلبية — بيتعرض مرة واحدة وقت ما بيتولد "
                    "أو يتغير، ومبيتخزنش كنص. تغييره بيوقف القديم على طول. "
                    "الطلبيه بتوصل لسواقين فرعها اللي في شيفت بس.")
            if refusals:
                base = refusals + "\n" + base
            if reissued:
                self.lbl_drv_note.setText(
                    "أكواد السواقين القديمة (٤ أرقام) بقت مخزّنة مشفّرة ولسه شغّالة "
                    "زي ما هي: %s. ننصح تعمل لكل واحد كود جديد ٦ أرقام من "
                    "«تغيير الكود» لما يكون قدامك، وبعدها اضغط «✔ بلّغت السواقين»."
                    % reissued)
            else:
                self.lbl_drv_note.setText(base)
        ui_theme.set_table_rows(self.tree_drv, [
            (d["id"], d["full_name"], d["alias"] or "—", d["phone"] or "",
             delivery.branch_name(
                 self.db, delivery.effective_branch(self.db, d.get("branch_id")))
             or "غير معيّن",
             ("•••• قديم" if d.get("code_legacy") else "••••••")
             if (d.get("code_hash") or "") else "—",
             money(d["cash_float"]),
             "في شيفت" if delivery.on_shift(self.db, d["id"]) else "—",
             "شغّال" if d["active"] else "موقوف")
            for d in rows])

    def dlv_ack_reissued(self):
        """v6.82: الصيدلي أكّد إنه بلّغ السواقين بأكوادهم الجديدة."""
        self.db.set_setting("delivery_codes_legacy", "")
        self.dlv_refresh_drivers()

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
        """v6.83: QMessageBox ملهاش showerror — النداء القديم كان بيرمي
        AttributeError في نفس اللحظة اللي المفروض تظهر فيها الرسالة."""
        try:
            import ui_dialogs
            ui_dialogs.showerror("خطأ", msg, parent=self)
            return
        except Exception:
            pass
        from PySide6.QtWidgets import QMessageBox
        QMessageBox.warning(self, "خطأ", msg)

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
        # v7.40: الطلبيه بتروح لسواقين فرعها بس
        lay.addWidget(CaptionLabel("فرع السواق"))
        cb_branch = ComboBox()
        brs = []
        try:
            brs = self.db.list_branches(active_only=True)
        except Exception:
            brs = []
        if len(brs) > 1:
            cb_branch.addItem("غير معيّن", userData=None)
        for b in brs:
            cb_branch.addItem(b["name"], userData=int(b["id"]))
        lay.addWidget(cb_branch)

        def save():
            try:
                code = ents["code"].text().strip()
                did, new_code = delivery.add_driver_with_code(
                    self.db, ents["full_name"].text(), ents["alias"].text(),
                    ents["phone"].text(), safe_float(ents["cash_float"].text()),
                    code=code or None, user=self.username,
                    branch_id=cb_branch.currentData())
            except ValueError as e:
                self._dlv_err(str(e))
                return
            except Exception as e:
                # v6.83: أي خطأ تاني بيتسجل بتفاصيله، والشاشة بتقول جملة واحدة
                import errors
                errors.report(e, "add_driver", action="إضافة السواق", parent=win)
                return
            win.accept()
            self.dlv_refresh_drivers()
            # v6.82: الكود بيتعرض هنا مرة واحدة بس — مش متخزّن كنص في أي
            # مكان، فلو ضاع لازم يتعمل واحد جديد.
            self._dlv_info("تمت إضافة السواق.\nالكود بتاعه: %s\n\n"
                           "الكود ده بيظهر مرة واحدة بس — اكتبه/بلّغه للسواق "
                           "دلوقتي. لو ضاع، اضغط «تغيير الكود» وتطلع واحد جديد."
                           % new_code, title="تم")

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
            "الكود الجديد لـ %s (٦ أرقام، أو سيبه فاضي والنظام يولّد واحد):"
            % delivery.display_name(d))
        if not ok:
            return
        try:
            new = delivery.set_driver_code(self.db, d["id"], code.strip() or None,
                                           user=self.username)
        except ValueError as e:
            self._dlv_err(str(e))
            return
        self.dlv_refresh_drivers()
        self._dlv_info("الكود اتغير.\nالجديد: %s\n\nالقديم وقف على طول، "
                       "والكود الجديد بيظهر مرة واحدة بس — بلّغه للسواق دلوقتي." % new,
                       title="تم")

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

    def dlv_set_driver_branch(self):
        """v7.40: فرع السواق — الطلبيه بتروح لسواقين فرعها اللي في شيفت بس."""
        d = self._dlv_selected_driver()
        if not d:
            return
        try:
            rows = self.db.list_branches(active_only=True)
        except Exception:
            rows = []
        if not rows:
            self._dlv_info("مفيش فروع متعرّفة — الفرع بيتعمل من شاشة الفروع.")
            return
        names = ["غير معيّن"] + [b["name"] for b in rows]
        cur = 0
        cb = delivery.effective_branch(self.db, d.get("branch_id"))
        for i, b in enumerate(rows, start=1):
            if cb is not None and int(b["id"]) == int(cb):
                cur = i
        name, ok = QInputDialog.getItem(
            self, "فرع السواق",
            "فرع %s (الطلبيه بتروح لسواقين فرعها بس):"
            % (delivery.display_name(d) or d.get("full_name") or ""),
            names, cur, False)
        if not ok or not name:
            return
        bid = None if name == "غير معيّن" else rows[names.index(name) - 1]["id"]
        try:
            delivery.set_driver_branch(self.db, d["id"], bid, user=self.username)
        except ValueError as e:
            self._dlv_err(str(e))
            return
        self.dlv_refresh_drivers()

    def dlv_toggle_active(self):
        d = self._dlv_selected_driver()
        if not d:
            return
        delivery.set_driver_active(self.db, d["id"], not bool(d["active"]),
                                   user=self.username)
        self.dlv_refresh_drivers()

    # ------------------------------------------------------------ طلب جديد
    def _dlv_drug_search(self, text, limit=8):
        t = (text or "").strip()
        if not t:
            return []
        # v6.81: الباركود الأول — قارئ الباركود بيكتب الأرقام في نفس الخانة
        try:
            hit = self.db.conn.execute(
                "SELECT d.id, d.trade_ar, d.trade_en, d.sell_price FROM barcodes b"
                " JOIN drugs d ON d.id=b.drug_id"
                " WHERE b.barcode=? AND COALESCE(d.active,1)=1", (t,)).fetchone()
            if hit:
                return [{"drug_id": hit["id"],
                         "name": hit["trade_ar"] or hit["trade_en"] or "",
                         "price": float(hit["sell_price"] or 0)}]
        except Exception:
            pass
        if len(t) < 2:
            return []
        pat = "%" + t + "%"
        rows = self.db.conn.execute(
            "SELECT id, trade_ar, trade_en, sell_price FROM drugs"
            " WHERE (" + delivery._NORM_COL("trade_ar") + " LIKE ?"
            "    OR " + delivery._NORM_COL("trade_en") + " LIKE ?)"
            "   AND COALESCE(active,1)=1 ORDER BY trade_ar LIMIT ?",
            (pat, pat, limit)).fetchall()
        return [{"drug_id": r["id"],
                 "name": r["trade_ar"] or r["trade_en"] or "",
                 "price": float(r["sell_price"] or 0)} for r in rows]

    def dlv_new_order(self):
        win = QDialog(self)
        win.setWindowTitle("طلبية دليفري جديدة")
        win.setLayoutDirection(Qt.RightToLeft)
        win.setStyleSheet(ui_theme.window_qss())
        lay = QVBoxLayout(win)
        lay.setContentsMargins(16, 12, 16, 12)
        lay.setSpacing(6)

        # v6.81: مفيش لصق رسالة واتساب. الكاشير بيكتب بيانات العميل في خاناتها
        # وبيدوّر على الصنف بالاسم أو بيمسح الباركود — الرسالة نفسها طويلة
        # ومش مفهومة غير للصيدلي، فمكانها مش هنا.
        fields = {}
        row_f = QHBoxLayout()
        for key, lbl, w in (("name", "العميل", 150), ("phone", "التليفون", 130),
                            ("area", "المنطقة", 110), ("address", "العنوان", 220)):
            col = QVBoxLayout()
            col.addWidget(CaptionLabel(lbl))
            e = LineEdit()
            e.setFixedWidth(w)
            col.addWidget(e)
            row_f.addLayout(col)
            fields[key] = e
        lay.addLayout(row_f)

        items = []          # [{"drug_id","name","price","qty"}]
        lbl_items = CaptionLabel("الأصناف: مفيش حاجة لسه.")
        lay.addWidget(lbl_items)
        tree = TableWidget()
        ui_theme.configure_table(tree, ("الصنف", "الكمية × السعر", "الإجمالي"),
                                 (250, 140, 130), stretch_cols=(0,), min_height=150)
        lay.addWidget(tree, 1)

        def redraw():
            ui_theme.set_table_rows(tree, [
                (it["name"], "%g × %.2f" % (it["qty"], it["price"]),
                 "%.2f" % (it["qty"] * it["price"])) for it in items])
            total = sum(it["qty"] * it["price"] for it in items)
            lbl_items.setText("الأصناف (%d) — الإجمالي %.2f ج.م" % (len(items), total))

        def add_item(drug_id, name, price, qty=1):
            for it in items:
                if it["drug_id"] == drug_id:
                    it["qty"] += qty
                    redraw()
                    return
            items.append({"drug_id": drug_id, "name": name,
                          "price": float(price), "qty": max(1, int(qty))})
            redraw()

        lay.addWidget(StrongBodyLabel("ضيف صنف — بحث بالاسم أو امسح الباركود:"))
        row_a = QHBoxLayout()
        e_search = SearchLineEdit()
        e_search.setPlaceholderText("اسم الدوا أو الباركود...")
        row_a.addWidget(e_search, 1)
        e_qty = LineEdit()
        e_qty.setText("1")
        e_qty.setFixedWidth(50)
        row_a.addWidget(e_qty)
        b_add = PushButton("➕ أضف")
        row_a.addWidget(b_add)
        b_del = PushButton("➖ شيل المحدد")
        row_a.addWidget(b_del)
        lay.addLayout(row_a)
        lbl_hint = CaptionLabel("")
        lay.addWidget(lbl_hint)

        def do_add():
            hits = self._dlv_drug_search(e_search.text())
            if not hits:
                lbl_hint.setText("مفيش صنف بالاسم ده — جرّب جزء من الاسم.")
                return
            h = hits[0]
            add_item(h["drug_id"], h["name"], h["price"], safe_float(e_qty.text()) or 1)
            lbl_hint.setText("اتضاف: %s (%.2f)" % (h["name"], h["price"]))
            e_search.clear()

        b_add.clicked.connect(do_add)
        e_search.returnPressed.connect(do_add)

        def do_del():
            idx = ui_theme.selected_row_index(tree)
            if idx is None or idx >= len(items):
                return
            items.pop(idx)
            redraw()

        b_del.clicked.connect(do_del)

        row_p = QHBoxLayout()
        row_p.addWidget(CaptionLabel("الدفع:"))
        cb_pay = ComboBox()
        cb_pay.addItem("كاش عند التسليم", userData="cod")
        cb_pay.addItem("مدفوع مقدماً", userData="prepaid")
        row_p.addWidget(cb_pay)
        row_p.addStretch(1)
        lay.addLayout(row_p)

        # v7.4: الفلوس اللي بتتقبض مقدماً بقت تعرف طريقتها، لأن الاسترداد
        # بيرجع بنفس الطريقة. الكاش بيلمس الدرج، الكارت والمحفظة لأ.
        row_pm = QHBoxLayout()
        lbl_prepaid_method = CaptionLabel("طريقة قبض المقدم:")
        row_pm.addWidget(lbl_prepaid_method)
        cb_prepaid = ComboBox()
        cb_prepaid.addItem("كاش (بيتحسب في الدرج)", userData="cash")
        cb_prepaid.addItem("كارت (مش بيلمس الدرج)", userData="card")
        cb_prepaid.addItem("محفظة إلكترونية (مش بتلمس الدرج)", userData="wallet")
        cb_prepaid.setCurrentIndex(0)
        row_pm.addWidget(cb_prepaid)
        row_pm.addStretch(1)
        lay.addLayout(row_pm)

        def _sync_prepaid_method():
            is_prepaid = (cb_pay.currentData() or "cod") == "prepaid"
            lbl_prepaid_method.setVisible(is_prepaid)
            cb_prepaid.setVisible(is_prepaid)

        cb_pay.currentIndexChanged.connect(_sync_prepaid_method)
        _sync_prepaid_method()

        def save():
            if not items:
                self._dlv_err("الطلبية فاضية — ضيف صنف واحد على الأقل.")
                return
            fee = delivery.default_fee(self.db)   # مجاني = 0، مفيش سطر رسوم
            try:
                oid = delivery.create_order(
                    self.db,
                    [{"drug_id": it["drug_id"], "qty_units": int(it["qty"]),
                      "qty_display": it["qty"], "unit_price": it["price"],
                      "line_total": it["qty"] * it["price"], "free_text": ""}
                     for it in items],
                    customer_name=fields["name"].text().strip(),
                    phone=fields["phone"].text().strip(),
                    address=fields["address"].text().strip(),
                    area=fields["area"].text().strip(),
                    delivery_fee=fee,
                    payment_mode=cb_pay.currentData() or "cod",
                    prepaid_method=cb_prepaid.currentData() or "cash",
                    entered_by=self.username)
            except (ValueError, Exception) as e:
                self._dlv_err(str(e))
                return
            win.accept()
            self.dlv_refresh()
            o = delivery.get_order(self.db, oid)
            from PySide6.QtWidgets import QMessageBox
            ask = QMessageBox.question(
                self, "تم", "الطلبية %s اتسجلت.\nتحب تطبع الإيصال دلوقتي؟" % o["order_no"],
                QMessageBox.Yes | QMessageBox.No)
            if ask == QMessageBox.Yes:
                self._dlv_print_order(o)

        b_save = PrimaryPushButton("💾 حفظ الطلبية")
        b_save.clicked.connect(save)
        lay.addWidget(b_save)

        # v6.86: اقتراحات أثناء الكتابة — قايمة تحت الخانة، جوّه النافذة،
        # ومبتغطيش زرار الحفظ. باركود بالظبط = صنف واحد من غير قايمة.
        from PySide6.QtCore import QEvent, QObject, QTimer
        from PySide6.QtWidgets import QListWidget, QListWidgetItem
        pop = QListWidget(win)
        pop.setLayoutDirection(Qt.RightToLeft)
        pop.setFocusPolicy(Qt.NoFocus)
        pop.setStyleSheet(ui_theme.window_qss())
        pop.hide()
        state = {"hits": []}
        debounce = QTimer(win)
        debounce.setSingleShot(True)
        debounce.setInterval(120)

        def place_pop(count):
            if not count:
                pop.hide()
                return
            row_h = 30
            box_top = e_search.mapTo(win, e_search.rect().topLeft()).y()
            box_bottom = e_search.mapTo(win, e_search.rect().bottomLeft()).y() + 2
            left = e_search.mapTo(win, e_search.rect().topLeft()).x()
            width = e_search.width()
            try:
                limit_bottom = b_save.mapTo(win, b_save.rect().topLeft()).y() - 6
            except Exception:
                limit_bottom = win.height() - 10
            room_down = limit_bottom - box_bottom
            want = min(count, 6) * row_h + 6
            if room_down >= 3 * row_h:
                height, y = min(want, room_down), box_bottom
            else:
                # مفيش مكان تحت — القايمة تطلع فوق الخانة نفسها (مش فوقها بالغلط)
                height = min(want, max(3 * row_h, box_top - 4))
                y = max(2, box_top - height - 2)
            pop.setGeometry(left, y, width, height)
            pop.show()
            pop.raise_()

        def refresh_pop():
            term = e_search.text().strip()
            if not term:
                state["hits"] = []
                pop.clear()
                pop.hide()
                return
            hits = delivery.search_suggestions(self.db, term, limit=8)
            if len(hits) == 1 and hits[0].get("barcode"):
                # باركود بالظبط — بينضاف على طول، مفيش قايمة
                state["hits"] = []
                pop.clear()
                pop.hide()
                return
            state["hits"] = hits
            pop.clear()
            for h in hits:
                it = QListWidgetItem("%s   —   %.2f ج.م   —   المتاح: %d"
                                     % (h["name"], h["price"], h["stock"]))
                pop.addItem(it)
            place_pop(len(hits))
            if hits:
                pop.setCurrentRow(0)

        def pick():
            hits = state["hits"]
            i = pop.currentRow()
            if not hits or i < 0 or i >= len(hits):
                return
            h = hits[i]
            add_item(h["drug_id"], h["name"], h["price"],
                     safe_float(e_qty.text()) or 1)
            lbl_hint.setText("اتضاف: %s (%.2f)" % (h["name"], h["price"]))
            e_search.clear()
            pop.hide()

        def on_enter():
            if pop.isVisible() and state["hits"]:
                pick()
            else:
                do_add()

        class _Keys(QObject):
            def eventFilter(self, obj, ev):
                t = ev.type()
                if t == QEvent.FocusOut:
                    try:
                        pop.hide()
                    except Exception:
                        pass
                    return False
                if t != QEvent.KeyPress or not pop.isVisible():
                    return False
                k = ev.key()
                if k == Qt.Key_Down:
                    pop.setCurrentRow(min(pop.currentRow() + 1, pop.count() - 1))
                    return True
                if k == Qt.Key_Up:
                    pop.setCurrentRow(max(pop.currentRow() - 1, 0))
                    return True
                if k in (Qt.Key_Return, Qt.Key_Enter):
                    pick()
                    return True
                if k == Qt.Key_Escape:
                    pop.hide()
                    return True
                return False

        keys = _Keys(win)
        e_search.installEventFilter(keys)
        debounce.timeout.connect(refresh_pop)
        e_search.textChanged.connect(lambda _t: debounce.start())
        try:
            e_search.returnPressed.disconnect()
        except Exception:
            pass
        e_search.returnPressed.connect(on_enter)
        pop.itemClicked.connect(lambda _it: pick())
        redraw()
        ui_theme.fit_dialog_widget(win, 820, 640)
        win.exec()

    # ------------------------------------------------------------ طباعة
    def dlv_print_selected(self):
        idx = ui_theme.selected_row_index(self.tree_dlv)
        st = self.cb_dlv_status.currentData() if hasattr(self, "cb_dlv_status") else ""
        rows = delivery.list_orders(self.db, status=st or None)
        if idx is None or idx >= len(rows):
            self._dlv_info("اختار طلبية من الجدول الأول.")
            return
        self._dlv_print_order(rows[idx])

    def _dlv_print_order(self, order):
        try:
            import delivery_slip
            items = delivery.order_items(self.db, order["id"])
            ok, msg = delivery_slip.print_slip(self, order, items)
        except Exception as e:
            self._dlv_err("تعذرت الطباعة: %s" % e)
            return
        if ok:
            self._dlv_info(msg, title="تم")
        else:
            self._dlv_info(msg, title="الطباعة")

    # ------------------------------------------------------------ التحضير والتتبّع
    def _dlv_selected_order(self):
        idx = ui_theme.selected_row_index(self.tree_dlv)
        st = self.cb_dlv_status.currentData() if hasattr(self, "cb_dlv_status") else ""
        rows = delivery.list_orders(self.db, status=st or None)
        if idx is None or idx >= len(rows):
            self._dlv_info("اختار طلبية من الجدول الأول.")
            return None
        return rows[idx]

    def dlv_mark_prepared(self):
        """مين حضّر الطلبية — لازم يوزر مسجل دخول، والاسم بيتسجل مع الساعة."""
        o = self._dlv_selected_order()
        if not o:
            return
        user = (getattr(self, "username", "") or "").strip()
        if not user:
            self._dlv_err("مفيش مستخدم مسجل دخول — سجّل دخول الأول عشان اسم اللي حضّر يتسجل.")
            return
        if o["status"] not in ("new", "preparing"):
            self._dlv_info("الطلبية دي حالتها «%s» — مش محتاجة تحضير."
                           % delivery.AR_STATUS.get(o["status"], o["status"]))
            return
        try:
            res = delivery.mark_prepared(self.db, o["id"], user)
        except ValueError as e:
            self._dlv_err(str(e))
            return
        self.dlv_refresh()
        if res.get("already"):
            self._dlv_info("الطلبية %s اتحضرت خلاص باسم %s (%s).\nمفيش تغيير."
                           % (o["order_no"], res.get("prepared_by") or "؟",
                              (res.get("prepared_at") or "")[:16]),
                           title="تم التحضير قبل كده")
            return
        self._dlv_info("الطلبية %s اتسجلت باسم %s.\nجاهزة لاستلام السواق." % (o["order_no"], user),
                       title="تم التحضير")

    def dlv_order_detail(self):
        """تفاصيل الطلبية: الأصناف + تتبّع التلاتة (مين دخل، مين حضّر، مين استلم)."""
        o = self._dlv_selected_order()
        if not o:
            return
        items = delivery.order_items(self.db, o["id"])
        d = delivery.get_driver(self.db, o["driver_id"]) if o.get("driver_id") else None
        lines = [
            "الطلبية: %s" % o["order_no"],
            "الحالة: %s" % delivery.AR_STATUS.get(o["status"], o["status"]),
            "",
            "— التتبّع —",
            "دخلها: %s — %s" % (o["entered_by"] or "—", o["entered_at"] or "—"),
            "حضّرها: %s — %s" % (o["prepared_by"] or "—", o["prepared_at"] or "—"),
            "استلمها: %s — %s" % (delivery.display_name(d) if d else "—",
                                  o["picked_at"] or "—"),
        ]
        if o.get("delivered_at"):
            lines.append("اتسلّمت: %s" % o["delivered_at"])
        lines += ["", "— العميل —",
                  "الاسم: %s" % (o["customer_name"] or "—"),
                  "التليفون: %s" % (o["phone"] or "—"),
                  "المنطقة: %s" % (o["area"] or "—"),
                  "العنوان: %s" % (o["address"] or "—"),
                  "", "— الأصناف —"]
        total = 0.0
        for it in items:
            qty = it.get("qty_display") or it.get("qty_units") or 1
            price = float(it.get("unit_price") or 0)
            lt = float(it.get("line_total") or 0)
            total += lt
            name = it.get("name") or it.get("free_text") or ""
            if not name and it.get("drug_id"):
                r = self.db.conn.execute("SELECT trade_ar, trade_en FROM drugs WHERE id=?",
                                         (it["drug_id"],)).fetchone()
                name = (r["trade_ar"] or r["trade_en"]) if r else ""
            lines.append("- %s | %s × %.2f = %.2f" % (name, qty, price, lt))
        lines.append("")
        lines.append("الإجمالي: %.2f ج.م" % (total or float(o["total"] or 0)))
        fee = delivery.fee_line(o)
        if fee > 0:
            lines.append("رسوم التوصيل: %.2f ج.م" % fee)
        from PySide6.QtWidgets import QMessageBox
        box = QMessageBox(self)
        box.setWindowTitle("تفاصيل الطلبية")
        box.setText("\n".join(lines))
        box.exec()

    # ------------------------------------------------------------ التسليم والمرتجع والتسوية
    def _dlv_current_shift_id(self):
        try:
            sh = self.db.open_shift_for(getattr(self, "username", "") or "")
            if sh:
                return sh["id"]
        except Exception:
            pass
        try:
            sh = self.db.open_branch_shift(self.db.user_branch_id(self.username))
            if sh:
                return sh["id"]
        except Exception:
            pass
        return None

    def dlv_mark_delivered(self):
        """التسليم = فاتورة بيع حقيقية بنفس دالة الكاشير (مش حساب تاني)."""
        o = self._dlv_selected_order()
        if not o:
            return
        if o["status"] != "out":
            self._dlv_info("الطلبية دي مش مع سواق — التسليم بيتسجل بعد الاستلام.")
            return
        from PySide6.QtWidgets import QMessageBox
        if QMessageBox.question(
                self, "تسليم الطلبية",
                "تسجيل تسليم %s كفاتورة بيع؟\nالإجمالي %.2f ج.م" % (
                    o["order_no"], float(o["total"] or 0)),
                QMessageBox.Yes | QMessageBox.No) != QMessageBox.Yes:
            return
        try:
            res = delivery.deliver_order(self.db, o["id"], self.username,
                                         shift_id=self._dlv_current_shift_id())
        except ValueError as e:
            self._dlv_err(str(e))
            return
        self.dlv_refresh()
        if res.get("already"):
            # v7.10: جهاز تاني سبقنا — منقولش «اتسجلت» كأننا اللي سجلناها
            self._dlv_info("الطلبية دي كانت اتسجلت خلاص من جهاز تاني — الفاتورة %s"
                           " — %.2f ج.م.\nمفيش فاتورة تانية اتسجلت."
                           % (res["invoice_no"], res["total"]), title="اتسجلت قبل كده")
            return
        self._dlv_info("اتسجلت الفاتورة %s — %.2f ج.م\nالطلبية بقت «تم التسليم»."
                       % (res["invoice_no"], res["total"]), title="تم التسليم")

    def dlv_mark_refused(self):
        """مرتجع: لو فيه فاتورة بترجع بنفس دالة المرتجع، ولو مفيش مفيش مخزون اتحرك."""
        o = self._dlv_selected_order()
        if not o:
            return
        from PySide6.QtWidgets import QInputDialog, QMessageBox
        reason, ok = QInputDialog.getText(self, "مرتجع الطلبية",
                                          "سبب الرجوع (العميل رفض / العنوان غلط / غير متوفر):")
        if not ok:
            return
        msg = ("تسجيل %s كمرتجع؟\n" % o["order_no"])
        msg += ("الفاتورة هتترجع بالكامل والبضاعة ترجع للمخزون."
                if o.get("sale_id") else
                "الطلبية لسه مفيش لها فاتورة — مفيش بيع ومفيش مخزون هيتحرك.")
        if QMessageBox.question(self, "مرتجع", msg,
                                QMessageBox.Yes | QMessageBox.No) != QMessageBox.Yes:
            return
        try:
            res = delivery.refuse_order(self.db, o["id"], self.username,
                                        shift_id=self._dlv_current_shift_id(),
                                        reason=reason or "")
        except ValueError as e:
            self._dlv_err(str(e))
            return
        self.dlv_refresh()
        self._dlv_info("اتسجل مرتجع %s.\n%s" % (res["order_no"], res["note"]), title="مرتجع")

    def dlv_settle_driver(self):
        """تسوية كاش السواق آخر الشيفت — الفرق بيتسجل، مش بيتشطب."""
        shift_id = self._dlv_current_shift_id()
        drivers = delivery.list_drivers(self.db, active_only=True)
        if not drivers:
            self._dlv_info("مفيش سواقين شغالين — ضيف سواق الأول.")
            return
        if not shift_id:
            self._dlv_err("مفيش وردية مفتوحة. افتح وردية من تاب الخزنة الأول، "
                          "لأن التسوية بتتسجل على وردية.")
            return
        win = QDialog(self)
        win.setWindowTitle("تسوية كاش السواق")
        win.setLayoutDirection(Qt.RightToLeft)
        win.setStyleSheet(ui_theme.window_qss())
        lay = QVBoxLayout(win)
        lay.setContentsMargins(18, 14, 18, 14)
        lay.setSpacing(8)
        lay.addWidget(CaptionLabel("السواق:"))
        cb = ComboBox()
        for d in drivers:
            cb.addItem(delivery.display_name(d), userData=d["id"])
        lay.addWidget(cb)
        lbl = CaptionLabel("")
        lay.addWidget(lbl)
        lay.addWidget(CaptionLabel("الكاش اللي استلمته منه (ج.م):"))
        e_counted = LineEdit()
        lay.addWidget(e_counted)
        lbl_diff = CaptionLabel("")
        lay.addWidget(lbl_diff)

        def refresh():
            did = cb.currentData()
            d = delivery.get_driver(self.db, did)
            due = delivery.cash_due_for_driver_shift(self.db, did, shift_id)
            flt = float((d or {}).get("cash_float") or 0)
            expected = due["cash"] + flt
            txt = ("طلبات كاش متسلّمة: %.2f ج.م (%d طلبية)\n"
                   % (due["cash"], due["orders"]))
            if due.get("carried_orders"):
                txt += ("منها من ورديات سابقة: %.2f ج.م (%d طلبية)\n"
                        % (due["carried_cash"], due["carried_orders"]))
            txt += ("العهدة اللي معاه: %.2f ج.م\n"
                    "المفروض يكون معاه: %.2f ج.م"
                    % (flt, expected))
            if due.get("settlement_id"):
                txt += "\n(فيه تسوية محفوظة للسواق في الوردية دي — الحفظ هيعدّلها)"
            lbl.setText(txt)
            try:
                counted = float(e_counted.text() or 0)
            except ValueError:
                counted = 0.0
            diff = round(counted - expected, 2)
            if abs(diff) < 0.01:
                lbl_diff.setText("مطابق ✔")
                lbl_diff.setStyleSheet("color:#3ddc97;")
            else:
                lbl_diff.setText("الفرق: %.2f ج.م %s — بيتسجل في اللوج ومش بيتشطب."
                                 % (diff, "ناقص" if diff < 0 else "زيادة"))
                lbl_diff.setStyleSheet("color:#ff6b6b;")
            return expected

        cb.currentIndexChanged.connect(lambda _i: refresh())
        e_counted.textChanged.connect(lambda _t: refresh())

        def save():
            expected = refresh()
            try:
                counted = float(e_counted.text() or 0)
            except ValueError:
                self._dlv_err("اكتب المبلغ بالأرقام.")
                return
            from PySide6.QtWidgets import QMessageBox
            diff = round(counted - expected, 2)
            if abs(diff) >= 0.01 and QMessageBox.question(
                    self, "فرق في التسوية",
                    "الفرق %.2f ج.م.\nهيتسجل زي ما هو في سجل التسويات "
                    "(مش بيتشطب ولا بيتظبط لوحده).\nتأكيد؟" % diff,
                    QMessageBox.Yes | QMessageBox.No) != QMessageBox.Yes:
                return
            try:
                res = delivery.settle_driver(self.db, cb.currentData(), shift_id,
                                             counted, self.username)
            except ValueError as e:
                self._dlv_err(str(e))
                return
            win.accept()
            self._dlv_info("%s التسوية.\nالمفروض: %.2f — المستلم: %.2f — الفرق: %.2f"
                           % ("اتعدّلت" if res.get("updated") else "اتسجلت",
                              res["expected"], res["counted"], res["difference"]),
                           title="تسوية السواق")

        b = PrimaryPushButton("💾 حفظ التسوية")
        b.clicked.connect(save)
        lay.addWidget(b)
        refresh()
        ui_theme.fit_dialog_widget(win, 460, 380)
        win.exec()

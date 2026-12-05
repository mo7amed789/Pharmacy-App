# -*- coding: utf-8 -*-
"""
System & Companion tabs mixin (PySide6-Fluent-Widgets):
  - Tab 9: Mobile Companion, Windows Hotspot, Firewall Diagnostics, Connect-QR, Receipts & Printing
  - Tab 7: Settings, Theme & Customization, Printer Settings, Users/Security, Backup/Restore/CSV,
           Cloud Sync (Supabase), GitHub Auto-Updater, Automation, Audit & System Logs, Remote Monitor
"""
from datetime import datetime
import json as _json
import os
import shutil
import ssl
import threading
import urllib.error
import urllib.request
import webbrowser

from PySide6.QtCore import QTimer, Qt
from PySide6.QtGui import QColor, QImage, QPainter, QPixmap
from PySide6.QtWidgets import (
    QApplication,
    QButtonGroup,
    QDialog,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QProgressBar,
    QVBoxLayout,
    QRadioButton,
)
from qfluentwidgets import (
    BodyLabel,
    CaptionLabel,
    CardWidget,
    CheckBox,
    ComboBox,
    EditableComboBox,
    LineEdit,
    PasswordLineEdit,
    PrimaryPushButton,
    PushButton,
    StrongBodyLabel,
    SubtitleLabel,
    TableWidget,
    TextEdit,
    TitleLabel,
)

from app_helpers import BASE, ar_date, ar_datetime, money, qr_url_with_pin
from database import DB
import ui_dialogs as messagebox
import ui_theme
import ui_failures

try:
    import mobile_server
except Exception:
    mobile_server = None
try:
    import hotspot
except Exception:
    hotspot = None
try:
    import firewall
except Exception:
    firewall = None
try:
    import qrgen
except Exception:
    qrgen = None
try:
    import printer as receipt_printer
except Exception:
    receipt_printer = None


class SystemTabsMixin:
    """Mobile/Printing and Settings/Logs tabs & dialogs."""

    # =========================================================================
    # Mobile Companion & Printing (Tab 9)
    # =========================================================================
    def build_mobile(self, outer=None):
        container = outer or self._tab_widgets[9]
        outer_lay = QVBoxLayout(container)
        outer_lay.setContentsMargins(0, 0, 0, 0)
        scroll, _inner, tab = ui_theme.make_scroll_page("mobInner")
        outer_lay.addWidget(scroll)

        _hdr, _ = ui_theme.page_header(
            "الموبايل والطباعة",
            "نفس الواي فاي — شبكة محلية فقط. تابِع الطلبات واطبع فواتير الموبايل من هنا.",
        )
        tab.addWidget(_hdr)

        # Windows Hotspot Card
        hcard = CardWidget()
        hl = QVBoxLayout(hcard)
        hl.setContentsMargins(14, 12, 14, 12)
        hl.setSpacing(6)
        self.lbl_hotspot_status = StrongBodyLabel("هوت سبوت ويندوز: —")
        hl.addWidget(self.lbl_hotspot_status)
        self.lbl_hotspot_info = CaptionLabel("الاسم وكلمة المرور من إعدادات ويندوز.")
        self.lbl_hotspot_info.setWordWrap(True)
        hl.addWidget(self.lbl_hotspot_info)

        hbtns = QHBoxLayout()
        self.btn_hotspot_start = PrimaryPushButton("📶 تشغيل الهوت سبوت")
        self.btn_hotspot_start.clicked.connect(self.hotspot_start_async)
        self.btn_hotspot_stop = PushButton("⏹ إيقاف الهوت سبوت")
        self.btn_hotspot_stop.clicked.connect(self.hotspot_stop_async)
        b_hs_set = PushButton("⚙️ إعدادات الهوت سبوت")
        b_hs_set.clicked.connect(self.hotspot_open_settings)
        b_hs_ref = PushButton("🔄 تحديث الحالة")
        b_hs_ref.clicked.connect(self.hotspot_refresh_async)
        for b in (self.btn_hotspot_start, self.btn_hotspot_stop, b_hs_set, b_hs_ref):
            hbtns.addWidget(b)
        hbtns.addStretch(1)
        hl.addLayout(hbtns)
        hl.addWidget(CaptionLabel("١ - شغّل الهوت سبوت    ٢ - اتصل به من الموبايل    ٣ - افتح الرابط    ٤ - سجّل دخول بحساب الموظف."))
        tab.addWidget(hcard)

        # Server Status & PIN Card
        scard = CardWidget()
        sl = QVBoxLayout(scard)
        sl.setContentsMargins(14, 12, 14, 12)
        sl.setSpacing(8)
        self.lbl_mobile_status = StrongBodyLabel("السيرفر: متوقف")
        self.lbl_mobile_url = SubtitleLabel("الرابط: — (شغّل السيرفر أولاً)")
        sl.addWidget(self.lbl_mobile_status)
        sl.addWidget(self.lbl_mobile_url)

        pin_box = CardWidget()
        pl = QHBoxLayout(pin_box)
        pl.setContentsMargins(12, 8, 12, 8)
        pl.addWidget(StrongBodyLabel("رمز الموبايل (PIN):"))
        self.lbl_mobile_pin = QLabel("—")
        self.lbl_mobile_pin.setFont(ui_theme.qfont(20, bold=True))
        self.lbl_mobile_pin.setStyleSheet(f"color: {self.pal['text']}; background: transparent;")
        pl.addWidget(self.lbl_mobile_pin)
        # v6.53: الرمز مخفي افتراضياً، وزرار واحد بيظهره في الشاشتين مع بعض.
        self.chk_show_pin_mobile = CheckBox("إظهار الرمز")
        self.chk_show_pin_mobile.toggled.connect(self._toggle_pin_visible)
        pl.addWidget(self.chk_show_pin_mobile)
        pl.addStretch(1)
        sl.addWidget(pin_box)

        self.lbl_live_update = CaptionLabel("متصل — آخر تحديث: —")
        sl.addWidget(self.lbl_live_update)

        # v7.20: حالة الدخول على الشاشة — الحقيقة مكتوبة، مش مخفية.
        self.lbl_pin_notice = CaptionLabel("")
        self.lbl_pin_notice.setWordWrap(True)
        sl.addWidget(self.lbl_pin_notice)
        self.lbl_net_notice = CaptionLabel("")
        self.lbl_net_notice.setWordWrap(True)
        sl.addWidget(self.lbl_net_notice)

        # v7.25: مخزون مش متعيّن لفرع — سطر للمدير بس، وبضغطة يفتح الاعتماد.
        self.btn_unassigned = PushButton("")
        self.btn_unassigned.setVisible(False)
        self.btn_unassigned.clicked.connect(self.unassigned_stock_dialog)
        sl.addWidget(self.btn_unassigned)

        sbtns = QHBoxLayout()
        self.btn_mobile_start = PrimaryPushButton("تشغيل السيرفر")
        self.btn_mobile_start.clicked.connect(self.mobile_toggle_server)
        b_pc = PushButton("🌐 فتح على الكمبيوتر")
        b_pc.clicked.connect(self.open_mobile_site_on_pc)
        b_pin = PushButton("🔑 تغيير الرمز")
        b_pin.clicked.connect(self.regenerate_mobile_pin_ui)
        b_mref = PushButton("🔄 تحديث")
        b_mref.clicked.connect(self.mobile_refresh)
        for b in (self.btn_mobile_start, b_pc, b_pin, b_mref):
            sbtns.addWidget(b)
        sbtns.addStretch(1)
        sl.addLayout(sbtns)
        sl.addWidget(CaptionLabel("للتجربة على الكمبيوتر فقط (127.0.0.1)."))
        tab.addWidget(scard)

        # URLs & HTTPS Card
        ucard = CardWidget()
        ul = QVBoxLayout(ucard)
        ul.setContentsMargins(14, 12, 14, 12)
        ul.setSpacing(6)
        ul.addWidget(StrongBodyLabel("🔗 الروابط — جرّب رابط شبكة هاتفك:"))
        urow = QHBoxLayout()
        self.txt_mobile_urls = TextEdit()
        self.txt_mobile_urls.setReadOnly(True)
        self.txt_mobile_urls.setFont(ui_theme.qfont(11, family="Consolas"))
        self.txt_mobile_urls.setFixedHeight(85)
        urow.addWidget(self.txt_mobile_urls, 1)
        self._url_btns_layout = QVBoxLayout()
        urow.addLayout(self._url_btns_layout)
        ul.addLayout(urow)

        ul.addWidget(StrongBodyLabel("🔒 رابط آمن (HTTPS) للمسح بالكاميرا:"))
        self.lbl_https_url = StrongBodyLabel("الرابط الآمن: — (شغّل السيرفر أولاً)")
        ul.addWidget(self.lbl_https_url)
        b_copy_https = PushButton("📋 نسخ الرابط الآمن")
        b_copy_https.clicked.connect(lambda: self._copy_text(self._https_url()))
        ul.addWidget(b_copy_https, 0, Qt.AlignLeft)
        ul.addWidget(CaptionLabel("أول مرة: «متقدم» ثم «المتابعة إلى الموقع»."))
        tab.addWidget(ucard)

        # Connect-QR Card
        qcard = CardWidget()
        ql_top = QVBoxLayout(qcard)
        ql_top.setContentsMargins(14, 12, 14, 12)
        ql_top.addWidget(StrongBodyLabel("📷 QR للاتصال السريع"))
        qrow = QHBoxLayout()
        qrow.setSpacing(16)

        self.qr_label = QLabel("شغّل السيرفر أولاً\nلعرض رمز QR")
        self.qr_label.setFixedSize(260, 260)
        self.qr_label.setAlignment(Qt.AlignCenter)
        self.qr_label.setStyleSheet(
            f"background-color: white; color: {self.pal['danger']}; border: 2px solid {self.pal['accent']}; border-radius: 8px; font-weight: bold;"
        )
        qrow.addWidget(self.qr_label)

        qctl = QVBoxLayout()
        qctl.addWidget(CaptionLabel("اختر رابط شبكة هاتفك:"))
        self.cmb_qr_url = ComboBox()
        self.cmb_qr_url.setMinimumWidth(200)
        self.cmb_qr_url.currentIndexChanged.connect(lambda _i: self._qr_refresh())
        qctl.addWidget(self.cmb_qr_url)

        self.lbl_qr_url = StrongBodyLabel("—")
        qctl.addWidget(self.lbl_qr_url)

        qbtns = QHBoxLayout()
        b_qref = PushButton("🔄 تحديث QR")
        b_qref.clicked.connect(self._qr_refresh)
        b_qcopy = PushButton("📋 نسخ")
        b_qcopy.clicked.connect(lambda: self._copy_text(self.cmb_qr_url.currentText()))
        qbtns.addWidget(b_qref)
        qbtns.addWidget(b_qcopy)
        qbtns.addStretch(1)
        qctl.addLayout(qbtns)

        self.lbl_qr_note = CaptionLabel("")
        self.lbl_qr_note.setWordWrap(True)
        qctl.addWidget(self.lbl_qr_note)
        self.lbl_qr_status = StrongBodyLabel("حالة رمز QR: —")
        qctl.addWidget(self.lbl_qr_status)
        qctl.addStretch(1)
        qrow.addLayout(qctl, 1)
        ql_top.addLayout(qrow)
        tab.addWidget(qcard)

        # Diagnostics & Firewall Card
        dcard = CardWidget()
        dl = QVBoxLayout(dcard)
        dl.setContentsMargins(14, 12, 14, 12)
        dl.setSpacing(8)
        dl.addWidget(StrongBodyLabel("🔍 اختبار الاتصال وجدار الحماية"))
        db_row = QHBoxLayout()
        b_diag = PrimaryPushButton("🔍 اختبار الاتصال")
        b_diag.clicked.connect(self.diag_run_async)
        b_fw = PushButton("🛡️ إصلاح الاتصال")
        b_fw.clicked.connect(self.firewall_fix_async)
        b_dcopy = PushButton("📋 نسخ النتائج")
        b_dcopy.clicked.connect(self.diag_copy_results)
        for b in (b_diag, b_fw, b_dcopy):
            db_row.addWidget(b)
        db_row.addStretch(1)
        dl.addLayout(db_row)

        if self.is_admin:
            self.chk_shared_pin = CheckBox("السماح بـ PIN المشترك القديم (بلا اسم موظف). أوقفه بعد تجهيز حسابات الموظفين")
            self.chk_shared_pin.setChecked(self.db.get_setting("mobile_shared_pin_enabled", "0") == "1")

            def set_shared_mobile():
                val = self.chk_shared_pin.isChecked()
                if not val and not messagebox.askyesno(
                    "دخول الموظفين فقط",
                    "إيقاف PIN المشترك؟ تأكد من إنشاء حسابات الموظفين أولاً. الهواتف القديمة ستحتاج الدخول باسم مستخدم وكلمة مرور.",
                    parent=self,
                ):
                    self.chk_shared_pin.blockSignals(True)
                    self.chk_shared_pin.setChecked(True)
                    self.chk_shared_pin.blockSignals(False)
                    return
                self.db.set_setting("mobile_shared_pin_enabled", "1" if val else "0")
                self.db.audit(self.username, "mobile_shared_access", "enabled=%s" % val)

            self.chk_shared_pin.stateChanged.connect(lambda _s: set_shared_mobile())
            dl.addWidget(self.chk_shared_pin)

        self.txt_diag = TextEdit()
        self.txt_diag.setReadOnly(True)
        self.txt_diag.setPlainText("اضغط «اختبار الاتصال».")
        self.txt_diag.setFixedHeight(170)
        dl.addWidget(self.txt_diag)
        self.diag_text = ""
        tab.addWidget(dcard)

        # Request Log Card
        rcard = CardWidget()
        rl = QVBoxLayout(rcard)
        rl.setContentsMargins(14, 12, 14, 12)
        rl.setSpacing(6)
        rl.addWidget(StrongBodyLabel("📋 الطلبات الأخيرة — من يطلب ماذا؟"))
        rbtns = QHBoxLayout()
        b_rref = PushButton("🔄 تحديث الطلبات")
        b_rref.clicked.connect(self.refresh_requests_view)
        b_rclr = PushButton("🗑 مسح السجل")
        b_rclr.clicked.connect(self.clear_requests_view)
        rbtns.addWidget(b_rref)
        rbtns.addWidget(b_rclr)
        rbtns.addStretch(1)
        rl.addLayout(rbtns)

        self.lbl_req_summary = StrongBodyLabel("لا توجد طلبات مسجلة بعد — شغّل السيرفر ثم اضغط «تحديث الطلبات».")
        self.lbl_req_summary.setWordWrap(True)
        rl.addWidget(self.lbl_req_summary)

        self.txt_requests = TextEdit()
        self.txt_requests.setReadOnly(True)
        self.txt_requests.setFont(ui_theme.qfont(10, family="Consolas"))
        self.txt_requests.setPlainText("—")
        self.txt_requests.setFixedHeight(140)
        rl.addWidget(self.txt_requests)
        tab.addWidget(rcard)

        # Pending Print Queue Card
        pcard = CardWidget()
        pl_q = QVBoxLayout(pcard)
        pl_q.setContentsMargins(14, 12, 14, 12)
        pl_q.setSpacing(8)
        pl_q.addWidget(CaptionLabel("1) شغّل السيرفر  2) افتح الرابط  3) أدخل الرمز  4) احفظ الفاتورة  5) اطبعها هنا."))
        pl_q.addWidget(StrongBodyLabel("🧾 بانتظار الطباعة:"))
        self.tree_mobile = TableWidget()
        ui_theme.configure_table(self.tree_mobile, ("رقم الفاتورة", "التاريخ", "الكاشير", "العميل", "الإجمالي", "الدفع"), (140, 140, 130, 180, 130, 100), stretch_cols=(3,), min_height=220)
        pl_q.addWidget(self.tree_mobile, 1)

        mbtns = QHBoxLayout()
        b_show_r = PrimaryPushButton("🧾 عرض الإيصال")
        b_show_r.clicked.connect(self.mobile_show_receipt)
        b_prt = PushButton("🖨️ طباعة")
        b_prt.clicked.connect(self.mobile_print_selected)
        mbtns.addWidget(b_show_r)
        mbtns.addWidget(b_prt)
        if self.is_admin:
            b_med = PushButton("✏️ تعديل")
            b_med.clicked.connect(self.mobile_edit_selected)
            mbtns.addWidget(b_med)
        b_mall = PushButton("📋 كل الفواتير")
        b_mall.clicked.connect(self.mobile_show_all)
        mbtns.addWidget(b_mall)
        mbtns.addStretch(1)
        pl_q.addLayout(mbtns)
        tab.addWidget(pcard)

        self.mobile_rows = []
        self.mobile_refresh()

    def mobile_pin(self):
        try:
            return self.db.ensure_mobile_pin()
        except Exception:
            return "------"

    # v6.53: مصدر واحد للرمز (settings.mobile_pin) وشاشتين بتقرأ منه،
    # والرمز مخفي افتراضياً مع زرار إظهار واحد للاتنين.
    def _pin_visible(self):
        return bool(getattr(self, "_pin_shown", False)) and self.is_admin

    def _pin_text(self, prefix=""):
        pin = self.mobile_pin()
        shown = pin if self._pin_visible() else "••••••"
        return "%s%s" % (prefix, shown)

    def _refresh_pin_labels(self):
        if hasattr(self, "lbl_mobile_pin"):
            self.lbl_mobile_pin.setText(self._pin_text())
        if hasattr(self, "lbl_settings_pin"):
            self.lbl_settings_pin.setText(self._pin_text("رمز الموبايل الحالي (PIN): "))

    def _toggle_pin_visible(self, checked=False):
        self._pin_shown = bool(checked) and self.is_admin
        for name in ("chk_show_pin_mobile", "chk_show_pin_settings"):
            box = getattr(self, name, None)
            if box is not None and box.isChecked() != self._pin_shown:
                box.blockSignals(True)
                box.setChecked(self._pin_shown)
                box.blockSignals(False)
        self._refresh_pin_labels()

    def _mobile_refresh_body(self):
        if not hasattr(self, "tree_mobile"):
            return
        self.mobile_rows = self.db.pending_phone_invoices()
        if not self.mobile_rows:
            ui_theme.set_table_rows(self.tree_mobile, [("لا توجد فواتير بانتظار الطباعة", "—", "—", "—", "—", "—")])
        else:
            ui_theme.set_table_rows(
                self.tree_mobile,
                [
                    (s["invoice_no"], ar_date(s["date"]), s["cashier"], s.get("customer_name", "") or "عميل نقدي", money(s["total"]), s["payment_method"])
                    for s in self.mobile_rows
                ],
            )
        self._mobile_update_labels()
        self._update_pin_notices()
        self._update_unassigned_stock()

    def mobile_refresh(self, *args, **kwargs):
        """v7.32: كل الشاشة تحت حماية واحدة — أي فشل في أول استعلام أو في آخره
        بيتسجل في error.log وبيظهر بكود على الشاشة، والشاشة بتفضل شغالة بآخر
        قيم صح. قبل كده كان `except Exception: pass` بيغطي نص الجسم بس."""
        try:
            return self._mobile_refresh_body(*args, **kwargs)
        except Exception as exc:
            return ui_failures.screen_failed(self, exc, "ui_tabs_system.mobile_refresh", caption="lbl_live_update")

    def _update_unassigned_stock(self):
        """v7.25: سطر واحد للمدير بعدد الأصناف اللي مش متعيّنة لفرع."""
        try:
            if not hasattr(self, "btn_unassigned"):
                return
            if not self.is_admin:
                self.btn_unassigned.setVisible(False)
                return
            n = self.db.unassigned_stock_count()
            if n > 0:
                self.btn_unassigned.setText(
                    "فيه %d صنف مش متعيّن لفرع — مش بيظهروا للكاشير. اضغط عشان تعتمدهم على فرع." % n)
                self.btn_unassigned.setStyleSheet(f"color: {self.pal['warning']};")
                self.btn_unassigned.setVisible(True)
            else:
                self.btn_unassigned.setVisible(False)
        except Exception:
            pass

    def unassigned_stock_dialog(self):
        """v7.25: المدير بيعتمد المخزون غير المعيّن على فرع بنفسه.

        مفيش أي نقل تلقائي — الشاشة بتقول العدد والفرع اللي هياخدهم،
        والحفظ بيحصل بس لما يدوس الزرار.
        """
        try:
            n = self.db.unassigned_stock_count()
        except Exception as e:
            messagebox.showerror("خطأ", str(e), parent=self)
            return
        if n <= 0:
            self._update_unassigned_stock()
            return
        branches = [b for b in self.db.list_branches(active_only=True)]
        if not branches:
            messagebox.showerror("خطأ", "مفيش فروع. اعمل فرع الأول من «🏬 الفروع».", parent=self)
            return
        win = QDialog(self)
        win.setWindowTitle("اعتماد المخزون على فرع")
        win.setLayoutDirection(Qt.RightToLeft)
        win.setStyleSheet(ui_theme.window_qss())
        lay = QVBoxLayout(win)
        lay.setContentsMargins(16, 14, 16, 14)
        lay.setSpacing(8)
        lay.addWidget(StrongBodyLabel("فيه %d صنف مخزونهم مش متعيّن لفرع." % n))
        lay.addWidget(CaptionLabel(
            "الأصناف دي مابتفضلش ظاهرة للكاشير المحصور في فرع. اختار الفرع اللي "
            "هياخدهم، ومفيش أي حاجة هتتغير قبل ما تدوس «اعتمدهم»."))
        lay.addWidget(CaptionLabel("الفرع:"))
        cb = ComboBox()
        cb.addItems([b["name"] for b in branches])
        lay.addWidget(cb)

        def do_it():
            idx = cb.currentIndex()
            if idx < 0 or idx >= len(branches):
                return
            b = branches[idx]
            if not messagebox.askyesno(
                    "اعتماد المخزون",
                    "هيتنقل %d صنف لفرع «%s». مفيش رجوع تلقائي بعد كده. أأكد؟" % (n, b["name"]),
                    parent=win):
                return
            try:
                moved = self.db.adopt_unassigned_stock(self.username, b["id"])
            except (ValueError, PermissionError) as e:
                messagebox.showerror("خطأ", str(e), parent=win)
                return
            win.accept()
            self._update_unassigned_stock()
            messagebox.showinfo("تم", "اتعتمد %d صنف على فرع «%s»." % (moved, b["name"]), parent=self)

        b_ok = PrimaryPushButton("اعتمدهم على الفرع ده")
        b_ok.clicked.connect(do_it)
        lay.addWidget(b_ok)
        ui_theme.fit_dialog_widget(win, 520, 300)
        win.exec()

    def _update_pin_notices(self):
        """v7.20: حالة الـ PIN المشترك + حقيقة الشبكة غير المشفّرة.

        مفيش بلوك ومفيش ناج — سطر واحد ثابت على الشاشة بيقول الحقيقة،
        والسطر التاني بيظهر بس لو الـ PIN لسه شغّال وفيه HTTPS متاح.
        """
        try:
            enabled = self.db.get_setting("mobile_shared_pin_enabled", "0") == "1"
        except Exception:
            enabled = False
        try:
            if enabled:
                self.lbl_pin_notice.setText(
                    "الـ PIN المشترك لسه شغّال — كل موظف محتاج حساب باسمه من شاشة المستخدمين.")
                self.lbl_pin_notice.setStyleSheet(f"color: {self.pal['warning']};")
            else:
                self.lbl_pin_notice.setText(
                    "الـ PIN المشترك اتقفل — كل موظف محتاج حساب باسمه من شاشة المستخدمين.")
                self.lbl_pin_notice.setStyleSheet(f"color: {self.pal['success']};")
        except Exception:
            pass
        try:
            https_url = self._https_url()
            if enabled and https_url:
                self.lbl_net_notice.setText(
                    "على شبكة الهوت سبوت الـ PIN وكلمات المرور بتمشي غير مشفّرة على بورت 8080 — الرابط المشفّر: %s"
                    % https_url)
                self.lbl_net_notice.setStyleSheet(f"color: {self.pal['warning']};")
            else:
                self.lbl_net_notice.setText("")
        except Exception:
            pass

    def _mobile_update_labels(self):
        try:
            running = getattr(self, "mobile_server", None) is not None and self.mobile_server.running
            if running:
                self.lbl_mobile_status.setText("السيرفر: يعمل")
                self.lbl_mobile_status.setStyleSheet(f"color: {self.pal['success']};")
                self.lbl_mobile_url.setText("الرابط: %s" % self.mobile_server.url)
                self.btn_mobile_start.setText("⏹ إيقاف السيرفر")
            else:
                self.lbl_mobile_status.setText("السيرفر: متوقف")
                self.lbl_mobile_status.setStyleSheet(f"color: {self.pal['danger']};")
                self.lbl_mobile_url.setText("الرابط: —")
                self.btn_mobile_start.setText("تشغيل السيرفر")
            self._refresh_pin_labels()
        except Exception:
            pass
        self._mobile_update_url_list()

    def _copy_text(self, text):
        try:
            QApplication.clipboard().setText(str(text or ""))
            self.show_banner("تم نسخ: %s" % text, "success")
        except Exception:
            pass

    def _mobile_update_url_list(self, force=False):
        try:
            if not hasattr(self, "txt_mobile_urls"):
                return
            urls = []
            if mobile_server is not None:
                try:
                    urls = mobile_server.mobile_urls(8080)
                except Exception:
                    urls = []
            if not urls:
                urls = [{"ip": "—", "label": "لا توجد شبكة", "adapter": "", "url": "لا يوجد عنوان شبكة — تأكد من اتصال الكمبيوتر بالواي فاي"}]
            # v6.35: the 3s live tick recreated every copy button on each pass,
            # piling up deleted widgets for minutes — that churn is what froze
            # the window. Rebuild only when the address list actually changed.
            signature = tuple((u["ip"], u["url"]) for u in urls)
            if not force and signature == getattr(self, "_url_list_sig", None):
                return
            self._url_list_sig = signature
            self.txt_mobile_urls.setPlainText("\n".join("%s  (%s)" % (u["url"], u["label"]) for u in urls))
            while self._url_btns_layout.count():
                item = self._url_btns_layout.takeAt(0)
                if item.widget():
                    item.widget().deleteLater()
            for u in urls:
                if u["url"].startswith("http"):
                    b = PushButton("📋 نسخ %s" % u["ip"])
                    b.clicked.connect(lambda _c=False, t=u["url"]: self._copy_text(t))
                    self._url_btns_layout.addWidget(b)
            self._url_btns_layout.addStretch(1)

            try:
                hurl = self._https_url()
                if hurl:
                    self.lbl_https_url.setText("الرابط الآمن: %s" % hurl)
                elif getattr(self, "mobile_server", None) is not None and getattr(self.mobile_server, "https_error", ""):
                    self.lbl_https_url.setText("الرابط الآمن: — (%s)" % self.mobile_server.https_error)
                else:
                    self.lbl_https_url.setText("الرابط الآمن: — (شغّل السيرفر أولاً)")
            except Exception:
                pass
            self._qr_refresh()
        except Exception:
            pass

    def _https_url(self):
        try:
            srv = getattr(self, "mobile_server", None)
            if srv is not None and getattr(srv, "https_running", False):
                urls = srv.https_url_list
                if urls:
                    return urls[0]["url"]
        except Exception:
            pass
        return ""

    def _qr_url_choices(self):
        urls = []
        try:
            srv = getattr(self, "mobile_server", None)
            if srv is not None and getattr(srv, "https_running", False):
                urls += [u["url"] for u in srv.https_url_list if u["url"].startswith("https")]
            if mobile_server is not None:
                urls += [u["url"] for u in mobile_server.mobile_urls(8080) if u["url"].startswith("http")]
        except Exception:
            pass
        try:
            pin = self.db.ensure_mobile_pin() if getattr(self, "mobile_server", None) else ""
        except Exception:
            pin = ""
        seen = set()
        out = []
        for url in urls:
            qr_url = qr_url_with_pin(url, pin)
            if qr_url and qr_url not in seen:
                seen.add(qr_url)
                out.append(qr_url)
        return out

    def _qr_status(self, running, url=""):
        try:
            if not hasattr(self, "lbl_qr_status"):
                return
            now = datetime.now().strftime("%H:%M")  # v6.57: ساعة ودقيقة، زي باقي الشاشات
            self.lbl_qr_status.setText(("QR حي — %s" if running else "QR متوقف — %s") % now)
        except Exception:
            pass

    def _qr_refresh(self, *_args):
        try:
            if not hasattr(self, "qr_label"):
                return
            running = getattr(self, "mobile_server", None) is not None and self.mobile_server.running
            choices = self._qr_url_choices()
            cur = self.cmb_qr_url.currentText().strip()
            existing_items = [self.cmb_qr_url.itemText(i) for i in range(self.cmb_qr_url.count())]
            if existing_items != choices:
                self.cmb_qr_url.blockSignals(True)
                self.cmb_qr_url.clear()
                self.cmb_qr_url.addItems(choices)
                if cur in choices:
                    self.cmb_qr_url.setCurrentText(cur)
                self.cmb_qr_url.blockSignals(False)
            url = self.cmb_qr_url.currentText().strip()
            if not running:
                self.lbl_qr_url.setText("— السيرفر متوقف —")
                if getattr(self, "_qr_drawn_running", None) is not False:
                    self.qr_label.clear()
                    self.qr_label.setText("شغّل السيرفر أولاً\nلعرض رمز QR")
                    self._qr_drawn_url = None
                    self._qr_drawn_running = False
                self.lbl_qr_note.setText("السيرفر متوقف — شغّله أولاً.")
                self._qr_status(False)
                return

            self.lbl_qr_url.setText(url or "— لا يوجد رابط —")
            if url and url == getattr(self, "_qr_drawn_url", None) and getattr(self, "_qr_drawn_running", None) is True:
                self._qr_status(True, url)
                return

            if qrgen is None:
                raise RuntimeError("ملف qrgen.py غير موجود")
            if not url or not url.startswith("http"):
                raise RuntimeError("لا يوجد رابط صالح")
            qr = qrgen.encode_qr(url)
            n = qr.size
            border = 4
            total = n + 2 * border
            cell = max(4, min(8, 260 // max(total, 1)))
            px = total * cell
            img = QImage(px, px, QImage.Format_RGB32)
            img.fill(QColor("white"))
            painter = QPainter(img)
            black = QColor("black")
            for y in range(n):
                for x in range(n):
                    if qr.modules[y][x]:
                        painter.fillRect((x + border) * cell, (y + border) * cell, cell, cell, black)
            painter.end()
            self.qr_label.setFixedSize(max(220, px), max(220, px))
            self.qr_label.setPixmap(QPixmap.fromImage(img))
            self._qr_drawn_url = url
            self._qr_drawn_running = True
            if url.startswith("https"):
                self.lbl_qr_note.setText("امسح الرمز للدخول والمسح بالكاميرا. أول مرة: «متقدم» ثم «المتابعة». الكود يحتوي PIN — لا تشارك صورته.")
            else:
                self.lbl_qr_note.setText("HTTPS غير متاح حالياً — الفواتير تعمل، لكن المسح الحي يحتاج الرابط الآمن.")
            self._qr_status(True, url)
        except Exception as e:
            self._qr_drawn_url = None
            self._qr_drawn_running = None
            self.qr_label.clear()
            self.qr_label.setText(self.cmb_qr_url.currentText().strip() or "—")
            self.lbl_qr_note.setText("تعذّر رسم QR (%s) — انسخ الرابط بالزر." % e)
            self._qr_status(getattr(self, "mobile_server", None) is not None and self.mobile_server.running)

    def open_mobile_site_on_pc(self):
        if mobile_server is None:
            messagebox.showerror("خطأ", "ملف mobile_server.py غير موجود", parent=self)
            return
        running = getattr(self, "mobile_server", None) is not None and self.mobile_server.running
        if not running:
            self.show_banner("جارٍ تشغيل السيرفر…", "info")
            self.mobile_toggle_server()
            QTimer.singleShot(1000, self._open_local_site)
        else:
            self._open_local_site()

    def _open_local_site(self):
        url = "http://127.0.0.1:8080/"
        running = getattr(self, "mobile_server", None) is not None and self.mobile_server.running
        if not running:
            messagebox.showerror("خطأ", "تعذّر تشغيل السيرفر على 8080 — تأكد أنه لا يعمل سيرفر آخر.", parent=self)
            return
        try:
            webbrowser.open(url)
            self.show_banner("تم الفتح (%s) — أدخل PIN." % url, "success")
        except Exception as e:
            messagebox.showerror("خطأ", "تعذّر فتح المتصفح: %s" % e, parent=self)

    def diag_copy_results(self):
        if getattr(self, "diag_text", ""):
            self._copy_text(self.diag_text)
        else:
            messagebox.showinfo("تنبيه", "شغّل «اختبار الاتصال» أولاً", parent=self)

    def _diag_http_get(self, url):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "PharmacyDiag/1.0"})
            with urllib.request.urlopen(req, timeout=3) as r:
                r.read(200)
            return True, "رد السيرفر (HTTP %d)" % r.status
        except urllib.error.HTTPError as e:
            return True, "رد السيرفر (HTTP %d — السيرفر شغال)" % e.code
        except Exception as e:
            reason = str(getattr(e, "reason", e))
            if "timed out" in reason.lower() or "timeout" in reason.lower():
                return False, "انتهت المهلة (Timeout) — مثل خطأ الهاتف تماماً"
            return False, "تعذر الوصول: %s" % reason

    def _diag_https_get(self, url):
        try:
            ctx = ssl._create_unverified_context()
            req = urllib.request.Request(url, headers={"User-Agent": "PharmacyDiag/1.0"})
            with urllib.request.urlopen(req, timeout=3, context=ctx) as r:
                r.read(200)
            return True, "رد السيرفر (HTTPS %d)" % r.status
        except urllib.error.HTTPError as e:
            return True, "رد السيرفر (HTTPS %d — السيرفر شغال)" % e.code
        except Exception as e:
            if "timeout" in str(e).lower():
                return False, "انتهت المهلة (Timeout)"
            return False, "تعذر الوصول: %s" % e

    def _diag_run(self):
        lines = []
        running = getattr(self, "mobile_server", None) is not None and self.mobile_server.running
        lines.append("✅ السيرفر يعمل" if running else "❌ السيرفر متوقف — شغّله أولاً")
        ok, detail = self._diag_http_get("http://127.0.0.1:8080/")
        lines.append(("✅ اختبار من الكمبيوتر نفسه (8080): %s" if ok else "❌ اختبار من الكمبيوتر نفسه (8080): %s") % detail)
        ok, detail = self._diag_https_get("https://127.0.0.1:8443/")
        if ok:
            lines.append("✅ اختبار HTTPS (8443): %s" % detail)
        else:
            lines.append("❌ اختبار HTTPS (8443): %s — تأكد من الشهادة." % detail)
        try:
            srv = getattr(self, "mobile_server", None)
            if srv is not None:
                if getattr(srv, "cert_regenerated", False):
                    lines.append("✅ الشهادة: تم توليد شهادة جديدة تغطي عناوين الكمبيوتر الحالية.")
                elif getattr(srv, "cert_covers_current_ip", None) is False:
                    lines.append("⚠️ الشهادة: لا تغطي عنوان الكمبيوتر الحالي — أعد تشغيل السيرفر.")
                elif getattr(srv, "cert_covers_current_ip", None) is True:
                    lines.append("✅ الشهادة: تغطي عنوان الكمبيوتر الحالي.")
        except Exception:
            pass
        urls = []
        if mobile_server is not None:
            try:
                urls = mobile_server.mobile_urls(8080)
            except Exception:
                urls = []
        if not urls:
            lines.append("❌ لا يوجد عنوان شبكة — فعّل الواي فاي.")
        for u in urls:
            ok, detail = self._diag_http_get(u["url"] + "/")
            lines.append(("✅" if ok else "❌") + " رابط %s (%s): %s" % (u["url"], u["label"], detail))
        if firewall is None:
            lines.append("❓ فحص الفايروول: ملف firewall.py غير موجود.")
        else:
            try:
                st = firewall.firewall_status()
                ports = st.get("ports") or {}
                if st.get("exists") is True:
                    lines.append("✅ الفايروول: 8080 و 8443 مفتوحان (خاص + عام).")
                elif ports:
                    for port in (8080, 8443):
                        info = ports.get(port) or {}
                        priv, pub = info.get("private"), info.get("public")
                        if priv and pub:
                            lines.append("✅ الفايروول: البورت %d مفتوح (خاص + عام)." % port)
                        elif priv and not pub:
                            lines.append("❌ الفايروول: البورت %d مفتوح للشبكات الخاصة فقط — اضغط «إصلاح الاتصال»." % port)
                        elif pub and not priv:
                            lines.append("❌ الفايروول: البورت %d مفتوح للشبكات العامة فقط — اضغط «إصلاح الاتصال»." % port)
                        else:
                            lines.append("❌ الفايروول: لا توجد قاعدة للبورت %d — اضغط «إصلاح الاتصال»." % port)
                else:
                    lines.append("❓ جدار الحماية: %s" % st.get("message", "تعذر الفحص"))
                if not st.get("admin"):
                    lines.append("⚠️ البرنامج لا يعمل كمسؤول.")
            except Exception as e:
                lines.append("❓ جدار الحماية: تعذر الفحص (%s)" % e)
        # v6.82: الشبكات المسموحة للدريفر + آخر محاولة اتصال اترفضت — في
        # التشخيص نفسه عشان السبب يبان بدل ما يفضل صامت.
        if firewall is not None:
            try:
                lines.extend(firewall.status_lines(self.db))
            except Exception:
                pass
        try:
            if hotspot is not None:
                st = hotspot.get_hotspot_status()
                if st.get("state") == "On":
                    lines.append("✅ هوت سبوت ويندوز يعمل — الشبكة: %s" % (st.get("ssid") or "؟"))
                elif st.get("state") == "Off":
                    lines.append("ℹ️ هوت سبوت ويندوز متوقف.")
                else:
                    lines.append("❓ حالة هوت سبوت ويندوز: %s" % (st.get("error") or ""))
        except Exception as e:
            lines.append("❓ حالة هوت سبوت ويندوز: تعذر الفحص (%s)" % e)
        return "\n".join(lines)

    def diag_run_async(self):
        self.show_banner("جارٍ الاختبار…", "info")
        threading.Thread(target=lambda: self._ui_post(lambda txt=self._diag_run(): self._diag_show(txt)), daemon=True).start()

    def _diag_show(self, text):
        self.diag_text = text
        if hasattr(self, "txt_diag"):
            self.txt_diag.setPlainText(text)
        self.show_banner("اكتمل الاختبار.", "info")

    def refresh_requests_view(self):
        try:
            srv = getattr(self, "mobile_server", None)
            if srv is None or not srv.running:
                self.lbl_req_summary.setText("السيرفر متوقف — شغّله أولاً لعرض الطلبات.")
                self._set_requests_text("—")
                return
            sm = srv.request_summary()
            total = sm.get("total", 0)
            by_ip = sm.get("by_ip") or []
            by_path = sm.get("by_path") or []
            by_status = sm.get("by_status") or []
            top_ip = by_ip[0] if by_ip else None
            summary = "إجمالي الطلبات منذ تشغيل السيرفر: %d" % total
            if top_ip:
                summary += " — أكثر IP طلباً: %s (%d طلب)" % (top_ip[0], top_ip[1])
            self.lbl_req_summary.setText(summary)
            lines = []
            if by_ip:
                lines.append("حسب الجهاز (IP): " + ", ".join("%s: %d" % (ip, n) for ip, n in by_ip))
            if by_path:
                lines.append("حسب المسار: " + ", ".join("%s: %d" % (pa, n) for pa, n in by_path[:6]))
            if by_status:
                lines.append("حسب النتيجة: " + ", ".join("%s: %d" % (st, n) for st, n in by_status))
            lines.append("")
            for r in sm.get("recent") or []:
                lines.append("%s  %-15s %-4s %-28s %s  %s" % (r.get("t", ""), r.get("ip", ""), r.get("method", ""), r.get("path", "")[:28], r.get("status", ""), r.get("ua", "")))
            if not (sm.get("recent") or []):
                lines.append("لا توجد طلبات بعد — افتح صفحة الموبايل وستظهر هنا.")
            self._set_requests_text("\n".join(lines))
        except Exception as e:
            self.lbl_req_summary.setText("تعذّر عرض الطلبات: %s" % e)

    def _set_requests_text(self, text):
        if hasattr(self, "txt_requests"):
            self.txt_requests.setPlainText(text)

    def clear_requests_view(self):
        srv = getattr(self, "mobile_server", None)
        if srv is not None:
            srv.clear_request_log()
        self.refresh_requests_view()

    def firewall_fix_async(self):
        if firewall is None:
            messagebox.showerror("خطأ", "ملف firewall.py غير موجود", parent=self)
            return
        self.show_banner("جارٍ فتح البورتين…", "info")

        def _work():
            ok, msg = firewall.add_rule()
            self._ui_post(lambda: self._firewall_fix_done(ok, msg))

        threading.Thread(target=_work, daemon=True).start()

    def _firewall_fix_done(self, ok, msg):
        if ok:
            self.show_banner(msg, "success")
            messagebox.showinfo("جدار الحماية", msg, parent=self)
        else:
            self.show_banner(msg, "error")
            messagebox.showerror("جدار الحماية", msg, parent=self)
        self.diag_run_async()

    def mobile_toggle_server(self):
        if mobile_server is None:
            messagebox.showerror("خطأ", "ملف mobile_server.py غير موجود", parent=self)
            return
        if getattr(self, "mobile_server", None) is not None and self.mobile_server.running:
            try:
                self.mobile_server.stop()
            except Exception:
                pass
            self.mobile_server = None
            self.show_banner("تم إيقاف سيرفر الموبايل", "info")
        else:
            srv = mobile_server.MobileServer(db_path=self.db.path, port=8080)
            if not srv.start():
                detail = getattr(srv, "start_error", "") or "تعذر تشغيل السيرفر على المنفذ 8080."
                messagebox.showerror("خطأ", detail, parent=self)
                return
            self.mobile_server = srv
            self.db.audit(self.username, "mobile_server_start", srv.url)
            if getattr(srv, "https_running", False):
                self.show_banner("🟢 سيرفر الموبايل يعمل — %s — HTTPS: %s" % (srv.url, srv.https_url), "success")
            else:
                self.show_banner("🟢 سيرفر الموبايل يعمل على HTTP فقط (%s)" % (getattr(srv, "https_error", "") or ""), "info")
        self._mobile_update_labels()

    def regenerate_mobile_pin_ui(self):
        if not self.is_admin:
            messagebox.showerror("صلاحيات", "تغيير رمز الموبايل صلاحية المدير فقط", parent=self)
            return
        pin = self.db.regenerate_mobile_pin()
        self.db.audit(self.username, "mobile_pin_regen", "")
        self._mobile_update_labels()
        messagebox.showinfo("رمز جديد", "رمز الموبايل الجديد (PIN): %s\nأدخله على الهاتف عند الطلب." % pin, parent=self)

    def _hotspot_available(self):
        if hotspot is None:
            messagebox.showerror("خطأ", "ملف hotspot.py غير موجود", parent=self)
            return False
        return True

    def _hotspot_done(self, ok, msg, refresh=True):
        if ok:
            self.show_banner(msg, "success")
            try:
                self.db.audit(self.username, "hotspot_action", msg[:200])
            except Exception:
                pass
        else:
            self.show_banner(msg, "error")
            messagebox.showerror("هوت سبوت ويندوز", msg, parent=self)
        if refresh:
            self.hotspot_refresh_async()
            self._mobile_update_labels()

    def _hotspot_run(self, fn, what):
        if not self._hotspot_available():
            return
        self.show_banner("جارٍ %s — انتظر لحظات..." % what, "info")
        self.btn_hotspot_start.setEnabled(False)
        self.btn_hotspot_stop.setEnabled(False)

        def _done(ok, msg):
            self.btn_hotspot_start.setEnabled(True)
            self.btn_hotspot_stop.setEnabled(True)
            self._hotspot_done(ok, msg)

        hotspot.run_in_thread(fn, done=lambda ok, msg: self._ui_post(lambda: _done(ok, msg)))

    def hotspot_start_async(self):
        self._hotspot_run(hotspot.start_hotspot, "تشغيل هوت سبوت ويندوز")

    def hotspot_stop_async(self):
        self._hotspot_run(hotspot.stop_hotspot, "إيقاف هوت سبوت ويندوز")

    def hotspot_refresh_async(self):
        if not self._hotspot_available():
            return

        def _apply(st):
            state = st.get("state", "Unknown")
            ssid = (st.get("ssid") or "").strip()
            pc_name = ""
            try:
                pc_name = hotspot.pc_hostname()
            except Exception:
                pass
            if state == "On":
                self.lbl_hotspot_status.setText("هوت سبوت ويندوز: 🟢 يعمل — الشبكة: %s" % (ssid or "؟"))
                self.lbl_hotspot_status.setStyleSheet(f"color: {self.pal['success']};")
            elif state == "Off":
                self.lbl_hotspot_status.setText("هوت سبوت ويندوز: 🔴 متوقف")
                self.lbl_hotspot_status.setStyleSheet(f"color: {self.pal['danger']};")
            else:
                self.lbl_hotspot_status.setText("هوت سبوت ويندوز: ❓ غير معروف — %s" % (st.get("error", "") or "اضغط «تشغيل»"))
                self.lbl_hotspot_status.setStyleSheet(f"color: {self.pal['warning']};")
            if ssid:
                self.lbl_hotspot_info.setText("الشبكة: %s — كلمة المرور من إعدادات ويندوز." % ssid)
            elif pc_name:
                self.lbl_hotspot_info.setText("اسم الكمبيوتر: %s — الاسم وكلمة المرور من إعدادات ويندوز." % pc_name)

        threading.Thread(target=lambda: self._ui_post(lambda st=hotspot.get_hotspot_status(): _apply(st)), daemon=True).start()

    def hotspot_open_settings(self):
        if not self._hotspot_available():
            return
        if hotspot.open_hotspot_settings():
            self.show_banner("تم فتح إعدادات الهوت سبوت في ويندوز.", "info")
        else:
            messagebox.showinfo("الإعدادات", "افتح يدوياً: الإعدادات > الشبكة والإنترنت > نقطة الاتصال المحمولة", parent=self)

    def _selected_mobile_sale(self):
        idx = ui_theme.selected_row_index(self.tree_mobile)
        if idx is None or idx >= len(self.mobile_rows):
            messagebox.showinfo("تنبيه", "اختر فاتورة من القائمة أولاً", parent=self)
            return None
        return self.mobile_rows[idx]

    def receipt_lines_for_sale(self, sale):
        items = self.db.get_grouped_sale_items(sale["id"])
        _name = self.db.get_setting("pharmacy_name", "صيدلية المؤسسة") or "صيدلية المؤسسة"
        lines = [_name]
        _phone = self.db.get_setting("pharmacy_phone", "")
        if _phone:
            lines.append("تليفون: %s" % _phone)
        lines += ["فاتورة: %s" % sale["invoice_no"], "التاريخ: %s" % ar_date(sale["date"]), "-" * 34]
        _line_disc_total = 0.0
        for it in items:
            _ld = float(it.get("line_discount") or 0)
            _line_disc_total += _ld
            _txt = "%s x%s @ %s = %s" % (it["trade_en"], it["qty_display"], money(it["unit_price"]), money(it["line_total"]))
            if _ld:
                _txt += "  (خصم: %s)" % money(_ld)
            lines.append(_txt)
            _dv = (it.get("dosage_value") or "").strip()
            if _dv:
                lines.append("   الجرعة: %s" % _dv)
        lines.append("-" * 34)
        _inv_disc = self.db.sale_discount_total(sale)
        _total_disc = _line_disc_total + _inv_disc
        if _total_disc:
            lines.append("المجموع قبل الخصم: %s" % money(float(sale["subtotal"] or 0) + _line_disc_total))
            lines.append("خصم الأصناف: %s" % money(_line_disc_total))
            _pct = float(sale["discount_pct"] or 0) if "discount_pct" in sale.keys() else 0.0
            if _pct:
                lines.append("خصم الفاتورة: %s%% = %s" % (("%g" % _pct),
                                                          money(round(float(sale["subtotal"] or 0) * _pct / 100.0, 2))))
            if float(sale["discount"] or 0):
                lines.append("خصم الفاتورة (مبلغ): %s" % money(sale["discount"]))
            _extra = float(sale["extra_discount"] or 0) if "extra_discount" in sale.keys() else 0.0
            if _extra:
                lines.append("خصم إضافي: %s" % money(_extra))
            lines.append("إجمالي الخصم: %s" % money(_total_disc))
        # v7.01: رسوم التوصيل سطر باسمه على الفاتورة (لو الفاتورة عليها رسوم).
        _fee = float(sale.get("delivery_fee") or 0) if "delivery_fee" in sale.keys() else 0.0
        if _fee:
            lines.append("رسوم التوصيل: %s" % money(_fee))
        _pay_ar = {"cash": "نقدي", "card": "كارت", "wallet": "محفظة",
                   "credit": "آجل", "prepaid": "مدفوع مقدماً"}.get(
                       sale.get("payment_method"), sale.get("payment_method") or "")
        lines += ["الإجمالي: %s" % money(sale["total"]),
                  "الدفع: %s — المدفوع: %s   الباقي: %s" % (
                      _pay_ar, money(sale["paid"]), money(sale["change_amount"])),
                  "شكراً لزيارتك"]
        return lines

    def mobile_show_receipt(self):
        sale = self._selected_mobile_sale()
        if sale:
            self._open_receipt_window(sale)

    def _printer_settings(self):
        defaults = {"type": "windows", "name": "", "width": "80mm", "kick": False, "cp864": 37, "cp1256": 50}
        if receipt_printer is None:
            return defaults
        g = self.db.get_setting
        try:
            cp864 = int(g(receipt_printer.SETTING_CP864_PAGE, "37") or 37)
        except (TypeError, ValueError):
            cp864 = 37
        try:
            cp1256 = int(g(receipt_printer.SETTING_CP1256_PAGE, "50") or 50)
        except (TypeError, ValueError):
            cp1256 = 50
        ptype = g(receipt_printer.SETTING_PRINTER_TYPE, "windows") or "windows"
        return {
            "type": ptype if ptype in ("windows", "escpos") else "windows",
            "name": g(receipt_printer.SETTING_PRINTER_NAME, "") or "",
            "width": g(receipt_printer.SETTING_PRINTER_WIDTH, "80mm") or "80mm",
            "kick": (g(receipt_printer.SETTING_PRINTER_KICK, "0") or "0") == "1",
            "cp864": max(0, min(255, cp864)),
            "cp1256": max(0, min(255, cp1256)),
        }

    def _print_lines(self, lines, filename, is_cash=False, escpos_data=None):
        if receipt_printer is None:
            path = os.path.join(BASE, filename)
            try:
                with open(path, "w", encoding="utf-8") as f:
                    f.write("\n".join(lines))
            except Exception as e:
                return False, "تعذر حفظ الإيصال: %s" % e, path
            if os.name == "nt":
                # v7.02: من غير printer.py منقدرش نعرف إذا فيه طابعة،
                # فمنقولش «طُبعت» — بنقول إنها اتبعتت للطباعة.
                try:
                    os.startfile(path, "print")
                except Exception as e:
                    return False, "لم تُطبع: %s" % e, path
                return True, "اتبعتت للطباعة على الطابعة الافتراضية — راجع الطابعة", path
            return False, "حُفظ في:\n%s" % path, path
        try:
            receipt_printer.prune_receipts(BASE)
        except Exception:
            pass
        try:
            path = receipt_printer.save_text(BASE, filename, "\n".join(lines))
        except Exception as e:
            return False, "تعذر حفظ الإيصال: %s" % e, os.path.join(BASE, filename)
        ps = self._printer_settings()
        note = ""
        if ps["type"] == "escpos":
            if os.name != "nt":
                note = "الطباعة المباشرة ESC/POS متاحة على ويندوز فقط — "
            else:
                if escpos_data is None:
                    escpos_data = receipt_printer.build_escpos_receipt(
                        lines, width_chars=receipt_printer.width_chars_for(ps["width"]),
                        kick=bool(ps["kick"] and is_cash), cp864_page=ps["cp864"], cp1256_page=ps["cp1256"],
                    )
                ok, msg = receipt_printer.send_raw_windows(ps["name"], escpos_data)
                if ok:
                    return True, "اتبعتت للطباعة مباشرة على طابعة ESC/POS (%s)" % ps["name"], path
                note = "تعذّرت الطباعة المباشرة (%s) — " % msg
        if os.name == "nt":
            # v7.02: مسار الطباعة عبر ويندوز مش بيقول إذا الورقة طلعت —
            # الرسالة بقت «اتبعتت للطباعة»، ومفيش طابعة = رسالة واضحة.
            _ok, _msg = receipt_printer.shell_print(path)
            return _ok, note + _msg, path
        return False, note + "حُفظ في:\n%s" % path, path

    def _pos_receipt_print(self, win, inv, lines, pay):
        ok, msg, path = self._print_lines(lines, "receipt_%s.txt" % inv.replace("-", "_"), is_cash=(pay == "cash"))
        if ok:
            self.show_banner("🖨️ الفاتورة %s: %s" % (inv, msg), "success")
            win.accept()
        else:
            messagebox.showinfo("لم تُطبع بعد", "حُفظ في:\n%s\n%s" % (path, msg), parent=win)

    def _open_receipt_window(self, sale):
        lines = self.receipt_lines_for_sale(sale)

        def do_print(dlg):
            ok, msg, path = self._print_lines(
                lines, "receipt_%s.txt" % sale["invoice_no"].replace("-", "_"),
                is_cash=(sale.get("payment_method") == "cash"),
            )
            if not ok:
                messagebox.showinfo("لم تُطبع بعد", "حُفظ في:\n%s\n%s — وستبقى في «بانتظار الطباعة»." % (path, msg), parent=dlg)
                return
            try:
                self.db.mark_printed(sale["id"])
                self.db.audit(self.username, "mobile_print", sale["invoice_no"])
            except Exception:
                pass
            self.mobile_refresh()
            self.show_banner("🖨️ الفاتورة %s: %s" % (sale["invoice_no"], msg), "success")
            dlg.accept()

        messagebox.TextViewerDialog(
            self, "إيصال %s" % sale["invoice_no"], "\n".join(lines), width=540, height=500, monospace=True,
            extra_buttons=[("🖨️ طباعة", do_print, True)],
        ).exec()

    def mobile_print_selected(self):
        sale = self._selected_mobile_sale()
        if sale:
            self._open_receipt_window(sale)

    def mobile_show_all(self):
        rows = self.db.phone_invoices(limit=50)
        lines = ["فواتير الهاتف (الأحدث أولاً — %d فاتورة):\n" % len(rows)]
        for s in rows:
            done = "مطبوعة %s" % ar_datetime(s["printed_at"]) if s.get("printed_at") else "بانتظار الطباعة"
            lines.append("- %s | %s | %s | %s | %s" % (s["invoice_no"], ar_date(s["date"]), money(s["total"]), s["payment_method"], done))
        if not rows:
            lines.append("لا توجد فواتير من الهاتف بعد.")
        messagebox.TextViewerDialog(self, "كل فواتير الهاتف", "\n".join(lines), width=760).exec()

    # =========================================================================
    # Settings & Logs (Tab 7)
    # =========================================================================
    def build_settings(self, outer=None):
        container = outer or self._tab_widgets[7]
        outer_lay = QVBoxLayout(container)
        outer_lay.setContentsMargins(0, 0, 0, 0)
        scroll, _inner, f = ui_theme.make_scroll_page("settingsInner")
        outer_lay.addWidget(scroll)
        self._settings_layout = f

        _hdr, _ = ui_theme.page_header(
            "إعدادات النظام",
            "بيانات الصيدلية، المظهر والخط، الطباعة، المستخدمون، النسخ الاحتياطي والتحديثات.",
        )
        f.addWidget(_hdr)

        # Pharmacy Identity
        c_ph = CardWidget()
        l_ph = QVBoxLayout(c_ph)
        l_ph.setContentsMargins(14, 12, 14, 12)
        l_ph.setSpacing(6)
        l_ph.addWidget(StrongBodyLabel("🏥 بيانات الصيدلية"))
        l_ph.addWidget(CaptionLabel("اسم الصيدلية:"))
        self.e_pharmacy = LineEdit()
        row = self.db.conn.execute("SELECT value FROM settings WHERE key='pharmacy_name'").fetchone()
        self.e_pharmacy.setText(row["value"] if row else "صيدلية المؤسسة")
        l_ph.addWidget(self.e_pharmacy)
        l_ph.addWidget(CaptionLabel("تليفون الصيدلية:"))
        self.e_pharmacy_phone = LineEdit()
        self.e_pharmacy_phone.setText(self.db.get_setting("pharmacy_phone", ""))
        l_ph.addWidget(self.e_pharmacy_phone)
        l_ph.addWidget(CaptionLabel("تنبيه الصلاحية (بالأيام) — قريب / بعيد:"))
        _erow = QHBoxLayout()
        self.e_exp_near = LineEdit()
        self.e_exp_near.setText(str(self.db.get_setting("expiry_near_days", "90") or "90"))
        self.e_exp_near.setFixedWidth(90)
        self.e_exp_far = LineEdit()
        self.e_exp_far.setText(str(self.db.get_setting("expiry_far_days", "180") or "180"))
        self.e_exp_far.setFixedWidth(90)
        _erow.addWidget(self.e_exp_near)
        _erow.addWidget(self.e_exp_far)
        _erow.addStretch(1)
        l_ph.addLayout(_erow)
        l_ph.addWidget(CaptionLabel("افتراضي 90 (3 شهور) و180 (6 شهور) — التنبيه عرض فقط، مفيش أي شطب تلقائي لأي كمية."))
        # v6.63: إعدادات الائتمان — حد افتراضي للعميل الجديد وأيام التأخير.
        # الاتنين لكل صيدلية على حدة، والافتراضي 0 = مفيش حد.
        l_ph.addWidget(CaptionLabel("الائتمان — حد افتراضي للعميل الجديد (ج.م) / أيام التأخير:"))
        _crow = QHBoxLayout()
        self.e_credit_limit = LineEdit()
        self.e_credit_limit.setText(str(self.db.get_setting("credit_default_limit", "0") or "0"))
        self.e_credit_limit.setFixedWidth(110)
        self.e_credit_warn = LineEdit()
        self.e_credit_warn.setText(str(self.db.get_setting("credit_warn_days", "30") or "30"))
        self.e_credit_warn.setFixedWidth(90)
        _crow.addWidget(self.e_credit_limit)
        _crow.addWidget(self.e_credit_warn)
        _crow.addStretch(1)
        l_ph.addLayout(_crow)
        l_ph.addWidget(CaptionLabel("0 = مفيش حد افتراضي (كل عميل بحدّه). الحد بيتطبق على العميل الجديد بس — العملاء الحاليين بحدّهم زي ما هو، ومفيش أي شطب تلقائي لأي دين."))
        # v6.65: قواعد عدّ الدرج — المسموح من الفرق وهل السبب مطلوب.
        # الفرق بيتسجل دايماً ومفيش شطب تلقائي لأي عجز.
        l_ph.addWidget(CaptionLabel("عدّ الدرج — الفرق المسموح (ج.م) / سبب الفرق مطلوب؟"))
        _srow = QHBoxLayout()
        self.e_shift_tol = LineEdit()
        self.e_shift_tol.setText(str(self.db.get_setting("shift_count_tolerance", "0") or "0"))
        self.e_shift_tol.setFixedWidth(110)
        _srow.addWidget(self.e_shift_tol)
        self.cb_shift_reason = CheckBox("مطلوب لما الفرق يعدّي المسموح")
        self.cb_shift_reason.setChecked(str(self.db.get_setting("shift_diff_reason", "0")) in ("1", "true", "True"))
        _srow.addWidget(self.cb_shift_reason)
        _srow.addStretch(1)
        l_ph.addLayout(_srow)
        l_ph.addWidget(CaptionLabel("0 = أي فرق يتحسب. الفرق بيتسجل باسم اللي قفل الدرج زي ما هو — مفيش خصم ولا شطب تلقائي."))
        b_ph = PrimaryPushButton("حفظ اسم وتليفون الصيدلية")
        b_ph.clicked.connect(self.save_pharmacy_name)
        l_ph.addWidget(b_ph, 0, Qt.AlignLeft)
        f.addWidget(c_ph)
        # v6.92: كارت الترخيص — للمدير بس. عرض وحفظ المفتاح، مفيش أي حجب.
        if getattr(self, "is_admin", False):
            try:
                import licence_ui
                f.addWidget(licence_ui.build_licence_card(self.db))
            except Exception:
                pass

        # Theme & Customization
        c_th = CardWidget()
        l_th = QVBoxLayout(c_th)
        l_th.setContentsMargins(14, 12, 14, 12)
        l_th.setSpacing(8)
        l_th.addWidget(StrongBodyLabel("🎨 المظهر والتخصيص"))

        trow = QHBoxLayout()
        self._set_theme_val = self.theme_name
        tgrp = QButtonGroup(self)
        for val, lbl_txt in (("light", "☀️ فاتح"), ("dark", "🌙 داكن")):
            rb = QRadioButton(lbl_txt)
            if val == self.theme_name:
                rb.setChecked(True)
            rb.toggled.connect(lambda c, v=val: setattr(self, "_set_theme_val", v) if c else None)
            tgrp.addButton(rb)
            trow.addWidget(rb)
        b_th = PrimaryPushButton("تطبيق المظهر")
        b_th.clicked.connect(lambda: self.apply_theme_now(self._set_theme_val))
        trow.addWidget(b_th)
        trow.addStretch(1)
        l_th.addLayout(trow)

        crow = QHBoxLayout()
        crow.addWidget(BodyLabel("لون التمييز:"))
        self.cb_accent = ComboBox()
        # v6.48: القيم كانت إنجليزي (teal/normal) في شاشة عربية
        for _key in ui_theme.ACCENTS:
            self.cb_accent.addItem(ui_theme.ACCENTS[_key].get("label", _key), userData=_key)
        _cur = getattr(self, "ui_accent", "teal")
        self.cb_accent.setCurrentIndex(max(0, list(ui_theme.ACCENTS).index(_cur)
                                           if _cur in ui_theme.ACCENTS else 0))
        crow.addWidget(self.cb_accent)
        crow.addWidget(BodyLabel("حجم الخط:"))
        self.cb_fontsize = ComboBox()
        for _val, _lbl in (("normal", "عادي"), ("large", "كبير"), ("xlarge", "أكبر")):
            self.cb_fontsize.addItem(_lbl, userData=_val)
        _fs = getattr(self, "ui_font_size", "normal")
        _order = ["normal", "large", "xlarge"]
        self.cb_fontsize.setCurrentIndex(_order.index(_fs) if _fs in _order else 0)
        crow.addWidget(self.cb_fontsize)
        crow.addStretch(1)
        l_th.addLayout(crow)

        l_th.addWidget(CaptionLabel("بطاقات لوحة التحكم الظاهرة:"))
        self.dash_card_vars = {}
        _vis = self._dash_visible_cards()
        drow = QHBoxLayout()
        for _k, _lbl in [
            ("sales", "مبيعات اليوم"), ("profit", "صافي ربح اليوم"), ("cash", "نقدي اليوم"),
            ("invoices", "فواتير اليوم"), ("low", "أصناف ناقصة"), ("expiry", "قريبة الانتهاء"),
            ("critical", "طلبات حرجة"), ("inv_value", "قيمة المخزون"),
        ]:
            chk = CheckBox(_lbl)
            chk.setChecked(_k in _vis)
            self.dash_card_vars[_k] = chk
            drow.addWidget(chk)
        drow.addStretch(1)
        l_th.addLayout(drow)

        self.chk_alerts_top = CheckBox("التنبيهات في أعلى لوحة التحكم (قبل الأكثر مبيعاً)")
        self.chk_alerts_top.setChecked(getattr(self, "ui_alerts_top", True))
        l_th.addWidget(self.chk_alerts_top)

        b_cust = PrimaryPushButton("✅ تطبيق التخصيص")
        b_cust.clicked.connect(
            lambda: self.apply_customization(
                self.cb_accent.currentData() or "teal",
                self.cb_fontsize.currentData() or "normal",
                [k for k, v in self.dash_card_vars.items() if v.isChecked()],
                self.chk_alerts_top.isChecked(),
            )
        )
        l_th.addWidget(b_cust, 0, Qt.AlignLeft)
        f.addWidget(c_th)

        # Mobile PIN Card
        c_pin = CardWidget()
        l_pin = QVBoxLayout(c_pin)
        l_pin.setContentsMargins(14, 12, 14, 12)
        l_pin.addWidget(StrongBodyLabel("📱 الموبايل"))
        self.lbl_settings_pin = BodyLabel("رمز الموبايل الحالي (PIN): ••••••")
        l_pin.addWidget(self.lbl_settings_pin)
        self.chk_show_pin_settings = CheckBox("إظهار الرمز")
        self.chk_show_pin_settings.toggled.connect(self._toggle_pin_visible)
        l_pin.addWidget(self.chk_show_pin_settings)
        # الشاشتين بيقروا نفس الحالة، فلو التبويب ده اتبنى بعد ما الرمز اتظهر
        # يبقى لازم يعرض نفس اللي في تبويب الموبايل.
        self._refresh_pin_labels()
        b_pin = PushButton("🔑 تغيير رمز الموبايل")
        b_pin.clicked.connect(self.regenerate_mobile_pin_ui)
        l_pin.addWidget(b_pin, 0, Qt.AlignLeft)
        f.addWidget(c_pin)

        # Printer Card
        c_pr = CardWidget()
        l_pr = QVBoxLayout(c_pr)
        l_pr.setContentsMargins(14, 12, 14, 12)
        l_pr.setSpacing(6)
        l_pr.addWidget(StrongBodyLabel("🖨️ الطباعة"))
        _ps = self._printer_settings()
        self._pr_type = _ps["type"]
        pr_row = QHBoxLayout()
        pgrp = QButtonGroup(self)
        for val, txt in (("windows", "طابعة ويندوز الافتراضية"), ("escpos", "طابعة حرارية ESC/POS مباشرة (خام)")):
            rb = QRadioButton(txt)
            if val == _ps["type"]:
                rb.setChecked(True)
            rb.toggled.connect(lambda c, v=val: setattr(self, "_pr_type", v) if c else None)
            pgrp.addButton(rb)
            pr_row.addWidget(rb)
        pr_row.addStretch(1)
        l_pr.addLayout(pr_row)

        l_pr.addWidget(CaptionLabel("اسم طابعة ESC/POS (أو منفذ مثل COM1):"))
        _names = receipt_printer.list_windows_printers() if receipt_printer is not None else []
        self.cb_printer_name = EditableComboBox()
        self.cb_printer_name.addItems(_names)
        self.cb_printer_name.setText(_ps["name"])
        l_pr.addWidget(self.cb_printer_name)

        prow2 = QHBoxLayout()
        prow2.addWidget(BodyLabel("عرض الورق:"))
        self.cb_printer_width = ComboBox()
        self.cb_printer_width.addItems(["80mm", "58mm"])
        self.cb_printer_width.setCurrentText(_ps["width"])
        prow2.addWidget(self.cb_printer_width)
        prow2.addWidget(BodyLabel("CP864:"))
        self.e_cp864 = LineEdit()
        self.e_cp864.setText(str(_ps["cp864"]))
        self.e_cp864.setFixedWidth(70)
        prow2.addWidget(self.e_cp864)
        prow2.addWidget(BodyLabel("Windows-1256:"))
        self.e_cp1256 = LineEdit()
        self.e_cp1256.setText(str(_ps["cp1256"]))
        self.e_cp1256.setFixedWidth(70)
        prow2.addWidget(self.e_cp1256)
        prow2.addStretch(1)
        l_pr.addLayout(prow2)

        self.chk_printer_kick = CheckBox("فتح درج النقود عند البيع النقدي (ESC/POS فقط)")
        self.chk_printer_kick.setChecked(_ps["kick"])
        l_pr.addWidget(self.chk_printer_kick)
        b_pr_save = PrimaryPushButton("💾 حفظ إعدادات الطباعة")
        b_pr_save.clicked.connect(self.save_printer_settings)
        l_pr.addWidget(b_pr_save, 0, Qt.AlignLeft)
        f.addWidget(c_pr)

        # Security & Data Card
        c_sec = CardWidget()
        l_sec = QVBoxLayout(c_sec)
        l_sec.setContentsMargins(14, 12, 14, 12)
        l_sec.setSpacing(8)
        l_sec.addWidget(StrongBodyLabel("🔐 الأمان والبيانات"))
        sbtns = QHBoxLayout()
        b_pw = PushButton("تغيير كلمة المرور")
        b_pw.clicked.connect(self.change_password_dialog)
        sbtns.addWidget(b_pw)
        if self.is_admin:
            b_u = PushButton("➕ مستخدم جديد")
            b_u.clicked.connect(self.add_user_dialog)
            b_br = PushButton("🏬 الفروع")
            b_br.clicked.connect(self.branches_dialog)
            sbtns.addWidget(b_u)
            sbtns.addWidget(b_br)
        b_bk = PrimaryPushButton("💾 نسخة احتياطية")
        b_bk.clicked.connect(self.do_backup)
        b_rs = PushButton("♻️ استعادة نسخة")
        b_rs.clicked.connect(self.do_restore)
        b_imp = PushButton("📥 استيراد CSV")
        b_imp.clicked.connect(self.import_drugs)
        b_exp = PushButton("📤 تصدير CSV")
        b_exp.clicked.connect(self.export_drugs)
        for b in (b_bk, b_rs, b_imp, b_exp):
            sbtns.addWidget(b)
        sbtns.addStretch(1)
        l_sec.addLayout(sbtns)
        self.lbl_backup = CaptionLabel("لم يتم عمل نسخة احتياطية بعد في هذه الجلسة.")
        l_sec.addWidget(self.lbl_backup)
        f.addWidget(c_sec)

        # v6.67: نسخة احتياطية مشفّرة كل يوم على مجلد تاني (فلاشة/درايف)
        import secure_backup
        c_sb = CardWidget()
        l_sb = QVBoxLayout(c_sb)
        l_sb.setContentsMargins(14, 12, 14, 12)
        l_sb.setSpacing(8)
        l_sb.addWidget(StrongBodyLabel("🔒 نسخة احتياطية مشفّرة كل يوم — على مجلد تاني"))
        l_sb.addWidget(CaptionLabel(
            "نسخة كاملة من قاعدة البيانات، مشفّرة، تتكتب لوحدها مرة كل 24 ساعة في "
            "المجلد اللي تختاره (فلاشة أو مجلد على درايف)، والقديم بيتشال لوحده. "
            "مفيش إنترنت ومفيش رفع لأي مكان."))
        row_sb = QHBoxLayout()
        row_sb.setSpacing(8)
        self.btn_sb_folder = PushButton("📁 اختيار المجلد")
        self.btn_sb_folder.clicked.connect(self.secure_backup_pick_folder)
        row_sb.addWidget(self.btn_sb_folder)
        row_sb.addWidget(BodyLabel("الاحتفاظ:"))
        self.cb_sb_keep = ComboBox()
        for _d in (3, 7, 14, 30):
            self.cb_sb_keep.addItem("%d يوم" % _d, userData=_d)
        self.cb_sb_keep.currentIndexChanged.connect(lambda _i: self.secure_backup_save_settings())
        row_sb.addWidget(self.cb_sb_keep)
        self.chk_sb_enabled = CheckBox("مفعّلة")
        self.chk_sb_enabled.stateChanged.connect(lambda _s: self.secure_backup_save_settings())
        row_sb.addWidget(self.chk_sb_enabled)
        self.btn_sb_key = PushButton("🔑 كلمة السر (مرة واحدة)")
        self.btn_sb_key.clicked.connect(self.secure_backup_set_key)
        row_sb.addWidget(self.btn_sb_key)
        self.btn_sb_now = PrimaryPushButton("🔒 نسخة مشفّرة الآن")
        self.btn_sb_now.clicked.connect(self.secure_backup_now)
        row_sb.addWidget(self.btn_sb_now)
        row_sb.addStretch(1)
        l_sb.addLayout(row_sb)
        self.lbl_sb = CaptionLabel("")
        self.lbl_sb.setWordWrap(True)
        l_sb.addWidget(self.lbl_sb)
        f.addWidget(c_sb)
        QTimer.singleShot(400, self.secure_backup_refresh_status)

        # v7.37: رفع النسخة المشفّرة على Google Drive — اختياري، مطفي افتراضياً (للمدير)
        if self.is_admin:
            c_dr = CardWidget()
            l_dr = QVBoxLayout(c_dr)
            l_dr.setContentsMargins(14, 12, 14, 12)
            l_dr.setSpacing(8)
            l_dr.addWidget(StrongBodyLabel("☁️ رفع النسخة المشفّرة على Google Drive (اختياري)"))
            l_dr.addWidget(CaptionLabel(
                "بيرفع نفس الملف المشفّر بس (مش بيانات مكشوفة)، ومفيش حاجة بتتبعت قبل ما "
                "تفعّله وتربط الحساب. محتاج كلمة سر النسخة محفوظة."))
            row_dr = QHBoxLayout()
            row_dr.setSpacing(8)
            self.btn_dr_client = PushButton("🧩 بيانات الربط")
            self.btn_dr_client.clicked.connect(self.drive_set_client)
            row_dr.addWidget(self.btn_dr_client)
            self.btn_dr_connect = PushButton("🔗 اربط حساب Google")
            self.btn_dr_connect.clicked.connect(self.drive_connect)
            row_dr.addWidget(self.btn_dr_connect)
            self.chk_dr_enabled = CheckBox("رفع كل نسخة")
            self.chk_dr_enabled.stateChanged.connect(lambda _s: self.drive_toggle())
            row_dr.addWidget(self.chk_dr_enabled)
            self.btn_dr_now = PushButton("⬆️ ارفع آخر نسخة الآن")
            self.btn_dr_now.clicked.connect(self.drive_upload_last)
            row_dr.addWidget(self.btn_dr_now)
            self.btn_dr_off = PushButton("⛔ افصل الحساب")
            self.btn_dr_off.clicked.connect(self.drive_disconnect)
            row_dr.addWidget(self.btn_dr_off)
            row_dr.addStretch(1)
            l_dr.addLayout(row_dr)
            self.lbl_dr = CaptionLabel("")
            self.lbl_dr.setWordWrap(True)
            l_dr.addWidget(self.lbl_dr)
            f.addWidget(c_dr)
            QTimer.singleShot(500, self.drive_refresh_status)

        # Catalog Sources & Cloud Sync Card
        import catalog_sources
        catalog_sources.build_notice(f)

        c_cl = CardWidget()
        l_cl = QVBoxLayout(c_cl)
        l_cl.setContentsMargins(14, 12, 14, 12)
        l_cl.setSpacing(8)
        l_cl.addWidget(StrongBodyLabel("☁️ المزامنة السحابية (Supabase)"))
        cbtns = QHBoxLayout()
        self.btn_cloud_pull = PrimaryPushButton("⬇️ سحب الكتالوج من السحابة")
        self.btn_cloud_pull.clicked.connect(self.cloud_pull)
        self.btn_cloud_push = PushButton("⬆️ رفع كل الأصناف للسحابة")
        self.btn_cloud_push.clicked.connect(self.cloud_push_all)
        b_cref = PushButton("🔄 تحديث الحالة")
        b_cref.clicked.connect(self._cloud_refresh_label)
        cbtns.addWidget(self.btn_cloud_pull)
        cbtns.addWidget(self.btn_cloud_push)
        cbtns.addWidget(b_cref)
        cbtns.addStretch(1)
        l_cl.addLayout(cbtns)
        self.lbl_cloud = BodyLabel("")
        self.lbl_cloud.setWordWrap(True)
        l_cl.addWidget(self.lbl_cloud)
        f.addWidget(c_cl)
        self._cloud_refresh_label()

        # Updater & Automation Card
        c_up = CardWidget()
        l_up = QVBoxLayout(c_up)
        l_up.setContentsMargins(14, 12, 14, 12)
        l_up.setSpacing(8)
        l_up.addWidget(StrongBodyLabel("🔄 التحديثات والمهام التلقائية"))
        ubtns = QHBoxLayout()
        self.btn_update_check = PushButton("🔍 التحقق من التحديثات الآن")
        self.btn_update_check.clicked.connect(self.update_check_now)
        self.btn_update_apply = PrimaryPushButton("⬇️ تحميل وتثبيت التحديث")
        self.btn_update_apply.clicked.connect(self.update_apply_now)
        self.btn_update_apply.setEnabled(False)
        ubtns.addWidget(self.btn_update_check)
        ubtns.addWidget(self.btn_update_apply)
        ubtns.addStretch(1)
        l_up.addLayout(ubtns)
        self.lbl_update = CaptionLabel(self._update_status_text())
        self.lbl_update.setWordWrap(True)
        l_up.addWidget(self.lbl_update)
        self._refresh_update_ui()

        import automation
        self.chk_autosync = CheckBox("مزامنة الكتالوج من السحابة تلقائياً كل 24 ساعة")
        self.chk_autosync.setChecked(self.db.get_setting("autosync_enabled", "1") != "0")
        self.chk_autosync.stateChanged.connect(lambda _s: self._save_automation_flags())
        self.chk_autobackup = CheckBox("نسخة احتياطية تلقائية من قاعدة البيانات كل 24 ساعة")
        self.chk_autobackup.setChecked(self.db.get_setting("autobackup_enabled", "1") != "0")
        self.chk_autobackup.stateChanged.connect(lambda _s: self._save_automation_flags())
        l_up.addWidget(self.chk_autosync)
        l_up.addWidget(self.chk_autobackup)
        self.lbl_automation = CaptionLabel(automation.status_text(self.db))
        l_up.addWidget(self.lbl_automation)
        f.addWidget(c_up)

        # Audit Log Card
        c_au = CardWidget()
        l_au = QVBoxLayout(c_au)
        l_au.setContentsMargins(14, 12, 14, 12)
        l_au.setSpacing(6)
        l_au.addWidget(StrongBodyLabel("🧾 سجل التدقيق — كل ما يحدث في النظام"))
        af = QHBoxLayout()
        af.addWidget(BodyLabel("بحث:"))
        self.e_audit_filter = LineEdit()
        self.e_audit_filter.setFixedWidth(180)
        af.addWidget(self.e_audit_filter)
        af.addWidget(BodyLabel("الإجراء:"))
        self.cb_audit_action = ComboBox()
        self.cb_audit_action.setMinimumWidth(160)
        af.addWidget(self.cb_audit_action)
        af.addWidget(BodyLabel("المستخدم:"))
        self.cb_audit_user = ComboBox()
        self.cb_audit_user.setMinimumWidth(120)
        af.addWidget(self.cb_audit_user)
        b_au = PrimaryPushButton("🔍 عرض")
        b_au.clicked.connect(self.audit_refresh)
        b_au_csv = PushButton("⬇️ تصدير سجل النشاط CSV")
        b_au_csv.clicked.connect(lambda: self.export_log_csv("activity"))
        af.addWidget(b_au)
        af.addWidget(b_au_csv)
        af.addStretch(1)
        l_au.addLayout(af)
        self.lbl_audit_count = CaptionLabel("")
        l_au.addWidget(self.lbl_audit_count)
        self.txt_audit, self.txt_audit_detail = self._make_log_view(l_au, "audit")
        f.addWidget(c_au)
        # v7.42: قراءة سجل التدقيق (آلاف الصفوف) بعد ما الصفحة تظهر،
        # بدل ما تتأخر فتحة الإعدادات عليها.
        QTimer.singleShot(0, self.audit_refresh)

        # System Log Card
        c_sy = CardWidget()
        l_sy = QVBoxLayout(c_sy)
        l_sy.setContentsMargins(14, 12, 14, 12)
        l_sy.setSpacing(6)
        l_sy.addWidget(StrongBodyLabel("🛠️ سجل النظام — الأخطاء والتحديثات والتشغيل"))
        sf = QHBoxLayout()
        sf.addWidget(BodyLabel("المستوى:"))
        self.cb_sys_level = ComboBox()
        self.cb_sys_level.addItems(["", "error", "warning", "info"])
        sf.addWidget(self.cb_sys_level)
        b_sy = PrimaryPushButton("🔍 عرض")
        b_sy.clicked.connect(self.system_log_refresh)
        b_sy_csv = PushButton("⬇️ تصدير سجل النظام CSV")
        b_sy_csv.clicked.connect(lambda: self.export_log_csv("system"))
        sf.addWidget(b_sy)
        sf.addWidget(b_sy_csv)
        sf.addStretch(1)
        l_sy.addLayout(sf)
        self.txt_syslog, self.txt_syslog_detail = self._make_log_view(l_sy, "sys")
        f.addWidget(c_sy)
        self.system_log_refresh()

        # v7.36: ملف تشخيص بضغطة واحدة (للمدير، في الإعدادات بس)
        if self.is_admin:
            c_dg = CardWidget()
            l_dg = QVBoxLayout(c_dg)
            l_dg.setContentsMargins(14, 12, 14, 12)
            l_dg.setSpacing(8)
            l_dg.addWidget(StrongBodyLabel("🧰 ملف التشخيص"))
            _dg_note = BodyLabel("بيحفظ ملف نصي واحد على سطح المكتب فيه رقم النسخة وسجلات البرنامج وآخر نشاط، "
                                 "من غير كلمات سر أو PIN أو بيانات عملاء. ابعته للدعم لو حصلت مشكلة.")
            _dg_note.setWordWrap(True)
            l_dg.addWidget(_dg_note)
            b_dg = PushButton("💾 اكتب ملف التشخيص")
            b_dg.clicked.connect(self.write_diagnostic_file)
            l_dg.addWidget(b_dg)
            f.addWidget(c_dg)

        # Remote Monitoring Card (Owner)
        if self.is_admin:
            c_rm = CardWidget()
            l_rm = QVBoxLayout(c_rm)
            l_rm.setContentsMargins(14, 12, 14, 12)
            l_rm.setSpacing(8)
            l_rm.addWidget(StrongBodyLabel("📡 المتابعة عن بعد (للمالك فقط)"))
            self.lbl_remote = BodyLabel("")
            self.lbl_remote.setWordWrap(True)
            l_rm.addWidget(self.lbl_remote)
            rf = QHBoxLayout()
            rf.addWidget(BodyLabel("مستوى التفاصيل:"))
            self.cb_remote_level = ComboBox()
            self.cb_remote_level.addItems(["summary", "full"])
            rf.addWidget(self.cb_remote_level)
            b_rp = PushButton("👁️ اعرض ما سيُرسل ووجهته")
            b_rp.clicked.connect(self.remote_preview)
            self.b_re_remote = PrimaryPushButton("✅ تفعيل")
            self.b_re_remote.clicked.connect(self.remote_enable)
            b_rd = PushButton("⛔ إيقاف")
            b_rd.clicked.connect(self.remote_disable)
            b_rk = PushButton("🔑 مفتاح الإيميل")
            b_rk.clicked.connect(self.remote_set_email_key)
            for b in (b_rp, self.b_re_remote, b_rd, b_rk):
                rf.addWidget(b)
            rf.addStretch(1)
            l_rm.addLayout(rf)
            f.addWidget(c_rm)
            self.remote_refresh()

    def save_pharmacy_name(self):
        self.db.set_setting("pharmacy_name", self.e_pharmacy.text().strip())
        self.db.set_setting("pharmacy_phone", self.e_pharmacy_phone.text().strip())
        # v6.62: عتبات تنبيه الصلاحية — أرقام صحيحة موجبة، والبعيد مش أقل من القريب
        try:
            near = int(self.e_exp_near.text().strip() or "90")
            far = int(self.e_exp_far.text().strip() or "180")
            if near <= 0 or far <= 0:
                raise ValueError
        except Exception:
            messagebox.showerror("خطأ", "عتبة الصلاحية لازم تكون عدد أيام أكبر من صفر", parent=self)
            return
        if far < near:
            far = near
        self.db.set_setting("expiry_near_days", near)
        self.db.set_setting("expiry_far_days", far)
        # v6.63: إعدادات الائتمان — مبلغ غير سالب وأيام أكبر من صفر
        try:
            c_limit = float(self.e_credit_limit.text().strip() or "0")
            c_warn = int(self.e_credit_warn.text().strip() or "30")
            if c_limit < 0 or c_warn <= 0:
                raise ValueError
        except Exception:
            messagebox.showerror("خطأ", "حد الائتمان لازم يكون صفر أو أكبر، وأيام التأخير عدد صحيح أكبر من صفر", parent=self)
            return
        # v6.65: الفرق المسموح في الدرج — مبلغ غير سالب
        try:
            shift_tol = float(self.e_shift_tol.text().strip() or "0")
            if shift_tol < 0:
                raise ValueError
        except Exception:
            messagebox.showerror("خطأ", "الفرق المسموح لازم يكون صفر أو أكبر", parent=self)
            return
        self.db.set_setting("shift_count_tolerance", "%.2f" % shift_tol)
        self.db.set_setting("shift_diff_reason", "1" if self.cb_shift_reason.isChecked() else "0")
        self.db.set_setting("credit_default_limit", "%.2f" % c_limit)
        self.db.set_setting("credit_warn_days", c_warn)
        self.db.conn.commit()
        self.update_topbar()
        messagebox.showinfo("تم", "تم حفظ اسم وتليفون الصيدلية وعتبات الصلاحية وإعدادات الائتمان وعدّ الدرج", parent=self)

    def save_printer_settings(self):
        if receipt_printer is None:
            messagebox.showerror("خطأ", "ملف printer.py غير موجود", parent=self)
            return
        try:
            cp864 = int(self.e_cp864.text().strip() or "37")
            cp1256 = int(self.e_cp1256.text().strip() or "50")
            if not (0 <= cp864 <= 255 and 0 <= cp1256 <= 255):
                raise ValueError
        except ValueError:
            messagebox.showerror("خطأ", "رقم صفحة الترميز يجب أن يكون عدداً بين 0 و 255", parent=self)
            return
        self.db.set_setting(receipt_printer.SETTING_PRINTER_TYPE, self._pr_type)
        self.db.set_setting(receipt_printer.SETTING_PRINTER_NAME, self.cb_printer_name.text().strip())
        self.db.set_setting(receipt_printer.SETTING_PRINTER_WIDTH, self.cb_printer_width.currentText())
        self.db.set_setting(receipt_printer.SETTING_PRINTER_KICK, "1" if self.chk_printer_kick.isChecked() else "0")
        self.db.set_setting(receipt_printer.SETTING_CP864_PAGE, str(cp864))
        self.db.set_setting(receipt_printer.SETTING_CP1256_PAGE, str(cp1256))
        messagebox.showinfo("تم", "تم حفظ إعدادات الطباعة", parent=self)

    def change_password_dialog(self):
        win = QDialog(self)
        win.setWindowTitle("تغيير كلمة المرور")
        win.setLayoutDirection(Qt.RightToLeft)
        win.setStyleSheet(ui_theme.window_qss())
        lay = QVBoxLayout(win)
        lay.setContentsMargins(18, 16, 18, 16)
        lay.setSpacing(8)
        ents = {}
        for key, lbl in [
            ("current", "كلمة المرور الحالية"),
            ("new", "كلمة المرور الجديدة (8 أحرف على الأقل)"),
            ("confirm", "تأكيد كلمة المرور الجديدة"),
        ]:
            lay.addWidget(CaptionLabel(lbl))
            e = PasswordLineEdit()
            lay.addWidget(e)
            ents[key] = e

        def save():
            from database import _verify_password
            row = self.db.conn.execute("SELECT password_hash FROM users WHERE username=?", (self.username,)).fetchone()
            if not row or not _verify_password(ents["current"].text(), row["password_hash"]):
                messagebox.showerror("خطأ", "كلمة المرور الحالية غير صحيحة", parent=win)
                return
            new = ents["new"].text()
            if len(new) < 8:
                messagebox.showerror("خطأ", "كلمة المرور الجديدة يجب أن تكون 8 أحرف على الأقل", parent=win)
                return
            if new != ents["confirm"].text():
                messagebox.showerror("خطأ", "تأكيد كلمة المرور لا يطابق كلمة المرور الجديدة", parent=win)
                return
            self.db.change_password(self.username, new)
            self.db.audit(self.username, "change_password", "")
            win.accept()
            messagebox.showinfo("تم", "تم تغيير كلمة المرور", parent=self)

        b = PrimaryPushButton("💾 تغيير كلمة المرور")
        b.clicked.connect(save)
        lay.addWidget(b)
        ui_theme.fit_dialog_widget(win, 420, 320)
        win.exec()

    def add_user_dialog(self):
        """v7.20: حساب موظف في تلات خطوات — اسم، كلمة مرور، دور.

        الاسم اللي بيتكتب هو نفسه اسم الدخول وبيظهر على الفاتورة والطلبات،
        فمفيش حقل اسم تاني. الفرع بيتاخد من حساب المدير اللي بيعمل الحساب،
        فمفيش اختيار فرع. أقل حاجة ممكنة على المدير.
        """
        win = QDialog(self)
        win.setWindowTitle("موظف جديد")
        win.setLayoutDirection(Qt.RightToLeft)
        win.setStyleSheet(ui_theme.window_qss())
        lay = QVBoxLayout(win)
        lay.setContentsMargins(18, 14, 18, 14)
        lay.setSpacing(8)

        lay.addWidget(StrongBodyLabel("حساب موظف جديد"))
        lay.addWidget(CaptionLabel("الاسم هو نفسه اسم الدخول، وبيظهر على كل فاتورة يعملها."))
        e_name = LineEdit()
        e_name.setPlaceholderText("مثال: أحمد أو ahmed")
        lay.addWidget(e_name)

        lay.addWidget(CaptionLabel("كلمة المرور — 8 أحرف على الأقل"))
        e_pass = PasswordLineEdit()
        lay.addWidget(e_pass)

        lay.addWidget(CaptionLabel("الدور:"))
        role_state = {"role": "cashier"}
        rgrp = QButtonGroup(win)
        rrow = QHBoxLayout()
        for val, lbl_txt in (("cashier", "موظف"), ("admin", "مدير")):
            rb = QRadioButton(lbl_txt)
            if val == "cashier":
                rb.setChecked(True)
            rb.toggled.connect(lambda c, v=val: role_state.__setitem__("role", v) if c else None)
            rgrp.addButton(rb)
            rrow.addWidget(rb)
        rrow.addStretch(1)
        lay.addLayout(rrow)

        def save():
            name = e_name.text().strip()
            password = e_pass.text()
            if not name:
                messagebox.showerror("خطأ", "اكتب اسم الموظف", parent=win)
                return
            if len(password) < 8:
                messagebox.showerror("خطأ", "كلمة المرور 8 أحرف على الأقل", parent=win)
                return
            try:
                bid = self.db.user_branch_id(self.username)
            except Exception:
                bid = None
            try:
                self.db.create_user(name, password, role_state["role"], name, bid)
            except Exception as e:
                messagebox.showerror("خطأ", "مش عارف أضيف الحساب: %s" % e, parent=win)
                return
            win.accept()
            messagebox.showinfo(
                "تم",
                "تم إنشاء حساب %s.\nادخل بيه من الموبايل بنفس اسم الدخول وكلمة المرور." % name,
                parent=self)

        b = PrimaryPushButton("حفظ")
        b.clicked.connect(save)
        lay.addWidget(b)
        ui_theme.fit_dialog_widget(win, 420, 360)
        win.exec()

    # ------------------------------------------------ v6.67 نسخة مشفّرة يومية
    def _sb_base(self):
        from app_helpers import BASE
        return BASE

    def secure_backup_refresh_status(self):
        """سطر الحالة: آخر نسخة نجحت إمتى وفين، أو سبب الفشل."""
        try:
            import secure_backup
            st = secure_backup.status(self.db, self._sb_base())
        except Exception as e:
            if hasattr(self, "lbl_sb"):
                self.lbl_sb.setText("تعذر قراءة حالة النسخة المشفّرة: %s" % e)
            return
        if hasattr(self, "cb_sb_keep"):
            idx = self.cb_sb_keep.findData(st["keep_days"])
            if idx >= 0 and idx != self.cb_sb_keep.currentIndex():
                self.cb_sb_keep.blockSignals(True)
                self.cb_sb_keep.setCurrentIndex(idx)
                self.cb_sb_keep.blockSignals(False)
        if hasattr(self, "chk_sb_enabled"):
            self.chk_sb_enabled.blockSignals(True)
            self.chk_sb_enabled.setChecked(st["enabled"])
            self.chk_sb_enabled.blockSignals(False)
        if not hasattr(self, "lbl_sb"):
            return
        parts = []
        if not st["crypto"]:
            parts.append("⚠️ " + secure_backup.crypto_error().replace("\n", " "))
        if not st["folder"]:
            parts.append("لم يتم اختيار مجلد بعد — النسخة اليومية مش هتشتغل قبل كده.")
        else:
            parts.append("المجلد: %s" % st["folder"])
        if not st["has_key"]:
            parts.append("⚠️ مفيش كلمة سر محفوظة — اضغط «كلمة السر (مرة واحدة)».")
        if st["last"]:
            parts.append("آخر نسخة ناجحة: %s" % st["last"])
            parts.append("الملف: %s (%s)" % (
                os.path.basename(st["last_path"] or ""),
                secure_backup.human_size(st["last_size"])))
        elif st["folder"] and st["has_key"]:
            parts.append("لسه مفيش نسخة مشفّرة — أول واحدة هتشتغل تلقائيًا.")
        if st["error"]:
            parts.append("⚠️ آخر محاولة فشلت: %s" % st["error"])
        self.lbl_sb.setText("\n".join(parts))

    def secure_backup_pick_folder(self):
        try:
            import secure_backup
            cur = self.db.get_setting(secure_backup.K_FOLDER, "") or ""
            from PySide6.QtWidgets import QFileDialog
            path = QFileDialog.getExistingDirectory(
                self, "اختار مجلد النسخ الاحتياطي", cur or "")
            if not path:
                return
            self.db.set_setting(secure_backup.K_FOLDER, path)
            self.db.audit(self.username, "secure_backup_folder", path)
            self.secure_backup_refresh_status()
        except Exception as e:
            messagebox.showerror("خطأ", "تعذر اختيار المجلد: %s" % e, parent=self)

    def secure_backup_save_settings(self):
        try:
            import secure_backup
            self.db.set_setting(secure_backup.K_ENABLED,
                                "1" if self.chk_sb_enabled.isChecked() else "0")
            self.db.set_setting(secure_backup.K_KEEP, int(self.cb_sb_keep.currentData() or 7))
        except Exception:
            pass
        self.secure_backup_refresh_status()

    def secure_backup_set_key(self):
        """كلمة السر مرة واحدة، وتتحفظ محمية — مش هنسأل تاني كل يوم."""
        import secure_backup
        from PySide6.QtWidgets import QInputDialog, QLineEdit
        pw, ok = QInputDialog.getText(
            self, "كلمة سر النسخة المشفّرة",
            "كلمة السر (8 حروف على الأقل).\n"
            "هتتحفظ مرة واحدة على الجهاز ومش هنسألك كل يوم.\n"
            "اكتبها في مكان آمن — من غيرها مفيش استرجاع للنسخة.",
            QLineEdit.Password)
        if not ok or not pw:
            return
        try:
            how, warn = secure_backup.save_passphrase(self._sb_base(), pw)
            self.db.audit(self.username, "secure_backup_key", how)
            msg = "تم حفظ كلمة السر."
            if warn:
                msg += "\n\n" + warn
            messagebox.showinfo("تم", msg, parent=self)
        except Exception as e:
            messagebox.showerror("خطأ", str(e), parent=self)
        self.secure_backup_refresh_status()

    # ------------------------------------------------ v7.37 Google Drive
    def drive_refresh_status(self):
        if not hasattr(self, "lbl_dr"):
            return
        try:
            import drive_backup
            st = drive_backup.status(self.db, self._sb_base())
            self.lbl_dr.setText(drive_backup.status_text(self.db, self._sb_base()))
            self.chk_dr_enabled.blockSignals(True)
            self.chk_dr_enabled.setChecked(st["enabled"])
            self.chk_dr_enabled.blockSignals(False)
        except Exception as e:
            self.lbl_dr.setText("تعذر قراءة حالة Drive: %s" % type(e).__name__)

    def _drive_bg(self, work, done):
        """شغل بطيء (متصفح/شبكة) في thread، والنتيجة بترجع للشاشة بـQTimer — الشاشة مبتقفش.
        الاتصال الأصلي اتعمل على الـmain thread وsqlite بيرفض يشتغل من thread تاني،
        فالـthread الخلفي بيفتح اتصال خاص بيه ويقفله لما يخلص."""
        import threading
        db_path = self.db.path

        def work_own_db():
            from database import DB as _DB
            db2 = None
            try:
                db2 = _DB(db_path)
                return work(db2)
            finally:
                try:
                    if db2 is not None:
                        db2.close()
                except Exception:
                    pass
        box = {}

        def run():
            try:
                box["res"] = work_own_db()
            except Exception as e:
                box["err"] = e
        threading.Thread(target=run, daemon=True, name="drive-ui").start()
        tm = QTimer(self)
        tm.setInterval(300)

        def poll():
            if "res" in box or "err" in box:
                tm.stop()
                done(box.get("res"), box.get("err"))
        tm.timeout.connect(poll)
        tm.start()
        self._drive_timer = tm

    def drive_set_client(self):
        import drive_backup
        cid = messagebox.askstring("بيانات الربط", "الصق الـClient ID:", parent=self,
                                   initialvalue=self.db.get_setting(drive_backup.K_CLIENT_ID, "") or "")
        if not cid or not cid.strip():
            return
        sec = messagebox.askstring("بيانات الربط", "الصق الـClient secret (بيتحفظ مشفّر):", parent=self, secret=True)
        if not sec or not sec.strip():
            return
        try:
            drive_backup.set_client(self.db, self._sb_base(), cid, sec)
            self.db.audit(self.username, "drive_client_set", "")
            messagebox.showinfo("تم", "اتحفظت بيانات الربط (الـsecret مشفّر).", parent=self)
        except Exception as e:
            messagebox.showerror("بيانات الربط", str(e), parent=self)
        self.drive_refresh_status()

    def drive_connect(self):
        import drive_backup
        if not drive_backup.has_client(self.db, self._sb_base()):
            messagebox.showerror("ربط Google", "اكتب «بيانات الربط» الأول.", parent=self)
            return
        messagebox.showinfo("ربط Google", "هيتفتح المتصفح — اختار حساب Google ووافق. "
                            "بعدها ارجع هنا (الشاشة مش هتقفل).", parent=self)

        def done(_res, err):
            if err:
                messagebox.showerror("ربط Google", str(err) if isinstance(err, drive_backup.DriveError)
                                     else "الربط ماتمش.", parent=self)
            else:
                self.db.audit(self.username, "drive_connected", "")
                messagebox.showinfo("ربط Google", "اتربط الحساب. فعّل «رفع كل نسخة» لو عايز.", parent=self)
            self.drive_refresh_status()
        self._drive_bg(lambda db2: drive_backup.connect(db2, self._sb_base()), done)

    def drive_toggle(self):
        import drive_backup
        on = self.chk_dr_enabled.isChecked()
        if on and not drive_backup.is_connected(self._sb_base()):
            messagebox.showerror("Drive", "اربط حساب Google الأول.", parent=self)
            self.chk_dr_enabled.blockSignals(True)
            self.chk_dr_enabled.setChecked(False)
            self.chk_dr_enabled.blockSignals(False)
            return
        drive_backup.set_enabled(self.db, on)
        self.db.audit(self.username, "drive_backup_on" if on else "drive_backup_off", "")
        self.drive_refresh_status()

    def drive_upload_last(self):
        import drive_backup
        import secure_backup
        path = self.db.get_setting(secure_backup.K_PATH, "") or ""
        if not path:
            messagebox.showerror("Drive", "مفيش نسخة مشفّرة لسه — اعمل «نسخة مشفّرة الآن» الأول.", parent=self)
            return
        if not drive_backup.is_enabled(self.db):
            messagebox.showerror("Drive", "فعّل «رفع كل نسخة» الأول.", parent=self)
            return

        def done(res, err):
            ok = bool(res and res.get("ok"))
            (messagebox.showinfo if ok else messagebox.showerror)(
                "Drive", (res or {}).get("msg") or "الرفع ماتمش.", parent=self)
            self.drive_refresh_status()
        self._drive_bg(lambda db2: drive_backup.upload_now(db2, self._sb_base(), path), done)

    def drive_disconnect(self):
        import drive_backup
        if not messagebox.askyesno("فصل الحساب", "تفصل حساب Google؟ النسخ اللي على Drive هتفضل زي ما هي.", parent=self):
            return
        drive_backup.disconnect(self.db, self._sb_base())
        self.db.audit(self.username, "drive_disconnected", "")
        self.drive_refresh_status()

    def secure_backup_now(self):
        try:
            import secure_backup
            from app_helpers import BASE
        except Exception as e:
            messagebox.showerror("خطأ", str(e), parent=self)
            return
        res = secure_backup.run_daily(self.db, BASE, self.db.path)
        if res["ok"]:
            extra = ("\nاتشال %d نسخة قديمة." % len(res["removed"])) if res["removed"] else ""
            messagebox.showinfo(
                "تمت النسخة المشفّرة",
                "النسخة اتكتبت واتفحصت:\n%s\nالحجم: %s%s" % (
                    res["path"], secure_backup.human_size(res["size"]), extra), parent=self)
        else:
            messagebox.showerror("النسخة المشفّرة لم تتم", res["msg"], parent=self)
        self.secure_backup_refresh_status()

    def do_backup(self):
        if not self.is_admin:
            messagebox.showerror("صلاحيات", "النسخ الاحتياطي للمدير فقط", parent=self)
            return
        try:
            dest = self.db.backup()
        except Exception as e:
            messagebox.showerror("خطأ في النسخ الاحتياطية", "تعذر حفظ النسخة الاحتياطية: %s" % e, parent=self)
            return
        if hasattr(self, "lbl_backup"):
            self.lbl_backup.setText("آخر نسخة احتياطية: %s" % dest)
        self.db.audit(self.username, "backup", dest)
        self.db.syslog("info", "desktop", "backup_ok", os.path.basename(dest))
        messagebox.showinfo("تم", "تم حفظ نسخة احتياطية (تم التحقق من سلامتها) في:\n%s" % dest, parent=self)
        self.show_banner("💾 تم حفظ نسخة احتياطية: %s" % dest, "success")

    def do_restore(self):
        """v7.16: مسار استعادة واحد — مشفّر أو عادي، بإثبات قبل أي استبدال.

        الست شروط: بيسأل كلمة السر لو الملف مشفّر، بيقول نوع الملف اللي لقاه،
        بيسمّي اللي هيتستبدل (اسم الصيدلية، الملف، تاريخ آخر فاتورة)، بياخد
        نسخة أمان بيقول مسارها في التأكيد، وأي فشل بيسيب الملف الشغّال زي ما
        هو. مفيش أي استعادة تلقائية.
        """
        if not self.is_admin:
            messagebox.showerror("صلاحيات", "استعادة نسخة احتياطية صلاحية المدير فقط", parent=self)
            return
        import tempfile
        import restore_core as rc
        path = messagebox.get_open_filename(
            parent=self, title="اختر ملف النسخة الاحتياطية",
            filetypes=[("نسخة مشفّرة", "*.bak"), ("قاعدة بيانات", "*.db"),
                       ("كل الملفات", "*.*")])
        if not path:
            return
        try:
            kind = rc.backup_kind(path)
        except rc.RestoreError as e:
            messagebox.showerror("استعادة نسخة", e.sentence, parent=self)
            return
        if kind == "unknown":
            messagebox.showerror("استعادة نسخة", rc.MSG_NOT_DB, parent=self)
            return
        kind_txt = "نسخة مشفّرة" if kind == "encrypted" else "قاعدة بيانات عادية (مش مشفّرة)"
        password = None
        if kind == "encrypted":
            from PySide6.QtWidgets import QInputDialog, QLineEdit
            password, ok = QInputDialog.getText(
                self, "كلمة سر النسخة",
                "الملف اللي اخترته %s.\nاكتب كلمة السر بتاعته:" % kind_txt,
                QLineEdit.Password)
            if not ok:
                return
            if not password:
                messagebox.showerror("استعادة نسخة", rc.MSG_NO_PASS, parent=self)
                return
        # إثبات كامل في مجلد مؤقت — قبل أي لمس للملف الشغّال
        scratch = tempfile.mkdtemp(prefix="pharmacy-restore-")
        try:
            try:
                rc.restore_into_folder(path, scratch, password)
            except rc.RestoreError as e:
                messagebox.showerror("استعادة نسخة", e.sentence, parent=self)
                return
        finally:
            shutil.rmtree(scratch, ignore_errors=True)
        # اللي هيتستبدل — بالاسم
        ph = self.db.get_setting("pharmacy_name", "صيدلية المؤسسة") or "صيدلية المؤسسة"
        try:
            row = self.db.conn.execute(
                "SELECT date, invoice_no FROM sales ORDER BY id DESC LIMIT 1").fetchone()
        except Exception:
            row = None
        last = ("%s — %s" % (row[0], row[1])) if row and row[0] else "مفيش فواتير مسجّلة"
        db_path = self.db.path
        safe_path = rc.safety_dest(db_path, os.path.dirname(os.path.abspath(db_path)))
        if not messagebox.askyesno(
            "استعادة نسخة احتياطية",
            "هيتم استبدال قاعدة البيانات الشغّالة:\n"
            "%s\n\n"
            "الملف: %s\n"
            "المصدر: %s (%s)\n"
            "آخر فاتورة في النسخة الحالية: %s\n\n"
            "قبل الاستبدال هيتم أخذ نسخة أمان من الحالية في:\n%s\n\n"
            "هل أنت متأكد؟" % (ph, db_path, os.path.basename(path), kind_txt,
                                last, safe_path),
            parent=self,
        ):
            return
        old_db = self.db
        try:
            if getattr(self, "mobile_server", None) is not None:
                try:
                    self.mobile_server.stop()
                except Exception:
                    pass
                self.mobile_server = None
            old_db.close()
            try:
                res = rc.replace_live(db_path, path, os.path.dirname(os.path.abspath(db_path)),
                                      safety_path=safe_path)
            except rc.RestoreError as e:
                self.db = DB(path=db_path)
                self.db.set_actor(self.username, "desktop")
                messagebox.showerror(
                    "استعادة نسخة",
                    "%s\n\nمفيش حاجة اتغيرت — قاعدة البيانات زي ما هي." % e.sentence,
                    parent=self)
                return
            self.db = DB(path=db_path)
            self.db.set_actor(self.username, "desktop")
            _rb, _ru = self.db.scope_for_user(self.username)
            self.db.set_scope(_rb, _ru)
            self.db.audit(self.username, "restore",
                          "restored from %s (kind=%s, safety=%s)"
                          % (os.path.basename(path), kind, res.get("safety", "")))
            self.db.syslog("warning", "desktop", "restore_done",
                           "database replaced from %s" % os.path.basename(path))
            messagebox.showinfo(
                "تمت الاستعادة",
                "تمت الاستعادة من:\n%s\n\n"
                "نسخة الأمان من قاعدة البيانات القديمة:\n%s\n\n"
                "أعد تشغيل البرنامج لتحديث كل الشاشات." % (path, res.get("safety", "")),
                parent=self)
            self.show_banner("✅ تمت استعادة النسخة الاحتياطية — أعد تشغيل البرنامج", "success")
        except Exception as e:
            try:
                self.db = DB(path=db_path)
                self.db.set_actor(self.username, "desktop")
            except Exception:
                pass
            messagebox.showerror(
                "استعادة نسخة",
                "%s\n\nلو قاعدة البيانات مش بتفتح، النسخة القديمة محفوظة في:\n%s"
                % (e, safe_path), parent=self)

    def import_drugs(self):
        path = messagebox.get_open_filename(parent=self, filetypes=[("CSV", "*.csv")])
        if not path:
            return
        try:
            added, updated = self.db.import_drugs_csv(path, self.username)
        except Exception as e:
            messagebox.showerror("خطأ في الاستيراد", str(e), parent=self)
            return
        messagebox.showinfo("تم", "تم الاستيراد: %d صنف جديد، %d موجود بالفعل." % (added, updated), parent=self)
        self.inv_refresh()
        self.pos_search_refresh()

    def _cloud_status_text(self):
        try:
            import cloud_sync
            st = cloud_sync.status(self.db)
        except Exception as e:
            return "المزامنة السحابية غير متاحة: %s" % e
        if not st.get("configured"):
            return (
                "المزامنة غير مفعّلة بعد. للتفعيل: انسخ الملف supabase_config.example.json "
                "إلى supabase_config.json بجوار البرنامج واكتب فيه رابط المشروع والمفتاح."
            )
        parts = ["المزامنة مفعّلة — أي صنف جديد أو معدّل يُرفع للسحابة تلقائياً."]
        parts.append("فواتير الهاتف السحابية: تُسحب وتُسجَّل تلقائياً كل 15 ثانية عند توفر الإنترنت.")
        for key, label in (
            ("orders_last", "آخر فاتورة سحابية: "),
            ("orders_error", "آخر خطأ في الفواتير السحابية: "),
            ("last_pull", "آخر سحب: "),
            ("last_push", "آخر رفع: "),
            ("last_error", "آخر خطأ: "),
        ):
            if st.get(key):
                parts.append(label + str(st[key]))
        return "\n".join(parts)

    def _cloud_refresh_label(self):
        if not hasattr(self, "lbl_cloud"):
            return
        txt = self._cloud_status_text()
        if "آخر خطأ" in txt or "غير متاحة" in txt:
            colour = self.pal["danger"]
        elif "غير مفعّلة" in txt:
            colour = self.pal["warning"]
        elif "المزامنة مفعّلة" in txt:
            colour = self.pal["success"]
        else:
            colour = self.pal["muted"]
        self.lbl_cloud.setText(txt)
        self.lbl_cloud.setStyleSheet(f"color: {colour};")

    def cloud_pull(self):
        import cloud_sync
        import supabase_client
        if not supabase_client.is_configured():
            messagebox.showerror("المزامنة السحابية", "إعداد Supabase غير موجود.", parent=self)
            return
        if not messagebox.askyesno("سحب الكتالوج من السحابة", "سيُسحب كل الأصناف من السحابة وتحدّث بياناتها وأسعارها محلياً. متابعة؟", parent=self):
            return
        self.btn_cloud_pull.setEnabled(False)
        self.show_banner("⏳ جاري سحب الكتالوج من السحابة...", "info")
        db_path = self.db.path
        username = self.username

        def work():
            db = DB(path=db_path, init=False)
            try:
                return cloud_sync.pull_catalog(db, username)
            finally:
                db.close()

        def done(result, error):
            def ui():
                self.btn_cloud_pull.setEnabled(True)
                self._cloud_refresh_label()
                if error is not None:
                    self.db.syslog("error", "cloud_sync", "pull_failed", str(error)[:300])
                    messagebox.showerror("خطأ في المزامنة", str(error), parent=self)
                    return
                added, updated, skipped = result
                self.show_banner("✅ اكتمل السحب من السحابة", "success")
                messagebox.showinfo("تم", "اكتمل السحب: %d جديد، %d محدّث، %d متجاهَل" % (added, updated, skipped), parent=self)
                self.inv_refresh()
                self.pos_search_refresh()
            self._ui_post(ui)

        cloud_sync.run_in_background(work, done)

    def cloud_push_all(self):
        import cloud_sync
        import supabase_client
        if not supabase_client.is_configured():
            messagebox.showerror("المزامنة السحابية", "إعداد Supabase غير موجود.", parent=self)
            return
        if not messagebox.askyesno("رفع الأصناف للسحابة", "سيُرفع كل الأصناف المحلية إلى السحابة وتحدّث أسعارها هناك. متابعة؟", parent=self):
            return
        self.btn_cloud_push.setEnabled(False)
        self.show_banner("⏳ جاري رفع الأصناف للسحابة...", "info")
        db_path = self.db.path

        def work():
            db = DB(path=db_path, init=False)
            try:
                return cloud_sync.push_all(db)
            finally:
                db.close()

        def done(result, error):
            def ui():
                self.btn_cloud_push.setEnabled(True)
                self._cloud_refresh_label()
                if error is not None:
                    self.db.syslog("error", "cloud_sync", "push_failed", str(error)[:300])
                    messagebox.showerror("خطأ في المزامنة", str(error), parent=self)
                    return
                sent, failed = result
                self.show_banner("✅ اكتمل الرفع للسحابة", "success")
                messagebox.showinfo("تم", "اكتمل الرفع: %d صنف، فشل %d" % (sent, failed), parent=self)
            self._ui_post(ui)

        cloud_sync.run_in_background(work, done)

    def _save_automation_flags(self):
        self.db.set_setting("autosync_enabled", "1" if self.chk_autosync.isChecked() else "0")
        self.db.set_setting("autobackup_enabled", "1" if self.chk_autobackup.isChecked() else "0")
        self._refresh_automation_status()

    def _refresh_automation_status(self):
        import automation
        if hasattr(self, "lbl_automation"):
            self.lbl_automation.setText(automation.status_text(self.db))

    def _update_status_text(self):
        try:
            import updater
            return updater.status_text(self.db)
        except Exception as e:
            return "فحص التحديثات غير متاح: %s" % e

    def _refresh_update_ui(self, result=None):
        if hasattr(self, "lbl_update"):
            self.lbl_update.setText(self._update_status_text())
        if result and result.get("status") == "update_available":
            self._pending_update = dict(result["latest"])
            self._pending_update["unverified_install"] = result.get("unverified_install", False)
        elif result and result.get("status") == "up_to_date":
            self._pending_update = None
        available = bool(getattr(self, "_pending_update", None)) and not getattr(self, "_update_installing", False) and not getattr(self, "_update_restart_required", False)
        if hasattr(self, "btn_update_apply"):
            self.btn_update_apply.setEnabled(available)

    def _startup_update_check(self):
        import updater
        if hasattr(self, "_update_qtimer"):
            self._update_qtimer.start(updater.CHECK_INTERVAL_MS)
        self._run_update_check(manual=False)

    def update_check_now(self):
        self._run_update_check(manual=True)

    def _run_update_check(self, manual=False):
        import cloud_sync
        import updater
        if getattr(self, "_update_check_busy", False) or getattr(self, "_update_installing", False) or getattr(self, "_update_restart_required", False):
            return
        self._update_check_busy = True
        if hasattr(self, "btn_update_check"):
            self.btn_update_check.setEnabled(False)
        db_path = self.db.path

        def work():
            db = DB(path=db_path, init=False)
            try:
                return updater.check_for_update(db)
            finally:
                db.close()

        def done(result, error):
            def ui():
                self._update_check_busy = False
                if hasattr(self, "btn_update_check"):
                    self.btn_update_check.setEnabled(True)
                self._refresh_update_ui(result)
                if error is not None or not result or result.get("status") == "error":
                    if manual:
                        messagebox.showerror("فحص التحديثات", str(error or (result or {}).get("error", "تعذر الفحص")), parent=self)
                    return
                if result.get("status") == "update_available":
                    if manual or updater.notification_due(self.db, result):
                        self._show_update_notice(result)
                elif manual:
                    messagebox.showinfo("التحديثات", "النسخة المسجلة تطابق آخر كود على main", parent=self)
            self._ui_post(ui)

        cloud_sync.run_in_background(work, done)

    def _show_update_notice(self, result):
        import updater
        existing = getattr(self, "_update_notice", None)
        if existing is not None and existing.isVisible():
            existing.raise_()
            return
        latest = dict(result["latest"])
        latest["unverified_install"] = result.get("unverified_install", False)
        self._pending_update = latest

        win = QDialog(self)
        self._update_notice = win
        win.setWindowTitle("تحديث البرنامج")
        win.setLayoutDirection(Qt.RightToLeft)
        win.setStyleSheet(ui_theme.window_qss())
        ui_theme.fit_dialog_widget(win, 540, 290)
        lay = QVBoxLayout(win)
        lay.setContentsMargins(18, 16, 18, 16)
        lay.setSpacing(10)

        title = "تحديث متاح للبرنامج" if not latest["unverified_install"] else "تحقق من نسخة البرنامج"
        lay.addWidget(SubtitleLabel(title))
        lines = (
            ["لا يمكن تحديد نسخة التثبيت الحالية.", "يمكنك تنزيل آخر كود من main باختيارك."]
            if latest["unverified_install"]
            else ["يوجد كود أحدث على فرع main جاهز للتنزيل."]
        )
        lines += ["لن يثبت أي تحديث دون موافقتك.", "احفظ الشغل وأوقف سيرفر الموبايل قبل التثبيت.", "لاحقاً = تذكير بعد 24 ساعة لهذا التحديث."]
        lbl = BodyLabel("\n".join(lines))
        lbl.setWordWrap(True)
        lay.addWidget(lbl)
        lay.addWidget(CaptionLabel(latest["sha"][:12]))
        lay.addStretch(1)

        btns = QHBoxLayout()
        def dismiss():
            updater.snooze_update(self.db, latest["sha"])
            win.reject()
            self._update_notice = None

        def install():
            self._pending_update = latest
            win.accept()
            self._update_notice = None
            self.update_apply_now()

        b_inst = PrimaryPushButton("تحميل وتثبيت الآن")
        b_inst.clicked.connect(install)
        b_lat = PushButton("لاحقاً: 24 ساعة")
        b_lat.clicked.connect(dismiss)
        btns.addWidget(b_inst)
        btns.addWidget(b_lat)
        btns.addStretch(1)
        lay.addLayout(btns)
        win.show()

    def _update_progress_open(self):
        """نافذة تقدّم حقيقية للتحديث: النسبة، المرحلة، وزر إلغاء (v6.46).

        قبل كده كان فيه سطر واحد "جاري التنزيل" بلا نسبة ولا إلغاء، فأي
        اتصال بطيء كان يخلي البرنامج يبان كأنه علّق.
        """
        win = QDialog(self)
        win.setWindowTitle("تحديث البرنامج")
        win.setLayoutDirection(Qt.RightToLeft)
        win.setStyleSheet(ui_theme.window_qss())
        ui_theme.fit_dialog_widget(win, 470, 230)
        win.setModal(True)
        lay = QVBoxLayout(win)
        lay.setContentsMargins(18, 16, 18, 16)
        lay.setSpacing(10)

        lbl_phase = BodyLabel("جارٍ تنزيل التحديث...")
        lbl_phase.setWordWrap(True)
        lay.addWidget(lbl_phase)
        bar = QProgressBar()
        bar.setRange(0, 100)
        bar.setValue(0)
        bar.setTextVisible(True)
        lay.addWidget(bar)
        lbl_detail = CaptionLabel("")
        lbl_detail.setWordWrap(True)
        lay.addWidget(lbl_detail)
        lay.addStretch(1)

        state = {"cancel": threading.Event(), "closed": False}
        row = QHBoxLayout()
        b_cancel = PushButton("إلغاء التحديث")
        b_close = PushButton("إغلاق")
        b_close.setVisible(False)

        def ask_cancel():
            if state["cancel"].is_set():
                return
            if not messagebox.askyesno(
                    "إلغاء التحديث",
                    "إلغاء التنزيل الآن؟ لن يتغيّر أي ملف في البرنامج.",
                    parent=win):
                return
            state["cancel"].set()
            lbl_phase.setText("جارٍ الإلغاء... انتظر لحظة")
            bar.setEnabled(False)
            b_cancel.setEnabled(False)

        b_cancel.clicked.connect(ask_cancel)
        b_close.clicked.connect(win.accept)
        row.addWidget(b_cancel)
        row.addStretch(1)
        row.addWidget(b_close)
        lay.addLayout(row)

        def close_later():
            state["closed"] = True
            b_cancel.setVisible(False)
            b_close.setVisible(True)
            win.accept()

        win._update_state = state
        win._update_ui = dict(phase=lbl_phase, bar=bar, detail=lbl_detail,
                              cancel=b_cancel, close=b_close,
                              finish=close_later)
        return win

    def update_apply_now(self):
        import cloud_sync
        import updater
        if getattr(self, "_update_installing", False) or getattr(self, "_update_restart_required", False):
            return
        if not getattr(self, "_pending_update", None):
            messagebox.showinfo("لا يوجد تحديث", "افحص التحديثات أولاً — لا يوجد تحديث معلّق.", parent=self)
            return
        latest = dict(self._pending_update)
        if getattr(self, "cart", []) or getattr(self, "purchase_lines", []):
            messagebox.showinfo("احفظ العمل أولاً", "احفظ أو امسح سلة البيع ومسودة المشتريات قبل التثبيت", parent=self)
            return
        server = getattr(self, "mobile_server", None)
        if server is not None and server.running:
            messagebox.showinfo("أوقف سيرفر الموبايل", "أكمل فواتير الهواتف وأوقف سيرفر الموبايل قبل التثبيت", parent=self)
            return
        if not self.is_admin:
            messagebox.showinfo("تحديث البرنامج", "اطلب من المدير تثبيت التحديث من حسابه", parent=self)
            return
        if not messagebox.askyesno(
            "تثبيت التحديث",
            "سيُنزَّل آخر كود من GitHub ويُثبَّت فوق مجلد البرنامج.\n"
            "قاعدة البيانات والإعدادات والنسخ الاحتياطية لن تتأثر. متابعة؟",
            parent=self,
        ):
            return
        self._update_installing = True
        if hasattr(self, "btn_update_apply"):
            self.btn_update_apply.setEnabled(False)
        self.show_banner("⏳ جاري تنزيل التحديث وتثبيته...", "info")
        db_path = self.db.path
        base_dir = BASE
        sha = latest["sha"]

        # v6.46: نافذة تقدّم حقيقية مع إلغاء، بدل سطر واحد بلا نسبة
        win = self._update_progress_open()
        bits = win._update_ui
        state = win._update_state
        win.show()
        last_pct = {"value": -1}

        def progress(phase, done, total):
            if phase == "download":
                pct = int(done * 100 / total) if total else -1
                if pct >= 0 and pct == last_pct["value"]:
                    return
                last_pct["value"] = pct
                text = "جارٍ تنزيل التحديث..."
                detail = ("%.1f من %.1f ميجابايت" % (done / 1048576.0, total / 1048576.0)
                          if total else "%.1f ميجابايت" % (done / 1048576.0))
            else:
                pct = int(done * 100 / max(1, total))
                if pct == last_pct["value"]:
                    return
                last_pct["value"] = pct
                text = "جارٍ تثبيت الملفات..."
                detail = "%d من %d ملف" % (done, total)

            def paint():
                try:
                    bits["phase"].setText(text)
                    if pct >= 0:
                        bits["bar"].setValue(pct)
                    bits["detail"].setText(detail)
                except Exception:
                    pass
            self._ui_post(paint)

        def work():
            db = DB(path=db_path, init=False)
            try:
                return updater.apply_update(db, base_dir, sha, progress=progress,
                                            cancel=state["cancel"].is_set)
            finally:
                db.close()

        def done(result, error):
            def ui():
                self._update_installing = False
                try:
                    bits["finish"]()
                except Exception:
                    pass
                was_cancelled = state["cancel"].is_set()
                if error is None:
                    self._pending_update = None
                    self._update_restart_required = True
                self._refresh_update_ui({"status": "up_to_date"} if error is None else None)
                if error is not None:
                    self.db.syslog("error", "updater", "update_failed", str(error))
                    if was_cancelled:
                        self.show_banner("⏹️ أُلغي التحديث — لم يتغيّر أي ملف", "info")
                        messagebox.showinfo(
                            "أُلغي التحديث",
                            "تم إلغاء التحديث، ولم يتغيّر أي ملف في البرنامج.",
                            parent=self)
                        return
                    self.show_banner("❌ فشل تثبيت التحديث", "error")
                    messagebox.showerror(
                        "فشل التحديث",
                        "%s\n\nلم يتغيّر أي ملف. جرّب مرة أخرى، ولو تكرر نفس "
                        "الخطأ استخدم git pull يدوياً." % error,
                        parent=self)
                    return
                updated, _rollback = result
                # v6.83: لو التحديث مش موقّع، بنقوله بصراحة بدل ما يعدّي ساكت
                note = ""
                try:
                    st = self.db.get_setting(
                        getattr(updater, "K_SIGN_STATE", "update_sign_state"), "")
                    txt = self.db.get_setting(
                        getattr(updater, "K_SIGN_NOTE", "update_sign_note"), "")
                    if st and st != "signed":
                        note = "\n\n⚠️ " + (txt or "التحديث ده مش موقّع.")
                except Exception:
                    note = ""
                self.show_banner("✅ تم تثبيت التحديث — أعد تشغيل البرنامج", "success")
                messagebox.showinfo("تم التحديث", "تم تثبيت التحديث (%d ملف).\nأغلق البرنامج وشغّله من جديد." % updated + note, parent=self)
            self._ui_post(ui)

        cloud_sync.run_in_background(work, done)

    def _make_log_view(self, parent_lay, kind):
        lst = QListWidget()
        lst.setWordWrap(True)
        lst.setMinimumHeight(200)
        parent_lay.addWidget(lst)
        parent_lay.addWidget(CaptionLabel("تفاصيل السطر المحدد (اضغط على أي سطر):"))
        det = TextEdit()
        det.setReadOnly(True)
        det.setFont(ui_theme.qfont(10, family="Consolas"))
        det.setFixedHeight(150)
        parent_lay.addWidget(det)
        lst.currentRowChanged.connect(lambda idx, k=kind: self._log_line_click(k, idx))
        return lst, det

    def _log_line_click(self, kind, idx):
        rows = getattr(self, "_audit_rows" if kind == "audit" else "_sys_rows", [])
        det = self.txt_audit_detail if kind == "audit" else self.txt_syslog_detail
        if idx < 0 or idx >= len(rows):
            return
        row = rows[idx]
        _bn = {b["id"]: b["name"] for b in self.db.list_branches()}
        lines = []
        for k, v in row.items():
            if v in (None, ""):
                continue
            if k == "branch_id":
                v = "%s (%s)" % (_bn.get(v, v), v)
            lines.append("%s: %s" % (k, v))
        det.setPlainText("\n".join(lines))

    def write_diagnostic_file(self):
        """v7.36: يكتب ملف التشخيص على سطح المكتب ويقول مكانه."""
        try:
            import re as _re
            import diagnostics
            m = _re.search(r"v\d+\.\d+", self.windowTitle() or "")
            path = diagnostics.write_report(self.db, BASE, m.group(0) if m else "")
        except Exception as e:
            messagebox.showerror("ملف التشخيص", "تعذّر كتابة الملف: %s" % type(e).__name__, parent=self)
            return
        messagebox.showinfo("ملف التشخيص", "اتكتب الملف:\n%s\n\nمفيش فيه كلمات سر أو بيانات عملاء." % path,
                            parent=self)

    def remote_refresh(self):
        try:
            import remote_monitor
            self.lbl_remote.setText(remote_monitor.status_text(self.db))
            if remote_monitor.is_enabled(self.db):
                self.cb_remote_level.setCurrentText(remote_monitor.level(self.db))
            # v7.43: الزرار بيقول اللي هو هيعمله. لو مفيش إعداد، الضغط عليه
            # بيشرح إزاي تتفعّل بدل ما يطلع رسالة خطأ.
            btn = getattr(self, "b_re_remote", None)
            if btn is not None:
                btn.setText("✅ تفعيل" if self._remote_configured() else "❔ إزاي تفعّل؟")
        except Exception:
            pass

    def _remote_configured(self):
        """فيه إعداد للمتابعة (ملف remote_monitor.json أو بلوك الإيميل)؟"""
        try:
            import remote_monitor
            if remote_monitor.load_config() is not None:
                return True
        except Exception:
            pass
        try:
            import email_report
            return email_report.load_email_cfg() is not None
        except Exception:
            return False

    def remote_setup_help(self):
        """v7.43: بدل رسالة خطأ جافة «ملف remote_monitor.json غير موجود أو
        ناقص»، بنشرح إيه هي المتابعة عن بُعد، وإنها مش مفعّلة ومفيش حاجة
        بتتبعت، وإزاي تتفعّل — ومعاها زرار ينشئ ملف الإعداد من المثال."""
        try:
            import remote_monitor
            cfg_file = remote_monitor.config_path()
        except Exception:
            cfg_file = ""
        exists = bool(cfg_file) and os.path.exists(cfg_file)
        txt = (
            "«المتابعة عن بُعد» اختيارية وللمالك بس. لو فعّلتها، البرنامج يبعت "
            "سجل النشاط (مين عمل إيه وامتى) لمشروع Supabase بتاعك انت، وتقدر "
            "تتابع من الموبايل أو من أي متصفح.\n\n"
            "دلوقتي هي مش مفعّلة، ومفيش أي حاجة بتتبعت، والبرنامج شغال محلياً عادي.\n\n"
            "عشان تفعّلها:\n"
            "1) شغّل ملف docs/supabase_owner_monitor.sql في مشروعك على Supabase.\n"
            "2) حط في ملف remote_monitor.json رابط المشروع والمفتاح وإيميل الجهاز.\n"
            "3) ارجع هنا واضغط «تفعيل»، واختار مستوى التفاصيل (ملخص أو كامل)."
        )
        if exists:
            txt += "\n\nالملف موجود هنا:\n%s" % cfg_file
        box = QMessageBox(self)
        box.setWindowTitle("المتابعة عن بُعد")
        box.setIcon(QMessageBox.Information)
        box.setText(txt)
        b_make = box.addButton("أنشئ ملف الإعداد", QMessageBox.AcceptRole) if not exists else None
        b_open = box.addButton("افتح الملف", QMessageBox.AcceptRole) if exists else None
        box.addButton("مش دلوقتي", QMessageBox.RejectRole)
        box.exec()
        if b_make is not None and box.clickedButton() is b_make:
            self._remote_create_config()
        elif b_open is not None and box.clickedButton() is b_open:
            self._remote_open_config()

    def _remote_create_config(self):
        """بينسخ remote_monitor.example.json لـ remote_monitor.json (لو مش
        موجود) وبيفتحه عشان يتحط فيه بيانات المشروع."""
        import remote_monitor
        cfg_file = remote_monitor.config_path()
        example = os.path.join(os.path.dirname(cfg_file), "remote_monitor.example.json")
        try:
            if not os.path.exists(cfg_file):
                if not os.path.exists(example):
                    raise IOError(example)
                shutil.copyfile(example, cfg_file)
        except Exception as e:
            messagebox.showerror("المتابعة عن بُعد",
                                 "تعذّر إنشاء الملف: %s" % type(e).__name__, parent=self)
            return
        self._remote_open_config()
        messagebox.showinfo(
            "المتابعة عن بُعد",
            "اتعمل الملف:\n%s\n\nاكتب فيه رابط مشروعك على Supabase والمفتاح "
            "وإيميل الجهاز، واحفظ، وبعدها اضغط «تفعيل»." % cfg_file, parent=self)
        self.remote_refresh()

    def _remote_open_config(self):
        import remote_monitor
        cfg_file = remote_monitor.config_path()
        try:
            if os.name == "nt":
                os.startfile(cfg_file)   # noqa: S606
            else:
                webbrowser.open("file://" + cfg_file)
        except Exception:
            pass

    def _remote_preview_text(self):
        import remote_monitor
        lvl = self.cb_remote_level.currentText() or "summary"
        pv = remote_monitor.preview(self.db, lvl)
        head = "الوجهة: %s\nالمستوى: %s\nلن يُرسل أي سجل قديم، فقط ما يُسجَّل بعد التفعيل.\n" % (pv["destination"] or "غير مُعدّة", lvl)
        if lvl == "summary":
            head += "ملخص: المستخدم والدور والإجراء والفرع والوقت، بدون تفاصيل الأسعار أو العملاء أو قبل/بعد.\n"
        else:
            head += "كامل: يشمل التفاصيل وقبل/بعد. لا كلمات سر ولا مفاتيح أبداً.\n"
        try:
            import email_report
            _ecfg = email_report.load_email_cfg()
            if _ecfg:
                head += "تقرير بالإيميل كل 6 ساعات إلى: %s (ملخص فقط، اتصال مشفّر TLS)\n" % _ecfg["to"]
                if not email_report.load_secret(self.db):
                    head += "مفتاح الإيميل لسه مش محفوظ — مفيش إيميل هيتبعت قبل ما تحفظه (زرار «مفتاح الإيميل»).\n"
        except Exception:
            pass
        return pv, head + "\nأمثلة مما سيُرسل:\n" + _json.dumps(pv["sample"], ensure_ascii=False, indent=1)[:1800]

    def remote_preview(self):
        try:
            pv, txt = self._remote_preview_text()
        except Exception as e:
            messagebox.showerror("المتابعة عن بعد", str(e), parent=self)
            return
        if not pv["configured"]:
            txt = "لم يتم إعداد remote_monitor.json بعد، فلن يُرسل شيء.\n\n" + txt
        messagebox.showinfo("ما الذي سيُرسل", txt, parent=self)

    def remote_enable(self):
        # v7.43: مش رسالة خطأ — شرح إيه هي وإزاي تتفعّل (ومفيش أي حاجة بتتبعت).
        if not self._remote_configured():
            self.remote_setup_help()
            return
        _pv, txt = self._remote_preview_text()
        if not messagebox.askyesno("تفعيل المتابعة عن بعد", txt + "\n\nتفعيل الإرسال التلقائي من الآن؟", parent=self):
            return
        remote_monitor.enable(self.db, self.cb_remote_level.currentText() or "summary")
        self.remote_refresh()

    def remote_set_email_key(self):
        """Store the SMTP password / API key encrypted for this Windows user
        (DPAPI). Never kept in a plain file, never logged or shown."""
        import email_report
        key = messagebox.askstring("مفتاح الإيميل", "الصق مفتاح الإرسال (يُحفظ مشفّراً لهذا المستخدم فقط):",
                                   parent=self, secret=True)
        if not key or not key.strip():
            return
        try:
            email_report.store_secret(self.db, key.strip())
            messagebox.showinfo("المتابعة عن بعد", "تم حفظ المفتاح مشفّراً.", parent=self)
        except Exception as e:
            messagebox.showerror("المتابعة عن بعد", "تعذّر الحفظ الآمن: %s" % type(e).__name__, parent=self)
        self.remote_refresh()

    def remote_disable(self):
        import remote_monitor
        remote_monitor.disable(self.db)
        self.remote_refresh()

    def system_log_refresh(self):
        if not hasattr(self, "txt_syslog"):
            return
        rows = self.db.system_log_query(level=self.cb_sys_level.currentText().strip(), limit=200)
        self._sys_rows = rows
        self.txt_syslog.clear()
        for r in rows:
            txt = "%s | %s | %s/%s | %s%s" % (
                r["created_at"], r["level"], r["component"], r["event"], r["message"],
                (" | " + r["detail"].strip().splitlines()[-1][:200]) if r["detail"].strip() else "",
            )
            self.txt_syslog.addItem(QListWidgetItem(txt))
        if not rows:
            self.txt_syslog.addItem(QListWidgetItem("لا توجد أحداث نظام بعد."))

    def export_log_csv(self, kind):
        if not self.is_admin:
            messagebox.showerror("صلاحيات", "تصدير السجلات للمدير فقط", parent=self)
            return
        path = messagebox.get_save_filename(
            parent=self, initialfile="system_log.csv" if kind == "system" else "activity_log.csv",
            filetypes=[("CSV", "*.csv")],
        )
        if not path:
            return
        try:
            n = self.db.export_logs_csv(path, kind)
        except Exception as e:
            messagebox.showerror("خطأ", "تعذر التصدير: %s" % e, parent=self)
            return
        self.db.audit(self.username, "export_log", "%s: %d rows" % (kind, n), entity="log")
        messagebox.showinfo("تم", "تم تصدير %d سطر" % n, parent=self)

    def audit_refresh(self):
        if not hasattr(self, "txt_audit"):
            return
        try:
            actions = self.db.audit_actions()
            cur_a = self.cb_audit_action.currentText()
            self.cb_audit_action.clear()
            self.cb_audit_action.addItems([""] + actions)
            if cur_a in actions:
                self.cb_audit_action.setCurrentText(cur_a)
            users = sorted({a["user"] for a in self.db.audit_list(5000) if a["user"]})
            cur_u = self.cb_audit_user.currentText()
            self.cb_audit_user.clear()
            self.cb_audit_user.addItems([""] + users)
            if cur_u in users:
                self.cb_audit_user.setCurrentText(cur_u)
        except Exception:
            pass
        text = self.e_audit_filter.text().strip()
        action = self.cb_audit_action.currentText().strip()
        user = self.cb_audit_user.currentText().strip()
        rows = self.db.audit_query(text=text, action=action, user=user, limit=200)
        _bn = {b["id"]: b["name"] for b in self.db.list_branches()}
        self._audit_rows = rows
        self.txt_audit.clear()
        for a in rows:
            line = "%s | %s%s | %s | %s | %s" % (
                ar_datetime(a["created_at"]), a["user"], (" (%s)" % a["role"]) if a.get("role") else "",
                a.get("source") or "-", a["action"], a["details"],
            )
            if a.get("branch_id") is not None:
                line += " | فرع: %s" % _bn.get(a["branch_id"], a["branch_id"])
            if a.get("shift_id") is not None:
                line += " | وردية #%s" % a["shift_id"]
            if a.get("before_json") or a.get("after_json"):
                line += " | قبل: %s → بعد: %s" % (a.get("before_json") or "-", a.get("after_json") or "-")
            self.txt_audit.addItem(QListWidgetItem(line))
        total = self.db.audit_count()
        filters_on = bool(text or action or user)
        self.lbl_audit_count.setText(
            "يظهر %d%s من إجمالي %d حدث — يُحتفظ بالسجل سنتين." % (len(rows), " (مفلترة)" if filters_on else " (الأحدث)", total)
        )

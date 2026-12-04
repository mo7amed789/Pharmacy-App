# -*- coding: utf-8 -*-
"""
Pharmacy Enterprise — Windows 11 Native Desktop App (PySide6 + PySide6-Fluent-Widgets + SQLite).
Arabic-first RTL UI, Mica backdrop, Fluent NavigationView, offline-first, EGP.
"""
from datetime import datetime
import os
import shutil
import sys
import threading

from PySide6.QtCore import QTimer, Qt, Signal
from PySide6.QtGui import QKeySequence, QShortcut, QGuiApplication
from PySide6.QtWidgets import QApplication, QHBoxLayout, QLabel, QVBoxLayout, QWidget
from qfluentwidgets import (
    BodyLabel,
    CardWidget,
    ComboBox,
    FluentIcon,
    FluentWindow,
    InfoBar,
    InfoBarPosition,
    NavigationItemPosition,
    PushButton,
    StrongBodyLabel,
)

from app_helpers import (
    BASE,
    EGP,
    _startup_log,
    money,
    qr_url_with_pin,
    safe_float,
    safe_int,
    strict_float,
    strict_int,
)
from database import DB, SchemaMismatchError
import ui_dialogs
import ui_dialogs as messagebox
from ui_login import LoginWindow, force_password_change_dialog
from ui_tabs_core import CoreTabsMixin
from ui_tabs_ops import OpsTabsMixin
from ui_tabs_system import SystemTabsMixin
from ui_delivery import DeliveryTabsMixin
from ui_master_data import MasterDataMixin
import ui_theme

try:
    import printer as receipt_printer
except Exception:
    receipt_printer = None


class App(MasterDataMixin, CoreTabsMixin, OpsTabsMixin, SystemTabsMixin,
          DeliveryTabsMixin, FluentWindow):
    """Main FluentWindow application shell combining all pharmacy tabs."""

    _ui_signal = Signal(object)
    EMPLOYEE_HIDDEN_TABS = (3, 5, 7, 8)

    def __init__(self, db, user):
        self.db = db
        self.user = user
        self.username = user["username"]
        self.role = user["role"]
        self.is_admin = self.role == "admin"

        super().__init__()
        self._ui_signal.connect(self._on_ui_dispatch, Qt.QueuedConnection)

        # Fix RTL for FluentWindow internals:
        # Keep titleBar buttons on the right (they're LTR by design — keep it)
        try:
            self.titleBar.setLayoutDirection(Qt.LeftToRight)
        except Exception:
            pass
        # v6.80: عنوان البرنامج (في شريط العنوان) على اليمين جنب أزرار النافذة،
        # زي باقي العناوين. الأزرار نفسها تفضل LTR على اليمين.
        try:
            _tl = self.titleBar.hBoxLayout
            # شيل الفراغ اللي في النص (كان بيخلي العنوان في النص) وحط الفراغ
            # قبل الأيقونة، فيبقى الأيقونة والعنوان على اليمين جنب الأزرار.
            for _i in range(_tl.count() - 1, -1, -1):
                _it = _tl.itemAt(_i)
                if _it is not None and _it.spacerItem() is not None:
                    _tl.removeItem(_it)
            _tl.insertStretch(0, 1)
        except Exception:
            pass

        # Branch scope
        _b, _u = db.scope_for_user(self.username)
        db.set_scope(_b, _u)
        db.set_actor(self.username, "desktop")
        try:
            import updater as _upd
            db.app_version = (_upd.local_git_sha() or db.get_setting("update_applied_sha", ""))[:12]
        except Exception:
            pass
        db.syslog("info", "desktop", "app_start", "user=%s role=%s" % (self.username, self.role))
        self._install_error_logging()

        # Theme & customization settings
        self.theme_name = ui_theme.get_theme_name(db)
        self.ui_accent = db.get_setting("ui_accent", "teal") or "teal"
        if self.ui_accent not in ui_theme.ACCENTS:
            self.ui_accent = "teal"
        self.ui_font_size = db.get_setting("ui_font_size", "normal") or "normal"
        self.ui_font_delta = ui_theme.font_scale_for(self.ui_font_size)
        self.ui_alerts_top = (db.get_setting("ui_alerts_top", "1") or "1") != "0"
        self.ui_dash_cards = db.get_setting("ui_dash_cards", "") or ""

        # NOTE: never call setLayoutDirection() on the FluentWindow itself.
        # It reverses the window's *internal* HBoxLayout (nav panel + content
        # column) and shuffles the title bar, top bar and pages around.
        # RTL comes from QApplication (ui_theme.apply_qt_theme / main()) and
        # cascades to every content widget automatically.
        self.setWindowTitle(
            "صيدلية المؤسسة v7.37 | المستخدم: %s (%s)"
            % (self.username, "مدير" if self.is_admin else "موظف")
        )
        self.pal = ui_theme.apply_qt_theme(
            QApplication.instance(), self.theme_name, self.ui_accent, self.ui_font_delta
        )
        ui_dialogs.set_theme(self.theme_name, self.ui_accent)
        self._theme_qss_ver = 1
        self._theme_qss = ui_theme.window_qss(self.theme_name, self.ui_accent)
        ui_theme.setup_main_window_geometry(self, db)
        ui_theme.install_screen_fit(self)
        ui_theme.apply_win11_window_style(self, self.theme_name, self.ui_accent)

        # NavigationView appearance — scale with the screen so the panel never
        # eats the content area on small panels, and collapse to the icon rail
        # automatically when the window gets narrow.
        try:
            self.navigationInterface.setExpandWidth(ui_theme.nav_expand_width(self))
            self.navigationInterface.setCollapsible(True)
            self.navigationInterface.setMinimumExpandWidth(1100)
        except Exception:
            pass

        # State
        self._debounce_timers = {}
        self.cart = []
        self.held = []
        self.purchase_lines = []
        self.current_shift = self.db.open_shift_for(self.username)
        self.mobile_server = None
        self._live_last_sale_id = 0
        self._live_last_pending = -1
        self._live_last_ok = False
        self._live_last_server_running = None
        self._qr_drawn_url = None
        self._qr_drawn_running = None
        self._pending_update = None
        self._update_check_busy = False
        self._update_installing = False
        self._update_restart_required = False
        self._update_notice = None

        # Top header bar + Status strip docked cleanly above stackedWidget
        self._build_topbar()

        # Register tabs in Fluent NavigationView (lazy build for tabs 1..9)
        self._tab_built = {}
        self._tab_builders = {}
        self._tab_widgets = {}
        tab_specs = [
            (0, FluentIcon.HOME, "الرئيسية", self.build_dashboard, NavigationItemPosition.TOP),
            (1, FluentIcon.SHOPPING_CART, "الكاشير (POS)", self.build_pos, NavigationItemPosition.TOP),
            (2, FluentIcon.MARKET, "المخزون", self.build_inventory, NavigationItemPosition.TOP),
            (3, FluentIcon.DOCUMENT, "المشتريات والموردين", self.build_purchases, NavigationItemPosition.TOP),
            (4, FluentIcon.PEOPLE, "العملاء", self.build_customers, NavigationItemPosition.TOP),
            (5, FluentIcon.PIE_SINGLE, "التقارير", self.build_reports, NavigationItemPosition.TOP),
            (6, FluentIcon.DATE_TIME, "الخزنة والورديات", self.build_cash, NavigationItemPosition.TOP),
            (8, FluentIcon.ROBOT, "التنبؤ الذكي", self.build_ai, NavigationItemPosition.TOP),
            (9, FluentIcon.PHONE, "الموبايل والطباعة", self.build_mobile, NavigationItemPosition.TOP),
            (10, FluentIcon.SEND, "الدليفري", self.build_delivery, NavigationItemPosition.TOP),
            (7, FluentIcon.SETTING, "الإعدادات", self.build_settings, NavigationItemPosition.BOTTOM),
        ]
        hidden = set(self.hidden_tabs())
        for idx, icon, title, builder, pos in tab_specs:
            page = QWidget()
            page.setObjectName("tab_%d" % idx)
            self._tab_widgets[idx] = page
            self._tab_builders[idx] = builder
            if idx not in hidden:
                self.addSubInterface(page, icon, title, position=pos)

        # Build Dashboard immediately for crisp first paint
        self.build_dashboard(self._tab_widgets[0])
        self._tab_built[0] = True
        self.stackedWidget.currentChanged.connect(self._on_tab_changed)
        # First page + the two strips get the theme stylesheet now; the other
        # pages are stamped when they are first shown (see _after_tab_shown).
        QTimer.singleShot(0, self._stamp_theme_qss)

        # v6.31/v6.35: prebuild the everyday pages one per event-loop turn so
        # the first click on them is instant. The two heavy ones (Settings 7,
        # Mobile 9) stay on demand: building them right after login was what
        # pushed startup past five seconds, which Windows reports as "not
        # responding".
        # v7.42: Delivery (10) and Settings (7) join the queue at the END, with
        # a longer gap, because the owner reported that opening them is slow.
        # They are now built in the background after the everyday pages
        # instead of synchronously on the click.
        self._prebuild_queue = [
            i for i in (4, 6, 5, 8, 3, 1, 2, 10, 7)
            if i not in hidden and not self._tab_built.get(i)
        ]
        QTimer.singleShot(1200, self._prebuild_next)

        # The navigation panel reports its full stack height as a hard minimum,
        # which would push the window past short screens. It scrolls on its own,
        # so let it shrink instead.
        try:
            self.navigationInterface.setMinimumHeight(0)
        except Exception:
            pass

        # Shortcuts
        QShortcut(QKeySequence("F1"), self, activated=self.show_shortcuts)
        QShortcut(QKeySequence("F2"), self, activated=self.goto_pos)
        QShortcut(QKeySequence("F9"), self, activated=self._f9_complete_sale)

        # 3s live poll QTimer
        self._live_timer = QTimer(self)
        self._live_timer.setInterval(3000)
        self._live_timer.timeout.connect(self._safe_live_tick)
        self._live_timer.start()

        # v6.36: build the 55k-drug search index in the background, so the
        # first POS search is instant instead of freezing the window for ~3s.
        # Delayed a little so it does not compete with the first paint, the
        # tab prebuild and the update check all at once.
        QTimer.singleShot(2500, self._warm_search_index_later)

        # v6.35: if the UI thread ever stalls for more than 2.5s, write its
        # stack to startup.log instead of freezing silently.
        try:
            from app_helpers import start_hang_watchdog
            import os as _os
            beat = start_hang_watchdog(_os.path.join(BASE, "startup.log"))
            if beat is not None:
                self._hang_beat = QTimer(self)
                self._hang_beat.setInterval(250)
                self._hang_beat.timeout.connect(beat)
                self._hang_beat.start()
        except Exception:
            self._hang_beat = None

        self.update_topbar()
        self.refresh_dashboard()
        self.db.audit(self.username, "login", "role=%s" % self.role)

        # v6.75: حجوزات الدليفري اللي قعدت أكتر من المدة بتتفك عند الفتح
        try:
            import delivery as _dlv_start
            _dlv_start.auto_release_stale(self.db)
        except Exception:
            pass

        # Background services
        self._update_qtimer = QTimer(self)
        self._update_qtimer.setSingleShot(True)
        self._update_qtimer.timeout.connect(self._startup_update_check)
        self._update_qtimer.start(3000)

        try:
            import cloud_sync
            self._cloud_orders_thread = cloud_sync.start_order_polling(self.db.path)
        except Exception:
            self._cloud_orders_thread = None

        import automation
        self._automation = automation.Automation(self.db.path)
        self._automation.start()

        try:
            import remote_monitor
            self._remote_monitor = remote_monitor.Monitor(
                self.db.path, version=getattr(self.db, "app_version", "")
            )
            self._remote_monitor.start()
        except Exception:
            self._remote_monitor = None

    # ---------- Topbar & Status Banner ----------
    def _decorate_topbar_icons(self):
        """v6.47: أيقونات مرسومة بدل الإيموجي في شريط الأعلى (الحضور، كلمتي،
        المساعدة، الثيم). الإيموجي كان بيظهر مربعات ملوّنة على ويندوز."""
        try:
            import ui_icons
            ui_icons.decorate_buttons(self.topbar, ui_theme.palette(
                self.theme_name, self.ui_accent)["text"])
        except Exception:
            pass

    def _build_topbar(self):
        self.topbar = CardWidget(self)
        lay = QHBoxLayout(self.topbar)
        lay.setContentsMargins(14, 8, 14, 8)
        lay.setSpacing(10)
        # v6.80: الشريط العلوي RTL — اسم الصيدلية والمستخدم والوردية (العناوين)
        # على اليمين، وأزرار الشريط على الشمال. كان LTR فالعناوين كانت على
        # الشمال، وده عكس القاعدة: كل عناوين البرنامج على اليمين.
        self.topbar.setLayoutDirection(Qt.RightToLeft)

        brand = StrongBodyLabel("صيدلية المؤسسة")
        brand.setStyleSheet(f"color: {self.pal['text']};")
        self._lbl_brand = brand
        lay.addWidget(brand)

        self.lbl_top_pharmacy = StrongBodyLabel("")
        self.lbl_top_user = BodyLabel("")
        self.lbl_top_shift = StrongBodyLabel("")
        lay.addWidget(self.lbl_top_pharmacy)
        lay.addWidget(self.lbl_top_user)
        lay.addWidget(self.lbl_top_shift)
        lay.addStretch(1)

        if not self.is_admin:
            b_pw = PushButton("🔑 كلمتي")
            b_pw.clicked.connect(self.change_password_dialog)
            lay.addWidget(b_pw)

        b_att = PushButton("🕒 الحضور")
        b_att.clicked.connect(self.attendance_dialog)
        lay.addWidget(b_att)

        self._build_branch_selector(lay)

        self.btn_theme = PushButton("داكن" if self.theme_name == "light" else "فاتح")
        self._decorate_topbar_icons()
        self.btn_theme.clicked.connect(self.toggle_theme)
        lay.addWidget(self.btn_theme)

        b_help = PushButton("❓ (F1)")
        b_help.clicked.connect(self.show_shortcuts)
        lay.addWidget(b_help)
        self.btn_help = b_help
        self._decorate_topbar_icons()


        # Compact Fluent status strip right under the top bar
        self._banner_wrap = QWidget(self)
        bl = QHBoxLayout(self._banner_wrap)
        bl.setContentsMargins(16, 4, 16, 4)
        bl.setDirection(QHBoxLayout.RightToLeft)
        self.banner = QLabel("جاهز — اختر تبويباً أو ابدأ البيع من الكاشير.")
        self.banner.setFont(ui_theme.qfont(10, bold=True))
        self.banner.setWordWrap(True)
        self.banner.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        bl.addWidget(self.banner, 1)

        # FluentWindow.widgetLayout is a *horizontal* layout that only holds
        # stackedWidget, so inserting rows into it lays them out side-by-side
        # as vertical strips (squashed content, top bar on the wrong edge).
        # Build a real vertical column instead: top bar, banner, pages.
        self.widgetLayout.removeWidget(self.stackedWidget)
        self.contentLayout = QVBoxLayout()
        self.contentLayout.setContentsMargins(0, 0, 0, 0)
        self.contentLayout.setSpacing(0)
        self.contentLayout.addWidget(self.topbar, 0)
        self.contentLayout.addWidget(self._banner_wrap, 0)
        self.contentLayout.addWidget(self.stackedWidget, 1)
        self.widgetLayout.addLayout(self.contentLayout, 1)

        self.show_banner("جاهز — اختر تبويباً أو ابدأ البيع من الكاشير.", "info")
        self._topbar_compact(self.width())

    def _topbar_compact(self, width):
        """Drop low-priority top-bar items on narrow windows so the bar never
        forces the window wider than the screen."""
        wide = width >= 1180
        mid = width >= 980
        for widget, visible in (
            (getattr(self, "_lbl_brand", None), wide),
            (getattr(self, "lbl_top_pharmacy", None), mid),
            (getattr(self, "lbl_top_user", None), mid),
            (getattr(self, "lbl_top_shift", None), wide),
            (getattr(self, "btn_help", None), mid),
        ):
            if widget is not None:
                widget.setVisible(visible)
        try:
            self.cb_branch.setMaximumWidth(200 if wide else 130)
        except Exception:
            pass

    def _build_branch_selector(self, lay):
        branches = self.db.list_branches(active_only=True)
        self._branch_by_label = {}
        if not branches:
            return
        if self.is_admin:
            labels = ["كل الفروع"] + [b["name"] for b in branches]
            for b in branches:
                self._branch_by_label[b["name"]] = b["id"]
            self.cb_branch = ComboBox()
            self.cb_branch.addItems(labels)
            self.cb_branch.currentIndexChanged.connect(self._on_branch_selected)
            lay.addWidget(self.cb_branch)
        else:
            name = next((b["name"] for b in branches if b["id"] == self.db.scope_branch), "بدون فرع")
            lay.addWidget(BodyLabel(name))

    def _on_branch_selected(self, _idx=0):
        label = self.cb_branch.currentText()
        bid = self._branch_by_label.get(label)
        self.db.set_scope(bid, None)
        for fn in ("refresh_dashboard", "cash_refresh", "inv_refresh", "refresh_pos_totals"):
            try:
                getattr(self, fn)()
            except Exception:
                pass
        self.show_banner("العرض الآن: " + label, "info")

    def show_banner(self, text, kind="info", toast=True):
        """Update the status strip, and (default) raise an InfoBar toast.

        v6.34: `toast=False` repaints the strip without a second popup. The
        theme switch used to pop the same message twice: once from
        apply_theme_now and again from the deferred _refresh_after_theme.
        """
        self._banner_kind = kind
        fg, bg = ui_theme.status_colors(kind, self.theme_name, self.ui_accent)
        if hasattr(self, "banner"):
            self.banner.setText(str(text))
            self.banner.setStyleSheet(f"color: {fg}; background: transparent;")
        if hasattr(self, "_banner_wrap"):
            self._banner_wrap.setStyleSheet(
                f"background-color: {bg}; border-bottom: 1px solid {ui_theme.palette(self.theme_name, self.ui_accent)['border']};"
            )
        if toast and kind in ("success", "error"):
            try:
                fn = InfoBar.success if kind == "success" else InfoBar.error
                fn(
                    title="",
                    content=str(text),
                    isClosable=True,
                    duration=2500,
                    position=InfoBarPosition.TOP,   # v6.38: centred at the top
                    parent=self,
                )
            except Exception:
                pass

    def update_topbar(self):
        try:
            row = self.db.conn.execute("SELECT value FROM settings WHERE key='pharmacy_name'").fetchone()
            name = row["value"] if row else "صيدلية المؤسسة"
            # v6.48: الاسم كان مطبوع مرتين (براند + ليبل) لو هو الاسم الافتراضي
            default_name = "صيدلية المؤسسة"
            self.lbl_top_pharmacy.setText("" if name == default_name else "|  %s" % name)
            self.lbl_top_user.setText("%s (%s)" % (self.username, "مدير" if self.is_admin else "موظف"))
            if getattr(self, "current_shift", None):
                self.lbl_top_shift.setText("وردية #%d مفتوحة" % self.current_shift["id"])
                self.lbl_top_shift.setStyleSheet(f"color: {self.pal['success']};")
            else:
                self.lbl_top_shift.setText("لا توجد وردية مفتوحة")
                self.lbl_top_shift.setStyleSheet(f"color: {self.pal['warning']};")
        except Exception:
            pass

    # ---------- Thread-safe Dispatcher & Debounce ----------
    def _ui_post(self, fn):
        try:
            self._ui_signal.emit(fn)
        except Exception:
            pass

    def _on_ui_dispatch(self, fn):
        try:
            fn()
        except Exception:
            pass

    def _debounce(self, key, ms, fn):
        """Restart one timer per key.

        v6.36: this used to create a fresh QTimer on every keystroke and keep
        it (parented to the window) forever, so typing in a search box left a
        trail of stopped timers behind. One timer per key, reconnected.
        """
        t = self._debounce_timers.get(key)
        if t is not None:
            try:
                t.stop()
                t.timeout.disconnect()
            except Exception:
                pass
        else:
            t = QTimer(self)
            t.setSingleShot(True)
            self._debounce_timers[key] = t
        t.timeout.connect(fn)
        t.start(ms)

    # ---------- Theme & Customization ----------
    def toggle_theme(self):
        self.apply_theme_now("dark" if self.theme_name == "light" else "light")

    def apply_theme_now(self, theme_name, accent=None, font_scale=None, notify=True):
        self.theme_name = theme_name
        if accent is not None:
            self.ui_accent = accent if accent in ui_theme.ACCENTS else "teal"
            self.db.set_setting("ui_accent", self.ui_accent)
        if font_scale is not None:
            self.ui_font_delta = int(font_scale)
            self.ui_font_size = {0: "normal", 2: "large", 4: "xlarge"}.get(self.ui_font_delta, "normal")
            self.db.set_setting("ui_font_size", self.ui_font_size)
        ui_theme.set_theme_name(self.db, theme_name)
        self.pal = ui_theme.apply_qt_theme(
            QApplication.instance(), theme_name, self.ui_accent, self.ui_font_delta
        )
        ui_dialogs.set_theme(theme_name, self.ui_accent)
        self._theme_qss_ver = getattr(self, "_theme_qss_ver", 0) + 1
        self._theme_qss = ui_theme.window_qss(theme_name, self.ui_accent)
        self._stamp_theme_qss()
        ui_theme.apply_win11_window_style(self, theme_name, self.ui_accent)

        if hasattr(self, "btn_theme"):
            self.btn_theme.setText("داكن" if theme_name == "light" else "فاتح")
            self._decorate_topbar_icons()
        if hasattr(self, "_lbl_brand"):
            self._lbl_brand.setStyleSheet(f"color: {self.pal['text']};")
        for group in ("dash_cards", "rep_cards", "ai_cards"):
            for card in getattr(self, group, {}).values():
                card.recolor(theme_name, self.ui_accent)
        if notify:
            # apply_customization passes notify=False and shows one message of
            # its own, so the user does not get two toasts for one click.
            self.show_banner(
                "تم تطبيق المظهر %s ✅" % ("الداكن" if theme_name == "dark" else "الفاتح"),
                "success")
        # v6.33: repainting the tables and re-reading them from the DB is not
        # needed to show the new colours, and it cost ~290ms on top of the
        # restyle. Let the window paint the new theme first, then refresh.
        QTimer.singleShot(0, self._refresh_after_theme)

    def _warm_search_index_later(self):
        try:
            self.db.warm_search_index()
        except Exception:
            pass

    def _stamp_theme_qss(self, page=None):
        """Apply the theme stylesheet to what is on screen, not to the window.

        Setting this stylesheet on the FluentWindow makes Qt re-polish every
        widget it contains (~330ms here, on every theme switch). The rules are
        generic (QDialog, QScrollArea, muted labels, separator frames, input
        padding), so applying them per page costs ~50ms and the page carries a
        version stamp: `_after_tab_shown` stamps the others the first time
        they are opened. Dialogs style themselves in ui_dialogs.
        """
        qss = getattr(self, "_theme_qss", None)
        if not qss:
            return
        ver = getattr(self, "_theme_qss_ver", 0)
        targets = []
        if page is not None:
            targets.append(page)
        else:
            try:
                targets.append(self.stackedWidget.currentWidget())
            except Exception:
                pass
            targets.extend([getattr(self, "topbar", None),
                            getattr(self, "_banner_wrap", None)])
        for w in targets:
            if w is None:
                continue
            try:
                w.setStyleSheet(qss)
                w.setProperty("theme_qss_ver", ver)
            except Exception:
                pass

    def _refresh_after_theme(self):
        """Repaint the row colours of the page in view only.

        v6.33: a theme switch used to rebuild the dashboard AND the whole
        inventory table (~340ms of DB + table work) no matter which tab was
        open — and the user is normally on Settings when they toggle the
        theme, so all of it was invisible. Tabs that paint their own coloured
        rows are marked stale and refresh themselves when opened.
        """
        try:
            # repaint the strip only: the success toast already fired in
            # apply_theme_now, a second one here showed the same text twice
            self.show_banner(self.banner.text(), getattr(self, "_banner_kind", "info"),
                             toast=False)
        except Exception:
            pass
        cur = self._current_tab_index()
        try:
            if cur == 0:
                self.refresh_dashboard()
            elif cur == 2:
                self.inv_refresh()
            elif cur == 8:
                self.ai_refresh()
            elif cur == 9:
                self.mobile_refresh()
        except Exception:
            pass
        # tab 0 and tab 9 already refresh on every visit; only 2 and 8 need
        # to remember that their rows are still painted in the old palette.
        self._theme_stale_tabs = set(getattr(self, "_theme_stale_tabs", set())) | {2, 8}
        self._theme_stale_tabs.discard(cur)
        try:
            self.update_topbar()
        except Exception:
            pass

    def _refresh_if_theme_stale(self, idx):
        stale = getattr(self, "_theme_stale_tabs", None)
        if not stale or idx not in stale:
            return
        stale.discard(idx)
        try:
            if idx == 2:
                self.inv_refresh()
            elif idx == 8:
                self.ai_refresh()
        except Exception:
            pass

    def apply_customization(self, accent, font_size_name, dash_cards, alerts_top):
        delta = ui_theme.font_scale_for(font_size_name)
        self.apply_theme_now(self.theme_name, accent=accent, font_scale=delta, notify=False)
        self.ui_dash_cards = ",".join(dash_cards)
        self.db.set_setting("ui_dash_cards", self.ui_dash_cards)
        self.ui_alerts_top = bool(alerts_top)
        self.db.set_setting("ui_alerts_top", "1" if alerts_top else "0")
        self._apply_dash_cards_visibility()
        self._layout_dashboard_bottom()
        self.refresh_dashboard()
        self.show_banner("تم تطبيق التخصيص ✅ — اللون والخط والبطاقات", "success")

    # ---------- Navigation & Lazy Tabs ----------
    def hidden_tabs(self):
        return () if self.is_admin else self.EMPLOYEE_HIDDEN_TABS

    def _current_tab_index(self):
        cur = self.stackedWidget.currentWidget()
        for idx, w in self._tab_widgets.items():
            if w is cur:
                return idx
        return 0

    def _ensure_tab(self, idx):
        if self._tab_built.get(idx):
            return
        builder = self._tab_builders.get(idx)
        if builder is None:
            return
        self._tab_built[idx] = True
        page = self._tab_widgets[idx]
        builder(page)
        # v6.62: أي إيموجي في نص زرار بيتحول لأيقونة مرسومة (أو بيتشال)،
        # فمفيش مربعات فاضية على ويندوز.
        try:
            import ui_icons
            ui_icons.decorate_buttons(page)
            ui_icons.decorate_labels(page)
        except Exception:
            pass
        # Responsive + direction pass over everything the builder created.
        ui_theme.responsive_pass(page)
        adapt = getattr(self, "_adapt_page_layout", None)
        if callable(adapt):
            try:
                adapt(idx)
            except Exception:
                pass
        # v7.33: التركيز الأول على الباركود في الكاشير (وعد v6.55). الـ
        # responsive pass وإعادة الترتيب بيعيدوا تركيب الودجت، فبيروح
        # التركيز اللي build_pos حاطه في الآخر. بنرجّعه بعد ما الصفحة تستقر.
        if idx == 1:
            try:
                _bc = getattr(self, "e_barcode", None)
                if _bc is not None:
                    QTimer.singleShot(0, _bc.setFocus)
            except Exception:
                pass
        # v7.42: الصفحة بتاخد ستايل الثيم وقت بنائها (في الخلفية) بدل أول ما
        # تتفتح. ده كان بيأخر أول ضغطة على الإعدادات والدليفري بحوالي 60-120ms.
        try:
            self._stamp_theme_qss(page)
        except Exception:
            pass

    def _prebuild_next(self):
        """Build one not-yet-built page, then yield to the event loop again.

        v7.06: مش بنبني صفحة وقت ما فيه نافذة (popup) مفتوحة. النافذة
        المودال بتخلي حلقة الأحداث تفضل شغالة، فالبناية كانت بتكمل تحتها
        والصفحة اللي قدام الكاشير تبقى واقفة وهو شايف النافذة — ده اللي
        كان بيخلي البرنامج «يقف» مع أي نافذة. دلوقتي البناية بتستنى لما
        النافذة تتقفل وبعدها تكمّل.
        """
        queue = getattr(self, "_prebuild_queue", None)
        if not queue:
            return
        try:
            from PySide6.QtWidgets import QApplication
            if QApplication.activeModalWidget() is not None:
                QTimer.singleShot(200, self._prebuild_next)
                return
        except Exception:
            pass
        idx = queue.pop(0)
        try:
            self._ensure_tab(idx)
        except Exception:
            pass
        if queue:
            # v7.42: the heavy pages at the end of the queue get a longer gap,
            # so their build does not land right after another one.
            QTimer.singleShot(900 if idx in (10, 7) else 120, self._prebuild_next)

    def switchTo(self, interface):
        """FluentWindow.switchTo with the 250ms slide-in dropped on fast hops.

        The stock animation re-composites the whole page every frame. When the
        user is clicking through tabs quickly that turns into visible lag, and
        the animation is worth nothing anyway — so a hop that follows another
        within 350ms switches instantly.
        """
        import time as _t
        now = _t.monotonic()
        rapid = (now - getattr(self, "_last_switch_at", 0.0)) < 0.35
        self._last_switch_at = now
        if not rapid:
            return super().switchTo(interface)
        stack = self.stackedWidget
        ani = getattr(stack, "_ani", None)
        if ani is not None:
            try:
                ani.stop()
            except Exception:
                pass
        was = stack.isAnimationEnabled()
        stack.setAnimationEnabled(False)
        try:
            return super().switchTo(interface)
        finally:
            stack.setAnimationEnabled(was)

    def goto_tab(self, index):
        if index in self.hidden_tabs():
            messagebox.showerror("صلاحيات", "هذه الصفحة للمدير فقط", parent=self)
            return
        page = self._tab_widgets.get(index)
        if page is None:
            return
        self._ensure_tab(index)
        self.switchTo(page)

    def goto_pos(self):
        self.goto_tab(1)
        QTimer.singleShot(80, lambda: hasattr(self, "e_barcode") and self.e_barcode.setFocus())

    def _on_tab_changed(self, _stack_idx):
        idx = self._current_tab_index()
        if idx in self.hidden_tabs():
            self.goto_tab(0)
            return
        self._ensure_tab(idx)
        # Let the new page paint before doing its DB work, so the switch itself
        # is never held up by a query.
        QTimer.singleShot(0, lambda i=idx: self._after_tab_shown(i))

    def _after_tab_shown(self, idx):
        # Pages opened for the first time after a theme switch still carry the
        # previous stylesheet version: stamp them now. This replaces the old
        # window-wide restyle on every theme change.
        page = self._tab_widgets.get(idx)
        try:
            if page is not None and page.property("theme_qss_ver") != getattr(self, "_theme_qss_ver", 0):
                self._stamp_theme_qss(page)
        except Exception:
            pass
        # Newly built pages: Arabic right-to-left, English left-to-right.
        try:
            ui_theme.apply_auto_direction(self.stackedWidget.currentWidget())
        except Exception:
            pass
        # A theme switch during an earlier visit left this page's coloured
        # rows in the old palette: repaint them now that it is visible.
        self._refresh_if_theme_stale(idx)
        if idx == 0:
            self.refresh_dashboard()
        elif idx == 9:
            self.mobile_refresh()
            self._qr_refresh()

    def show_shortcuts(self):
        txt = (
            "⌨️ اختصارات البرنامج\n\n"
            "F1  — عرض هذه النافذة\n"
            "F2  — الانتقال للكاشير والتركيز على الباركود\n"
            "F9  — إتمام البيع في الكاشير\n"
            "Enter في خانة الباركود — إضافة الصنف بالباركود\n"
            "ضغطتان على صنف في نتائج البحث — إضافته للفاتورة\n"
            "ضغطتان على صنف في المخزون — عرض تشغيلاته وصلاحياته\n\n"
            "💡 نصائح سريعة:\n"
            "• الباركود رقم تعريف فقط؛ لو غير معروف اربطه مرة واحدة.\n"
            "• البيع يأخذ دائماً من أقرب تشغيلة تنتهي أولاً (FEFO).\n"
            "• خذ نسخة احتياطية من الإعدادات قبل أي تحديث."
        )
        messagebox.TextViewerDialog(self, "اختصارات لوحة المفاتيح — F1", txt, width=520, height=400).exec()

    # ---------- 3s Live Poll ----------
    def _safe_live_tick(self):
        try:
            self._live_tick()
        except Exception:
            try:
                import traceback
                err = traceback.format_exc(limit=3)
                if getattr(self, "_live_last_error", "") != err:
                    self._live_last_error = err
                    with open(os.path.join(BASE, "error.log"), "a", encoding="utf-8") as f:
                        f.write("live_poll %s\n%s\n" % (datetime.now().isoformat(timespec="seconds"), err))
            except Exception:
                pass

    def _live_tick(self):
        """3s poll.

        v6.35: because every tab is prebuilt now, the old unconditional
        `_qr_refresh()` ran on EVERY tick (it used to be a no-op until the
        Mobile tab had been opened), and a changed sale count refreshed the
        dashboard no matter which tab was open. With the mobile server up that
        was constant widget churn on the UI thread for minutes on end, which
        is what pushed the app into "not responding". Now the poll keeps its
        cheap status update, and only the visible page is refreshed.
        """
        # v7.06: ولا تحديث كل 3 ثوانٍ وقت ما نافذة مفتوحة. إعادة بناء
        # الجداول تحت النافذة هي اللي كانت بتخلي الشاشة تتلخبط وتبان واقفة.
        try:
            from PySide6.QtWidgets import QApplication
            if QApplication.activeModalWidget() is not None:
                return
        except Exception:
            pass
        try:
            row = self.db.conn.execute("SELECT MAX(id) AS m FROM sales").fetchone()
            last_id = row["m"] if row and row["m"] is not None else 0
            pend = self.db.conn.execute(
                "SELECT COUNT(*) AS c FROM sales WHERE source='mobile' "
                "AND status='completed' AND (printed_at IS NULL OR printed_at='')"
            ).fetchone()["c"]
            self._live_last_ok = True
        except Exception:
            self._live_last_ok = False
            self._live_update_status_label()
            return

        changed = (last_id != self._live_last_sale_id) or (pend != self._live_last_pending)
        self._live_last_sale_id = last_id
        self._live_last_pending = pend
        self._live_update_status_label()

        running = getattr(self, "mobile_server", None) is not None and self.mobile_server.running
        if running != self._live_last_server_running:
            self._live_last_server_running = running
            changed = True
        cur = self._current_tab_index()
        if cur == 9 and hasattr(self, "qr_label"):
            self._qr_refresh()
        if not changed:
            return
        # Only the page in view is refreshed; the others pick the change up
        # when they are opened (_after_tab_shown / their own refresh button).
        try:
            if cur == 9:
                self.mobile_refresh()
            elif cur == 0:
                self.refresh_dashboard()
            elif cur == 1:
                self.pos_search_refresh()
        except Exception:
            pass
        try:
            if getattr(self, "_inv_win", None) is not None and self._inv_win.isVisible():
                self._inv_refresh()
        except Exception:
            pass

    def _live_update_status_label(self):
        if not hasattr(self, "lbl_live_update"):
            return
        now = datetime.now().strftime("%H:%M")  # v6.62: ساعة ودقيقة، زي باقي الشاشات
        if self._live_last_ok:
            self.lbl_live_update.setText("متصل — آخر تحديث: %s (كل 3 ثوانٍ)" % now)
        else:
            self.lbl_live_update.setText("غير متصل — آخر محاولة: %s" % now)

    # ---------- Global Exception Handler ----------
    def _install_error_logging(self):
        import traceback as _tb
        from database import redact_text
        app = self
        app._in_error_dialog = False

        def handle_exception(exc, val, tb):
            raw_tb = "".join(_tb.format_exception(exc, val, tb))
            safe_tb = redact_text(raw_tb, 4000)
            err_msg = redact_text("%s: %s" % (exc.__name__, val), 400)
            # v6.83: الشاشة بتقول جملة عربية واحدة + كود، والتفاصيل في اللوج
            # بس — عشان محدش يشوف اسم استثناء أو مسار ملف في وشه.
            try:
                import errors as _errors
                code, sentence = _errors.friendly(val, "ui")
            except Exception:
                _errors = None
                code = "----"
                sentence = ("حصل خطأ غير متوقع أثناء العملية. جرّب تاني، ولو "
                            "اتكرر ابعت الكود اللي تحت للدعم.")
            try:
                app.db.syslog("error", "desktop", "ui_exception",
                              "[%s] %s" % (code, err_msg), safe_tb[-3000:])
            except Exception:
                pass
            try:
                with open(os.path.join(BASE, "error.log"), "a", encoding="utf-8") as f:
                    f.write("\n[%s] [كود %s] %s\n%s\n" % (datetime.now().strftime("%Y-%m-%d %H:%M:%S"), code, err_msg, safe_tb))
            except Exception:
                pass
            _tb.print_exception(exc, val, tb)
            if getattr(app, "_in_error_dialog", False):
                return

            def show_box():
                if getattr(app, "_in_error_dialog", False):
                    return
                app._in_error_dialog = True
                try:
                    ui_dialogs.showerror(
                        "حصل خطأ",
                        "%s\n\nكود: %s\n\nالتفاصيل اتسجلت في ملف "
                        "error.log بجانب البرنامج — ابعت الكود ده لو "
                        "احتجت مساعدة. تقدر تكمّل شغل عادي."
                        % (sentence, code),
                        parent=app,
                    )
                except Exception:
                    pass
                finally:
                    app._in_error_dialog = False

            if threading.current_thread() is threading.main_thread():
                show_box()
            else:
                app._ui_post(show_box)

        sys.excepthook = handle_exception
        threading.excepthook = lambda args: handle_exception(args.exc_type, args.exc_value, args.exc_traceback)

    # ---------- Window Lifecycle ----------
    def _adapt_page_layout(self, idx=None):
        """Flip wide/tall layouts to match the current window width."""
        width = self.width()
        # POS: search results beside the cart when wide, stacked when narrow.
        split = getattr(self, "_pos_split", None)
        if split is not None:
            want = Qt.Horizontal if width >= 1180 else Qt.Vertical
            if split.orientation() != want:
                split.setOrientation(want)
            # v6.38: give the results table ~63% of the pane so its eight
            # columns fit without clipping (they were cut to ~690px). Qt
            # re-distributes by size hints on every resize, so the ratio is
            # re-applied here instead of once at build time.
            if want == Qt.Vertical:
                # v7.07: الشاشة الضيقة بتحوّل الـsplitter رأسي (نتائج فوق،
                # فاتورة تحت). لو الارتفاع قليل كان الكارتين بيركبوا فوق
                # بعضهم. بنطلّب ارتفاع يكفي الاتنين، والصفحة بتتمرّر.
                need = 0
                for i in range(split.count()):
                    child = split.widget(i)
                    if child is not None:
                        need += child.minimumSizeHint().height()
                split.setMinimumHeight(max(220, need + split.handleWidth()))
            else:
                # v6.50: في الوضع الأفقي ميحجزش ارتفاع أكبر من المتاح،
                # فآخر سطر في الصفحة مايتقصّش عند 1366×768.
                split.setMinimumHeight(220)
            span = split.width() if want == Qt.Horizontal else split.height()
            if span > 320:
                first = int(span * 0.63)
                split.setSizes([first, max(0, span - first - split.handleWidth())])

    def resizeEvent(self, event):
        super().resizeEvent(event)
        try:
            self._topbar_compact(self.width())
        except Exception:
            pass
        for idx in list(getattr(self, "_tab_built", {}).keys()):
            try:
                self._adapt_page_layout(idx)
            except Exception:
                pass

    def closeEvent(self, event):
        ui_theme.save_main_window_geometry(self, self.db)
        try:
            self._live_timer.stop()
        except Exception:
            pass
        try:
            if getattr(self, "mobile_server", None) is not None:
                self.mobile_server.stop()
        except Exception:
            pass
        super().closeEvent(event)


def _try_restore_latest_backup():
    db_path = os.path.join(BASE, "pharmacy.db")
    folder = os.path.join(BASE, "backups")
    try:
        cands = [os.path.join(folder, f) for f in os.listdir(folder) if f.startswith("pharmacy_") and f.endswith(".db")]
    except Exception:
        return False
    cands.sort(key=lambda p: os.path.getmtime(p), reverse=True)
    for cand in cands:
        try:
            if not DB.verify_backup(cand):
                continue
            stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
            for suffix in ("", "-wal", "-shm"):
                p = db_path + suffix
                if os.path.exists(p):
                    os.rename(p, "%s.corrupt-%s%s" % (db_path, stamp, suffix))
            shutil.copyfile(cand, db_path)
            return True
        except Exception:
            continue
    return False


def _enable_dpi_awareness():
    try:
        import ctypes
        ctypes.windll.shcore.SetProcessDpiAwareness(2)
        return
    except Exception:
        pass
    try:
        import ctypes
        ctypes.windll.user32.SetProcessDPIAware()
    except Exception:
        pass


def _show_fatal_error(title, summary, detail=""):
    try:
        from database import redact_text
        safe_detail = redact_text(detail, 1200) if detail else ""
    except Exception:
        safe_detail = str(detail or "")[:1200]
    msg = summary
    if safe_detail:
        msg += "\n\nالتفاصيل:\n" + safe_detail
    msg += "\n\nتم حفظ سجل الخطأ في:\n" + os.path.join(BASE, "error.log")
    try:
        if QApplication.instance() is None:
            _qapp = QApplication(sys.argv)
            _qapp.setLayoutDirection(Qt.RightToLeft)
            ui_theme.apply_qt_theme(_qapp, "dark", "teal", 0)
        ui_dialogs.showerror(title, msg, parent=None)
        return
    except Exception:
        pass
    try:
        print(title + ": " + msg)
    except Exception:
        pass


def _show_first_run_passwords(db, passwords):
    """v7.41: كلمات سر أول تشغيل — شاشة كبيرة مستحيل تفوتها.

    الشاشة دي modal، عالية التباين، وفيه زرار نسخ، ومش بتتقفل غير لما
    الصيدلي يعلّم إنه كتب الكلمات. والكلمات نفسها بتفضل محفوظة في
    الإعدادات لحد التأكيد ده — فلو البرنامج اتقفل أو الشاشة ما اتأكدتش،
    بتظهر تاني أول ما يفتح. بعد التأكيد بتتمسح ومش بتتخزن كنص في أي مكان.
    """
    try:
        import first_run
        first_run.show_passwords(db, passwords)
        return
    except Exception as _e:
        _startup_log("first-run dialog failed: %s" % type(_e).__name__)
    try:
        print("\n".join("%s: %s" % (u, passwords[u]) for u in ("admin", "cashier")
                        if u in passwords))
    except Exception:
        pass


def main():
    _enable_dpi_awareness()
    # Fractional scaling (125% / 150% / 175%) must not round the UI up into a
    # size the screen cannot show; PassThrough keeps the logical size faithful.
    try:
        QGuiApplication.setHighDpiScaleFactorRoundingPolicy(
            Qt.HighDpiScaleFactorRoundingPolicy.PassThrough
        )
    except Exception:
        pass
    qapp = QApplication.instance() or QApplication(sys.argv)
    # Arabic interface flows right-to-left; every text widget is then flipped
    # to left-to-right automatically when it holds English text.
    qapp.setLayoutDirection(Qt.RightToLeft)
    ui_theme.install_auto_direction(qapp)
    qapp.setApplicationName("Pharmacy Enterprise")
    # v6.39: brand mark as the window / taskbar icon, for every window and dialog
    try:
        _icon = ui_theme.app_icon()
        if _icon is not None and not _icon.isNull():
            qapp.setWindowIcon(_icon)
    except Exception:
        pass

    try:
        db = DB()
    except SchemaMismatchError as exc:
        # v7.21: القاعدة والبرنامج مش متفقين — بنقف بجملة واحدة، ومفيش
        # استعادة تلقائية هنا: القاعدة مش تالفة، هي بس من إصدار تاني.
        _startup_log("schema mismatch: %s" % exc)
        _show_fatal_error("إصدار قاعدة البيانات", exc.sentence, "")
        return
    except Exception as exc:
        restored = _try_restore_latest_backup()
        db = None
        if restored:
            try:
                db = DB()
            except Exception:
                db = None
        if db is None:
            import traceback
            tb_txt = traceback.format_exc()
            try:
                with open(os.path.join(BASE, "error.log"), "w", encoding="utf-8") as f:
                    f.write(tb_txt)
            except Exception:
                pass
            _startup_log("database open FAILED (restored=%s)" % restored)
            _show_fatal_error(
                "خطأ في قاعدة البيانات",
                "تعذّر فتح قاعدة البيانات pharmacy.db"
                + (" (تمت استعادة نسخة احتياطية لكنها لم تعمل)." if restored else " ولا توجد نسخة احتياطية سليمة."),
                "%s: %s" % (type(exc).__name__, exc),
            )
            return

    _startup_log("app start: database ok")
    # v6.92: الترخيص — بداية التجربة وعلامة أعلى تاريخ شافه البرنامج.
    # مفيش أي حجب هنا: مجرد تسجيل الحالة.
    try:
        import licensing as _lic
        _lic.mark_trial_start(db)
        _lic.note_seen(db)
    except Exception as _e:
        _startup_log("licence init skipped: %s" % type(_e).__name__)
    # v6.93: تحذير الترخيص — تحذير بس، مفيش حجب هنا. المدير بيشوفه دايماً،
    # والكاشير بيشوفه بس لو وقف البيع مشغّل على الجهاز ده (وهو مقفول
    # افتراضياً، فشاشة الكاشير زي ما هي بالحرف).
    # v7.30: تحذيرات التشغيل بتتجمع هنا وبتتعرض بعد ما النافذة تتعمل.
    # قبل كده الكود ده كان بيستخدم self جوه main() اللي مالوش self،
    # فالبرنامج كان بيقف بـ NameError أول ما يفتح. الصلاحية بتيجي من
    # win.is_admin بعد الدخول، مش من تخمين.
    _lic_warn = ""
    _lic_enforced = False
    _startup_warns = []
    try:
        import licensing as _lic_w
        _lic_warn = _lic_w.warning_text(db)
        _lic_enforced = bool(_lic_w.enforce_enabled(db))
        if _lic_warn:
            _startup_log("licence warning ready: %s" % _lic_w.effective(db)["state"])
    except Exception as _e:
        _startup_log("licence warning skipped: %s" % type(_e).__name__)
    # v6.98: تحذير النسخ الاحتياطي — للمدير بس، تحذير من غير أي حجب.
    # قبل كده فشل النسخ كان بيتسجل في الإعدادات بس، فممكن يعدّي أسبوع
    # من غير ما حد ياخد باله إن مفيش نسخة.
    try:
        import automation as _auto
        import secure_backup as _sb
        for _w in (_auto.backup_warning(db), _sb.warning(db, BASE)):
            if _w:
                _startup_warns.append(_w)
    except Exception as _e:
        _startup_log("startup warnings skipped: %s" % type(_e).__name__)
    # v6.88: أول تشغيل على قاعدة جديدة — كلمة سر عشوائية بدل admin123،
    # بتتعرض مرة واحدة. قاعدة موجودة مبتتلمسش (الدالة بترجع {} بنفسها).
    try:
        _first_run = db.rotate_first_run_passwords()
    except Exception as _e:
        _first_run = {}
        _startup_log("first-run passwords failed: %s" % type(_e).__name__)
    if not _first_run:
        # v7.41: الكلمات بتفضل محفوظة لحد ما الصيدلي يتأكد إنه كتبها.
        # قبل كده كانت بتتمسح بمجرد القراءة، فلو الشاشة عدّت عليه ضاعت
        # للأبد ولازم يعمل حسابات جديدة.
        try:
            import first_run as _first_run_mod
            _first_run = _first_run_mod.pending_credentials(db)
        except Exception as _e:
            _first_run = {}
            _startup_log("first-run credentials read failed: %s" % type(_e).__name__)
    if _first_run:
        _startup_log("first-run passwords issued for %d account(s)"
                     % len(_first_run))
        _show_first_run_passwords(db, _first_run)
    try:
        login = LoginWindow(db, log_fn=_startup_log)
        user = login.run()
        if not user:
            _startup_log("login closed without a user — clean exit")
            db.close()
            return
        _startup_log("login accepted: user=%s" % user["username"])

        def _startup_backup_async():
            try:
                folder = os.path.join(BASE, "backups")
                newest = 0.0
                if os.path.isdir(folder):
                    for f in os.listdir(folder):
                        if f.startswith("pharmacy_") and f.endswith(".db"):
                            newest = max(newest, os.path.getmtime(os.path.join(folder, f)))
                import time as _time
                if newest == 0.0 or _time.time() - newest > 24 * 3600:
                    bdb = DB(path=db.path, init=False)
                    try:
                        bdb.backup()
                    finally:
                        bdb.close()
            except Exception as _bk_e:
                # v7.08: قبل كده كان `except: pass` — نسخة تفشل كل يوم
                # ومافيش أي أثر في أي مكان. دلوقتي السبب بيتسجل في إعداد
                # البرنامج (اللي تحذير التشغيل بيقراه) وفي سجل النظام
                # وفي startup.log.
                try:
                    import automation as _auto_bk
                    _bk_reason = _auto_bk.record_backup_failure(db, _bk_e, where="startup")
                except Exception:
                    _bk_reason = type(_bk_e).__name__
                _startup_log("startup backup FAILED: %s" % _bk_reason)

        threading.Thread(target=_startup_backup_async, daemon=True).start()
        try:
            if receipt_printer is not None:
                receipt_printer.prune_receipts(BASE)
        except Exception:
            pass

        win = App(db, user)
        win.show()
        win.raise_()
        win.activateWindow()
        _startup_log("main window shown")

        # v7.30: تحذير الترخيص والنسخ الاحتياطي — هنا بس، بعد ما بقى
        # فيه نافذة وحساب داخل. المدير بيشوف التحذيرين، والكاشير بيشوف
        # تحذير الترخيص بس لو البيع متوقف على الجهاز ده.
        try:
            _show = list(_startup_warns)
            if _lic_warn and (_lic_enforced or win.is_admin):
                _show.insert(0, _lic_warn)
            if _show and (win.is_admin or _lic_enforced):
                win.show_banner("\n".join(_show), "warning", toast=False)
                _startup_log("startup warnings shown: %d" % len(_show))
        except Exception as _e:
            _startup_log("startup warnings show skipped: %s" % type(_e).__name__)

        # v7.13: فحص سلامة الملف بعد ما النافذة تطلع — مش قبلها، عشان
        # الفحص (٨٦ مللي على ١٠٠ ألف صنف) ميبطّأش أول نافذة. لو الملف
        # فيه صفحة تالفة، البرنامج كان بيشتغل عادي ويقع بعدين في نص شغل
        # برسالة عامة؛ دلوقتي بيقول من الأول إن الملف تعبان.
        def _health_check_later():
            try:
                hdb = DB(path=db.path, init=False)
                try:
                    ok, detail = hdb.health_check()
                finally:
                    hdb.close()
                db.set_setting("db_last_health",
                               ("ok" if ok else detail)[:300])
                if not ok:
                    db.syslog("error", "database", "health_check_failed", detail)
                    _startup_log("db health check FAILED: %s" % detail[:200])
                    try:
                        win.show_banner(
                            "ملف قاعدة البيانات فيه مشكلة (%s). البرنامج شغال، "
                            "بس اعمل نسخة احتياطية فوراً واستعيد آخر نسخة سليمة "
                            "من شاشة النسخ الاحتياطي." % detail[:120],
                            "error", toast=False)
                    except Exception:
                        pass
                else:
                    _startup_log("db health check: ok")
            except Exception as _he:
                _startup_log("db health check skipped: %s" % type(_he).__name__)

        QTimer.singleShot(1500, _health_check_later)

        # v6.82: تصليح قواعد جدار الحماية من نفسه مع كل تشغيل — القواعد
        # المعروفة بتتحدد على شبكة الهوت سبوت (العامة) وlocalsubnet
        # (الخاصة). في ثريد لوحده عشان ما يعلّقش التشغيل، ولو مش مسؤول
        # بيكتب في firewall.log ويكمّل عادي.
        def _firewall_self_repair():
            try:
                import firewall as _fw
                _fw.self_repair_on_startup()
            except Exception as _e:
                _startup_log("firewall self-repair skipped: %s" % _e)

        threading.Thread(target=_firewall_self_repair, daemon=True).start()
        qapp.exec()
    except Exception as exc:
        import traceback
        tb_txt = traceback.format_exc()
        traceback.print_exc()
        _startup_log("FATAL exception — see error.log")
        try:
            with open(os.path.join(BASE, "error.log"), "w", encoding="utf-8") as f:
                f.write(tb_txt)
        except Exception:
            pass
        _show_fatal_error(
            "خطأ غير متوقع أثناء التشغيل",
            "توقف البرنامج بسبب خطأ غير متوقع.",
            "%s: %s" % (type(exc).__name__, exc),
        )
    finally:
        try:
            db.close()
        except Exception:
            pass


if __name__ == "__main__":
    main()

# -*- coding: utf-8 -*-
"""
Core tabs mixin (PySide6-Fluent-Widgets):
  - Tab 0: Dashboard
  - Tab 1: POS (الكاشير)
  - Tab 2: Inventory (المخزون)
  - Tab 3: Purchases & Suppliers (المشتريات والموردين)
  - Tab 4: Customers (العملاء)
"""
from datetime import date, datetime, timedelta
import csv
import re
import sqlite3
import time as _t

from PySide6.QtCore import QItemSelectionModel, QTimer, Qt, QUrl
from PySide6.QtGui import QImage, QPixmap, QTextDocument
from PySide6.QtWidgets import (
    QAbstractItemView,
    QButtonGroup,
    QDialog,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QSizePolicy,
    QTableWidgetItem,
    QTextBrowser,
    QSplitter,
    QVBoxLayout,
    QWidget,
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
    PrimaryPushButton,
    PushButton,
    SearchLineEdit,
    StrongBodyLabel,
    SubtitleLabel,
    TableWidget,
    TitleLabel,
)

from app_helpers import BASE, ar_date, ar_datetime, money, safe_float, safe_int, strict_float, strict_int
from database import (
    DB,
    allowed_units,
    discount_label,
    drug_default_line_discount,
    ean13_png_bytes,
    unit_label,
    unit_price,
    units_for_qty,
    units_per_box,
)
import report_tools
import ui_dialogs as messagebox
import ui_theme

try:
    import ai_forecast
except Exception:
    ai_forecast = None
try:
    import mobile_server
except Exception:
    mobile_server = None
try:
    import printer as receipt_printer
except Exception:
    receipt_printer = None


class CoreTabsMixin:
    """Dashboard, POS, Inventory, Purchases, Customers tabs & dialogs."""

    # Arabic-native dosage-form picker. Stored values may be Arabic or the
    # legacy English names; both are understood by database.allowed_units().
    FORM_AR = {
        "Tablets": "أقراص",
        "Capsules": "كبسولات",
        "Syrup": "شراب",
        "Suspension": "معلق",
        "Drops": "قطرة",
        "Cream": "كريم",
        "Ointment": "مرهم",
        "Gel": "جل",
        "Spray": "بخاخ",
        "Injection": "حقن",
        "Sachet": "أكياس",
        "Suppository": "تحاميل",
    }

    # =========================================================================
    # Dashboard (Tab 0)
    # =========================================================================
    def _dash_visible_cards(self):
        all_keys = ["sales", "profit", "cash", "invoices", "low", "expiry", "critical", "inv_value"]
        if not getattr(self, "ui_dash_cards", ""):
            vis = set(all_keys)
        else:
            vis = {k.strip() for k in self.ui_dash_cards.split(",") if k.strip()} or set(all_keys)
        if not self.is_admin:
            vis -= {"profit", "inv_value"}
        return vis

    def _apply_dash_cards_visibility(self):
        vis = self._dash_visible_cards()
        for key, card in getattr(self, "dash_cards", {}).items():
            card.setVisible(key in vis)

    def _layout_dashboard_bottom(self):
        if not hasattr(self, "_dash_bottom_box"):
            return
        while self._dash_bottom_box.count():
            self._dash_bottom_box.takeAt(0)
        first, second = (
            (self.dash_alerts_frame, self.dash_best_frame)
            if getattr(self, "ui_alerts_top", True)
            else (self.dash_best_frame, self.dash_alerts_frame)
        )
        self._dash_bottom_box.addWidget(first)
        self._dash_bottom_box.addWidget(second)

    def build_dashboard(self, outer=None):
        container = outer or self._tab_widgets[0]
        outer_lay = QVBoxLayout(container)
        outer_lay.setContentsMargins(0, 0, 0, 0)
        scroll, _inner, tab = ui_theme.make_scroll_page("dashInner")
        outer_lay.addWidget(scroll)

        # v7.42: عنوان موحّد لكل الشاشات — شريط accent على اليمين + العنوان +
        # سطر إرشاد. والتاريخ بقى في نفس سطر الإرشاد تحت العنوان.
        _hdr, self.lbl_dash_date = ui_theme.page_header(
            "لوحة التحكم الرئيسية",
            "يومك في شاشة واحدة — ابدأ بالبيع أو تابع التنبيهات والوردية.",
        )
        tab.addWidget(_hdr)

        # KPI Cards — auto-fit grid: 4 per row on wide screens, fewer on narrow
        self.dash_cards = {}
        self._dash_cards_grid = ui_theme.ResponsiveGrid(min_item_width=250, spacing=10)
        defs = [
            ("sales", "مبيعات اليوم", self.pal["accent"], lambda: self.goto_tab(5) if self.is_admin else self.goto_pos()),
            ("profit", "صافي ربح اليوم", self.pal["success"], lambda: self.goto_tab(5)),
            ("cash", "نقدي اليوم", self.pal["info"], lambda: self.goto_tab(6)),
            ("invoices", "فواتير اليوم", self.pal["muted"], lambda: self.goto_tab(5) if self.is_admin else self.goto_pos()),
            ("low", "أصناف ناقصة", self.pal["warning"], lambda: self.goto_tab(2)),
            ("expiry", "تشغيلات قريبة الانتهاء (30 يوم)", self.pal["danger"], lambda: self.goto_tab(2)),
            ("critical", "طلبات حرجة (التنبؤ)", self.pal["danger"], lambda: self.goto_tab(8) if self.is_admin else self.goto_tab(2)),
            ("inv_value", "قيمة المخزون (سعر البيع)", self.pal["accent"], lambda: self.goto_tab(2)),
        ]
        for key, title, acc, cb in defs:
            card = ui_theme.StatCard(title, "—", "", acc, click_cb=cb)
            self._dash_cards_grid.addWidget(card)
            self.dash_cards[key] = card
        tab.addWidget(self._dash_cards_grid)
        self._apply_dash_cards_visibility()

        # v7.42: شريط «ابدأ من هنا» بعد الأرقام مباشرة — أهم إجراءين في اليوم
        # (بيع جديد + الوردية/الدرج) قبل التنبيهات والجداول، وبيعرض حالة
        # الوردية الحالية بدل ما الكاشير يدوّر عليها في تبويب تاني.
        acts_card = CardWidget()
        acts_outer = QVBoxLayout(acts_card)
        acts_outer.setContentsMargins(14, 10, 14, 10)
        acts_outer.setSpacing(6)
        self.lbl_dash_shift = CaptionLabel("")
        self.lbl_dash_shift.setWordWrap(True)
        acts_outer.addWidget(self.lbl_dash_shift)
        acts = ui_theme.FlowRow(spacing=8)
        acts.add(StrongBodyLabel("ابدأ من هنا:"))
        btn_pos = PrimaryPushButton("🛒 بيع جديد (F2)")
        btn_pos.clicked.connect(self.goto_pos)
        acts.add(btn_pos)
        btn_shift = PushButton("🕒 ورديتي / الدرج")
        btn_shift.clicked.connect(lambda: self.goto_tab(6))
        acts.add(btn_shift)
        if self.is_admin:
            btn_add = PushButton("➕ إضافة دواء")
            btn_add.clicked.connect(lambda: (self.goto_tab(2), self.drug_dialog()))
            acts.add(btn_add)
        btn_inv = PushButton("📦 المخزون")
        btn_inv.clicked.connect(lambda: self.goto_tab(2))
        acts.add(btn_inv)
        if self.is_admin:
            btn_ai = PushButton("🤖 التنبؤ الذكي")
            btn_ai.clicked.connect(lambda: self.goto_tab(8))
            acts.add(btn_ai)
            btn_bk = PushButton("💾 نسخة احتياطية")
            btn_bk.clicked.connect(self.do_backup)
            acts.add(btn_bk)
        btn_ref = PushButton("🔄 تحديث اللوحة")
        btn_ref.clicked.connect(self.refresh_dashboard)
        acts.add(btn_ref)
        acts_outer.addWidget(acts)
        tab.addWidget(acts_card)

        # Bottom stacked tables: Alerts + Best Sellers
        self._dash_bottom_box = QVBoxLayout()
        self._dash_bottom_box.setSpacing(10)
        tab.addLayout(self._dash_bottom_box)

        self.dash_alerts_frame = CardWidget()
        al_lay = QVBoxLayout(self.dash_alerts_frame)
        al_lay.setContentsMargins(14, 12, 14, 12)
        al_lay.addWidget(StrongBodyLabel("⚠️ تنبيهات تحتاج انتباهك — أولاً"))
        self.tree_dash_alerts = TableWidget()
        ui_theme.configure_table(self.tree_dash_alerts, ("النوع", "الصنف", "التفاصيل"), (150, 260, 400), stretch_cols=(2,), min_height=200)
        al_lay.addWidget(self.tree_dash_alerts)

        self.dash_best_frame = CardWidget()
        be_lay = QVBoxLayout(self.dash_best_frame)
        be_lay.setContentsMargins(14, 12, 14, 12)
        be_lay.addWidget(StrongBodyLabel("⚡ الأكثر مبيعاً اليوم"))
        self.tree_dash_best = TableWidget()
        ui_theme.configure_table(self.tree_dash_best, ("الصنف", "الكمية", "الإجمالي"), (320, 140, 180), stretch_cols=(0,), min_height=200)
        be_lay.addWidget(self.tree_dash_best)

        self._layout_dashboard_bottom()
        tab.addStretch(1)

    def refresh_dashboard(self):
        if not hasattr(self, "dash_cards"):
            return
        try:
            self.lbl_dash_date.setText(
                "اليوم: %s  •  اضغط على أي بطاقة للانتقال لتبويبها" % ar_date(date.today()))
            if hasattr(self, "lbl_dash_shift"):
                if getattr(self, "current_shift", None):
                    self.lbl_dash_shift.setText(
                        "ورديتك مفتوحة (#%d) — البيع جاهز على F2، والدرج بيتقفل من «ورديتي»."
                        % self.current_shift["id"])
                else:
                    self.lbl_dash_shift.setText(
                        "مفيش وردية مفتوحة — افتح وردية من «ورديتي» قبل أول بيع عشان الدرج يتحسب صح.")
            r = self.db.report_daily()
            low = self.db.low_stock(limit=8)
            low_count = self.db.low_stock_count()
            # v6.62: تنبيه الصلاحية على درجتين (3 و6 شهور) — عتبات لكل صيدلية
            # v7.41: اللوحة كانت بتبني dict لكل تشغيلة قريبة الانتهاء عشان
            # تستخدم منهم ٣ أعداد و١٤ صف. الأعداد بقت في SQL والعيّنات بـ LIMIT.
            _exp = self.db.expiry_dashboard()
            exp30 = _exp["expired_count"] + _exp["near_count"]
            # v7.12: اللوحة عايزة رقم واحد بس (إجمالي البيع)، مش صف لكل
            # صنف — على ١٠٠ ألف صنف الفرق ~٢٤٠ مللي في كل تحديث.
            # v7.31: نفس النداء بيدّي عدد الأصناف كمان — الرقم ده كان بيتحسب
            # من متغير `_rows` اتشال في v7.12، والاسم القديم فضل في السطر اللي
            # تحت، فكل تحديث للوحة كان بيرمي NameError في صمت.
            _it = self.db.inventory_totals()
            ts = _it["sell_total"]
            self._kick_dash_ai()
            crit_text = str(getattr(self, "_dash_crit_count", "…"))
            vals = {
                "sales": money(r["total"]),
                "profit": money(r["net_profit"]),
                "cash": money(r["cash"]),
                "invoices": str(r["count"]),
                "low": str(low_count),
                "expiry": str(exp30),
                "critical": crit_text,
                "inv_value": money(ts),
            }
            subs = {
                "sales": "كارت: %s  •  محفظة: %s  •  مدفوع مقدماً: %s  •  آجل: %s" % (
                    money(r["card"]), money(r.get("wallet", 0)),
                    money(r.get("prepaid", 0)), money(r["credit"])),
                "profit": "إجمالي الربح قبل المصروفات: %s  •  مصروفات اليوم: %s" % (money(r["profit"]), money(r["expenses"])),
                "cash": "رصيد أول المدة يظهر في الخزنة",
                "invoices": "فواتير مسجلة اليوم",
                "low": "أقل من الحد الأدنى — راجع المخزون",
                "expiry": "منتهية أو تنتهي خلال %d يوم  •  و%d أخرى خلال %d يوم" % (
                    _exp["near_days"], _exp["far_count"], _exp["far_days"]),
                "critical": "مخزون يكفي 3 أيام أو أقل",
                "inv_value": "عدد الأصناف: %d" % _it["items"],
            }
            for key, card in self.dash_cards.items():
                card.set_values(vals.get(key, "—"), subs.get(key, ""))

            # v7.41: البطاقة اسمها «الأكثر مبيعاً اليوم» لكن النداء كان من غير
            # تاريخ، فكان بيجمّع كل الفواتير من أول يوم (~٤٦٥ مللي على ١٢٠ ألف
            # فاتورة) في كل تحديث للوحة — والرقم المعروض كان إجمالي العمر كله.
            # بالتاريخ بيتقرأ من فهرس اليوم في أقل من مللي.
            best = self.db.report_best_sellers(date.today().isoformat())
            if not best:
                ui_theme.set_table_rows(self.tree_dash_best, [("لا توجد مبيعات بعد", "—", "أنشئ أول فاتورة من الكاشير")])
            else:
                ui_theme.set_table_rows(
                    self.tree_dash_best,
                    [(b["trade_en"], b["units"], money(b["total"])) for b in best],
                )

            p = ui_theme.palette(self.theme_name, self.ui_accent)
            al_rows = []
            al_styles = []
            for d in low[:8]:
                al_rows.append(("نقص مخزون", d["trade_en"], "المخزون %.1f علبة — الحد الأدنى %s" % (d.get("stock_boxes", 0), d["min_stock"])))
                al_styles.append((p["danger"], p["danger_bg"]))
            for b in _exp["expired"][:4]:
                al_rows.append(("منتهي", b["trade_en"], "تشغيلة %s انتهت %s — اعزلها" % (b["batch_no"], ar_date(b["expiry"]))))
                al_styles.append((p["danger"], p["danger_bg"]))
            for b in _exp["near"][:6]:
                al_rows.append(("قرب انتهاء", b["trade_en"], "تشغيلة %s تنتهي %s" % (b["batch_no"], ar_date(b["expiry"]))))
                al_styles.append((p["warning"], p["warning_bg"]))
            for b in _exp["far"][:4]:
                al_rows.append(("صلاحية", b["trade_en"], "تشغيلة %s تنتهي %s" % (b["batch_no"], ar_date(b["expiry"]))))
                al_styles.append((p["info"], p["info_bg"] if p.get("info_bg") else None))
            if not al_rows:
                al_rows.append(("", "لا توجد تنبيهات", "كل شيء تحت السيطرة"))
                al_styles.append((p["success"], p["success_bg"]))
            ui_theme.set_table_rows(self.tree_dash_alerts, al_rows, al_styles)
            self.update_topbar()
        except Exception as exc:
            # v7.31: ده كان `except Exception: pass`. NameError واحد هنا خلّى
            # كل كروت اللوحة «—» من غير أي أثر في error.log من v7.12 لحد v7.30.
            # بنسجّل التفاصيل مرة واحدة في الجلسة، وبنقول على الشاشة إن الأرقام
            # مش محدَّثة، والواجهة بتفضل شغالة.
            self._dash_refresh_failed(exc)

    def _dash_refresh_failed(self, exc):
        """v7.31: فشل تحديث اللوحة — يتسجل في error.log ويظهر على الشاشة."""
        code, sentence = "----", ""
        try:
            import errors as _errors
            code, sentence = _errors.friendly(exc, "refresh_dashboard")
        except Exception:
            pass
        if not getattr(self, "_dash_err_logged", False):
            self._dash_err_logged = True
            try:
                import errors as _errors
                _errors.log_exception(
                    exc, context="ui_tabs_core.refresh_dashboard", code=code)
            except Exception:
                pass
        try:
            self.lbl_dash_date.setText(
                "اليوم: %s  •  تعذّر تحديث الأرقام — التفاصيل في error.log  •  كود %s"
                % (ar_date(date.today()), code))
        except Exception:
            pass

    def _kick_dash_ai(self):
        if ai_forecast is None:
            self._dash_crit_count = 0
            return
        now = _t.monotonic()
        if getattr(self, "_dash_ai_running", False):
            return
        if now - getattr(self, "_dash_ai_last", 0.0) < 600:
            return
        self._dash_ai_running = True
        import cloud_sync
        db_path = self.db.path

        def work():
            db = DB(path=db_path, init=False)
            try:
                rl = ai_forecast.generate_reorder_list(db, horizon_days=30, lead_time_days=3, safety_days=2)
                return len([x for x in rl if x.get("urgency") == "حرجة"])
            finally:
                db.close()

        def done(result, error):
            def ui():
                self._dash_ai_running = False
                self._dash_ai_last = _t.monotonic()
                if error is None and result is not None:
                    self._dash_crit_count = result
                    card = self.dash_cards.get("critical")
                    if card:
                        card.set_values(str(result))
            self._ui_post(ui)

        cloud_sync.run_in_background(work, done)

    # =========================================================================
    # Shared Drug Table & POS Helpers
    # =========================================================================
    def drug_label(self, d):
        _sf = " ".join(x for x in (d.get("strength", ""), d.get("form", "")) if x)
        # v6.75: لو فيه حجز دليفري، الكاشير يشوف المتاح بعد الحجز جنب اللي على الرف
        if int(d.get("reserved_units") or 0) > 0:
            return "%s — %s (%s) • %s • المتاح: %.1f علبة (على الرف: %.1f • محجوز دليفري: %.1f)" % (
                d["trade_en"], d.get("trade_ar", ""), _sf, money(d["sell_price"]),
                d.get("stock_boxes", 0),
                d.get("on_hand_boxes", d.get("stock_boxes", 0)),
                (d.get("reserved_units") or 0) / max(1.0, units_per_box(d)),
            )
        return "%s — %s (%s) • %s • المخزون: %.1f علبة" % (
            d["trade_en"], d.get("trade_ar", ""), _sf, money(d["sell_price"]), d.get("stock_boxes", 0)
        )

    def make_drug_search_tree(self, min_height=220):
        return ui_theme.DrugSearchTableWidget(money, allowed_units, unit_price, min_height=min_height)

    def _line_disc_amount(self, drug, pack_level, qty, mode="auto", per_unit=None):
        try:
            q = float(qty or 0)
        except (TypeError, ValueError):
            return 0.0
        if q <= 0:
            return 0.0
        if mode == "manual" and per_unit is not None:
            return round(float(per_unit) * q + 1e-9, 2)
        return drug_default_line_discount(drug, unit_price(drug, pack_level), q)

    def refresh_pos_totals(self):
        if not hasattr(self, "lbl_subtotal"):
            return 0.0, 0.0
        sub = sum(
            unit_price(it["drug"], it["pack_level"]) * float(it["qty_display"]) - float(it.get("discount") or 0)
            for it in self.cart
            if not it.get("held")
        )
        disc = safe_float(self.e_discount.text()) if hasattr(self, "e_discount") else 0.0
        pct = safe_float(self.e_disc_pct.text()) if hasattr(self, "e_disc_pct") else 0.0
        extra = safe_float(self.e_extra_discount.text()) if hasattr(self, "e_extra_discount") else 0.0
        err = ""
        try:
            disc, pct, extra, pct_amount, total = self.db._sale_totals(sub, disc, pct, extra)
        except ValueError as e:
            err = str(e)
            pct_amount = 0.0
            total = round(max(0.0, sub - disc - extra), 2)
        total_disc = round(disc + pct_amount + extra, 2)
        self.lbl_subtotal.setText("المجموع الفرعي: %s" % money(sub))
        self.lbl_total.setText("الإجمالي: %s" % money(total))
        if hasattr(self, "lbl_disc"):
            if err:
                self.lbl_disc.setText("⚠️ " + err)
            elif total_disc:
                self.lbl_disc.setText("إجمالي الخصم: %s%s%s" % (
                    money(total_disc),
                    (" — النسبة %s%% = %s" % (("%g" % pct), money(pct_amount))) if pct else "",
                    (" — الإضافي %s" % money(extra)) if extra else "",
                ))
            else:
                self.lbl_disc.setText("")
        if hasattr(self, "lbl_change"):
            paid_txt = self.e_paid.text().strip() if hasattr(self, "e_paid") else ""
            if paid_txt:
                change = safe_float(paid_txt, 0.0) - total
                self.lbl_change.setText(
                    "الباقي للعميل: %s" % money(change)
                    if change >= 0
                    else "⚠️ المدفوع أقل من الإجمالي بـ %s" % money(-change)
                )
            else:
                self.lbl_change.setText("الباقي للعميل: —")
        return sub, total

    def cart_tree_refresh(self):
        if not hasattr(self, "tree_cart"):
            return
        p = ui_theme.palette(self.theme_name, self.ui_accent)
        rows = []
        styles = []
        for it in self.cart:
            d = it["drug"]
            up = unit_price(d, it["pack_level"])
            held = bool(it.get("held"))
            _ld = float(it.get("discount") or 0)
            rows.append((
                ("⏳ محذوف مؤقتاً — " + d["trade_en"]) if held else d["trade_en"],
                it["qty_display"],
                ui_theme.price_cell(up),
                ui_theme.price_cell(up * float(it["qty_display"]) - _ld),
                "%.1f" % d.get("stock_boxes", 0),
                unit_label(d, it["pack_level"]),
                ui_theme.price_cell(_ld),
                d.get("trade_ar", ""),
            ))
            styles.append((p["muted"], p["row_alt"]) if held else None)
        ui_theme.set_table_rows(self.tree_cart, rows, styles)
        self.refresh_pos_totals()

    # =========================================================================
    # POS (Tab 1)
    # =========================================================================
    def build_pos(self, outer=None):
        container = outer or self._tab_widgets[1]
        outer_lay = QVBoxLayout(container)
        outer_lay.setContentsMargins(0, 0, 0, 0)
        scroll, _inner, tab = ui_theme.make_scroll_page("posInner")
        outer_lay.addWidget(scroll)

        _hdr, _ = ui_theme.page_header(
            "الكاشير — بيع سريع",
            "امسح الباركود ثم Enter — F9 لإتمام البيع وF1 للاختصارات.",
        )
        tab.addWidget(_hdr)

        # Top barcode & search bar
        top_card = CardWidget()
        top = QHBoxLayout(top_card)
        top.setContentsMargins(12, 10, 12, 10)
        top.setSpacing(8)
        top.addWidget(StrongBodyLabel("باركود:"))
        self.e_barcode = LineEdit()
        self.e_barcode.setPlaceholderText("امسح الباركود ثم اضغط Enter")
        self.e_barcode.setMinimumWidth(150)
        # v7.07: الباركود مش محتاج خانة بعرض الشاشة كلها. سقف 360px خلّى زر
        # «إضافة بالباركود» جنب الخانة بدل ما يروح آخر الشاشة بعيد عن عينه.
        self.e_barcode.setMaximumWidth(360)
        self.e_barcode.setFont(ui_theme.qfont(13))
        self.e_barcode.returnPressed.connect(self.pos_scan)
        top.addWidget(self.e_barcode)

        btn_scan = PrimaryPushButton("إضافة بالباركود")
        btn_scan.clicked.connect(self.pos_scan)
        top.addWidget(btn_scan)
        # v7.33: المرتجع من نفس شاشة الكاشير. الكاشير مش شايف تبويب
        # التقارير (مخفي عنه)، فالزرار اللي كان هناك مكنش بيوصله أصلاً.
        btn_ret = PushButton("مرتجع بيع")
        try:
            btn_ret.setStyleSheet("color: %s; font-weight: bold;" % self.pal["danger"])
        except Exception:
            pass
        btn_ret.clicked.connect(self.return_sale_dialog)
        top.addWidget(btn_ret)
        top.addStretch(1)

        tab.addWidget(top_card)

        # Split middle area: search results + cart. A splitter so it can flip
        # to a stacked column on narrow windows (see _adapt_page_layout).
        self._pos_split = QSplitter(Qt.Horizontal)
        self._pos_split.setChildrenCollapsible(False)
        self._pos_split.setHandleWidth(8)
        mid = self._pos_split

        # Left side in code -> right in RTL (Search results + unit picker)
        left_card = CardWidget()
        left = QVBoxLayout(left_card)
        left.setContentsMargins(12, 12, 12, 12)
        left.setSpacing(8)
        # v6.55: خانة البحث فوق النتائج مباشرة (كانت في آخر صف الباركود)،
        # والتركيز الأول بيفضل على الباركود لأن الكاشير بيمسح بالباركود.
        search_row = QHBoxLayout()
        search_row.setSpacing(8)
        # v7.07: شيلنا اللافتة اللي كانت بتتقطع سطرين («بحث بالاسم / المادة
        # الفعالة:») — نفس الكلام بقى في placeholder الخانة، والخانة واخدة
        # عرض الصف كله فالكاشير بيشوف اللي بيكتبه من أول حرف.
        self.e_search = SearchLineEdit()
        self.e_search.setPlaceholderText("اكتب اسم الصنف أو المادة الفعالة...")
        self.e_search.setAccessibleName("بحث بالاسم أو المادة الفعالة")
        self.e_search.setMinimumWidth(150)
        self.e_search.textChanged.connect(lambda _t: self._debounce("pos_search", 120, self.pos_search_refresh))
        self.e_search.returnPressed.connect(self.pos_search_enter)
        search_row.addWidget(self.e_search, 1)
        btn_s = PushButton("بحث")
        btn_s.clicked.connect(self.pos_search_refresh)
        search_row.addWidget(btn_s)
        left.addLayout(search_row)

        # v7.07: «اضغط مرتين» مكتوبة مرة واحدة في سطر الاختصارات فوق، فالعنوان
        # هنا قصير. والجدول بقى أطول (150px ≈ 4 صفوف) بدل 110 (صفين).
        left.addWidget(StrongBodyLabel("نتائج البحث:"))
        self.list_search = self.make_drug_search_tree(min_height=150)
        self.list_search.drugActivated.connect(lambda _d: self.pos_add_selected())
        try:
            self.list_search.itemSelectionChanged.connect(self._pos_units_from_selection)
        except Exception:
            pass
        left.addWidget(self.list_search, 1)

        unit_row = QHBoxLayout()
        unit_row.setSpacing(8)
        btn_add_sel = PrimaryPushButton("➕ إضافة المحدد للفاتورة")
        btn_add_sel.clicked.connect(self.pos_add_selected)
        unit_row.addWidget(btn_add_sel)
        unit_row.addSpacing(8)
        unit_row.addWidget(StrongBodyLabel("وحدة البيع:"))
        self._pos_unit = "box"
        self._pos_unit_keys = ["box", "strip", "pill"]
        self.cb_pos_unit = ComboBox()
        self.cb_pos_unit.setMinimumWidth(190)
        self.cb_pos_unit.currentIndexChanged.connect(self._pos_unit_changed)
        unit_row.addWidget(self.cb_pos_unit)
        self._fill_pos_units(None)
        unit_row.addWidget(StrongBodyLabel("الكمية:"))
        self.e_qty = LineEdit()
        self.e_qty.setText("1")
        self.e_qty.setFixedWidth(70)
        unit_row.addWidget(self.e_qty)
        unit_row.addStretch(1)
        left.addLayout(unit_row)

        self.lbl_alt = CaptionLabel("بدائل بنفس المادة الفعالة تظهر هنا عند اختيار دواء.")
        self.lbl_alt.setWordWrap(True)
        # v7.07: السطر ده مكانه مش محجوز على الفاضي — بيظهر أول ما يبقى فيه
        # كلام (بعد اختيار دواء)، والمساحة اللي كان واخدها راحت لجدول النتائج.
        self.lbl_alt.setVisible(False)
        left.addWidget(self.lbl_alt)
        mid.addWidget(left_card)

        # Cart card
        right_card = CardWidget()
        right = QVBoxLayout(right_card)
        right.setContentsMargins(12, 12, 12, 12)
        right.setSpacing(8)
        right.addWidget(StrongBodyLabel("فاتورة البيع الحالية:"))
        self.tree_cart = TableWidget()
        ui_theme.configure_table(
            self.tree_cart,
            # v6.51: الأعمدة اللي الكاشير لازم يشوفها (الكمية، سعر الوحدة،
            # الإجمالي) بقت جنب اسم الدواء، فلو المساحة ضاقت بيتقصّ من
            # الأعمدة الأقل أهمية (عربي، خصم السطر) مش من الأرقام.
            ("الصنف", "الكمية", "سعر الوحدة (ج.م)", "الإجمالي (ج.م)",
             "المخزون", "الوحدة", "خصم السطر (ج.م)", "عربي"),
            (150, 60, ui_theme.price_column_width(), ui_theme.price_column_width(),
             70, 65, ui_theme.price_column_width(), 95),
            stretch_cols=(0,),
            # v6.52: بالترتيب ده: عربي، خصم السطر، المخزون، الوحدة
            drop_cols=(7, 6, 4, 5),
            min_height=96,
        )
        right.addWidget(self.tree_cart, 1)

        # v6.50: شبكة 3×2 مقصودة بدل ما الأزرار الستة تتكسر لوحدها على
        # سطرين لما المساحة تضيق (استدعاء كان بينزل لوحده).
        cbtns = QGridLayout()
        cbtns.setSpacing(6)
        for i, (text, fn, p_color) in enumerate([
            ("خصم السطر", self.pos_line_discount_dialog, None),
            ("حذف", self.pos_remove_line, self.pal["danger"]),
            ("استرجاع", self.pos_restore_line, self.pal["success"]),
            ("مسح الفاتورة", self.pos_clear_cart, self.pal["warning"]),
            ("تعليق", self.pos_hold, None),
            ("استدعاء", self.pos_recall, None),
        ]):
            b = PushButton(text)
            if p_color:
                b.setStyleSheet(f"color: {p_color}; font-weight: bold;")
            b.clicked.connect(fn)
            cbtns.addWidget(b, i // 3, i % 3)
        right.addLayout(cbtns)
        mid.addWidget(right_card)
        # v6.38: the results table needs the room (it had ~690px for 8 columns,
        # so the drug name and the price columns were cut). Search pane gets
        # 3 shares, the cart 2, and both stay draggable.
        mid.setStretchFactor(0, 5)
        mid.setStretchFactor(1, 3)
        mid.setSizes([800, 480])
        # v6.50: الـsplitter ميحجزش ارتفاع أكبر من المتاح، فآخر سطر في الصفحة
        # مايتقصّش نصه عند 1366×768؛ الجداول تتقلّص وتتمرّر من جوه.
        self._pos_split.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Ignored)
        self._pos_split.setMinimumHeight(220)
        tab.addWidget(self._pos_split, 1)

        # Bottom Totals & Checkout Card
        self.pos_panel = CardWidget()
        panel = QVBoxLayout(self.pos_panel)
        panel.setContentsMargins(16, 12, 16, 12)
        panel.setSpacing(10)

        row1 = QHBoxLayout()
        row1.setSpacing(10)
        row1.addWidget(StrongBodyLabel("العميل:"))
        self.cb_customer = ComboBox()
        self.cb_customer.setMinimumWidth(140)
        self._refresh_customer_combo()
        row1.addWidget(self.cb_customer)

        row1.addWidget(StrongBodyLabel("المدفوع:"))
        self.e_paid = LineEdit()
        self.e_paid.setPlaceholderText("اتركه فارغاً")
        self.e_paid.setFixedWidth(120)
        self.e_paid.textChanged.connect(lambda _t: self.refresh_pos_totals())
        row1.addWidget(self.e_paid)
        row1.addStretch(1)
        panel.addLayout(row1)

        # v6.49: طريقة الدفع على سطر لوحدها. كانت محشورة في سطر العميل
        # فالنص كان بيتقص ("فلة إلكترونية" بدل "محفظة إلكترونية").
        row_pay = QHBoxLayout()
        row_pay.setSpacing(12)
        row_pay.addWidget(StrongBodyLabel("طريقة الدفع:"))
        self._pos_pay = "cash"
        self._pos_pay_group = QButtonGroup(self)
        for val, lbl_txt in (("cash", "نقدي"), ("card", "فيزا / كارت"),
                             ("wallet", "محفظة إلكترونية"), ("credit", "آجل (عميل)")):
            rb = QRadioButton(lbl_txt)
            # v6.49: الراديو كان بيقص أول الكلمة ("فلة إلكترونية" بدل
            # "محفظة إلكترونية") لأن مقاس الخط وقت البناء غير اللي بيترسم
            # بيه بعد ما الثيم يحط الخط. بنثبّت الخط الأول وبعدين نحسب العرض.
            rb.setFont(ui_theme.qfont(10))
            rb.setMinimumWidth(rb.fontMetrics().horizontalAdvance(lbl_txt) + 56)
            if val == "cash":
                rb.setChecked(True)
            rb.toggled.connect(lambda checked, v=val: self._set_pos_pay(v) if checked else None)
            self._pos_pay_group.addButton(rb)
            row_pay.addWidget(rb)
        row_pay.addStretch(1)
        panel.addLayout(row_pay)

        # v6.41: invoice discount by percent, by amount, and a separate
        # extra discount — three independent fields, one total.
        row_disc = QHBoxLayout()
        row_disc.setSpacing(10)
        row_disc.addWidget(StrongBodyLabel("خصم الفاتورة:"))
        row_disc.addWidget(BodyLabel("نسبة %"))
        self.e_disc_pct = LineEdit()
        self.e_disc_pct.setText("0")
        self.e_disc_pct.setFixedWidth(70)
        self.e_disc_pct.textChanged.connect(lambda _t: self.refresh_pos_totals())
        row_disc.addWidget(self.e_disc_pct)
        row_disc.addWidget(BodyLabel("أو مبلغ (ج.م)"))
        self.e_discount = LineEdit()
        self.e_discount.setText("0")
        self.e_discount.setFixedWidth(90)
        self.e_discount.textChanged.connect(lambda _t: self.refresh_pos_totals())
        row_disc.addWidget(self.e_discount)
        row_disc.addWidget(BodyLabel("خصم إضافي (ج.م)"))
        self.e_extra_discount = LineEdit()
        self.e_extra_discount.setText("0")
        self.e_extra_discount.setFixedWidth(90)
        self.e_extra_discount.textChanged.connect(lambda _t: self.refresh_pos_totals())
        row_disc.addWidget(self.e_extra_discount)
        self.lbl_disc = CaptionLabel("")
        row_disc.addWidget(self.lbl_disc)
        row_disc.addStretch(1)
        panel.addLayout(row_disc)

        row2 = QHBoxLayout()
        row2.setSpacing(16)
        self.lbl_subtotal = BodyLabel("المجموع الفرعي: 0.00 ج.م")
        self.lbl_total = QLabel("الإجمالي: 0.00 ج.م")
        self.lbl_total.setFont(ui_theme.qfont(20, bold=True))
        self.lbl_total.setStyleSheet(f"color: {self.pal['success']}; background: transparent;")
        self.lbl_change = QLabel("الباقي للعميل: —")
        self.lbl_change.setFont(ui_theme.qfont(13, bold=True))
        # v6.56: نص عادي — الأزرق اتشال من كل النصوص بقرار المستخدم (09:26)
        self.lbl_change.setStyleSheet(f"color: {self.pal['text']}; background: transparent;")

        row2.addWidget(self.lbl_total)
        row2.addWidget(self.lbl_subtotal)
        row2.addWidget(self.lbl_change)
        row2.addStretch(1)

        btn_complete = PrimaryPushButton("✅ إتمام البيع (F9)")
        btn_complete.setMinimumHeight(40)
        btn_complete.setMinimumWidth(150)
        btn_complete.clicked.connect(self.pos_complete_sale)
        row2.addWidget(btn_complete)

        btn_rec = PushButton("🧾 عرض الإيصال")
        btn_rec.setMinimumHeight(40)
        btn_rec.clicked.connect(self.pos_show_receipt)
        row2.addWidget(btn_rec)
        panel.addLayout(row2)
        # v6.49: الإجمالي وإتمام البيع مثبّتين تحت الشاشة، مش جوه الصفحة
        # اللي بتتسكرول، فمايغيبوش أبداً على شاشة 1366×768.
        outer_lay.addWidget(self.pos_panel, 0)

        self.pos_search_refresh()
        self.e_barcode.setFocus()

    def _set_pos_unit(self, val):
        self._pos_unit = val

    # ---------- sale units with their own price (v6.42) ----------
    def _pos_units_from_selection(self):
        """Keep the POS unit list in step with the drug the cashier picked,
        so a drug's own units (large / middle / small) show up with their
        own prices before the line is added."""
        drug = None
        try:
            drug = self.list_search.selected_drug()
        except Exception:
            drug = None
        self._fill_pos_units(drug)

    def _fill_pos_units(self, drug):
        """A drug with no units of its own gets exactly the old
        box / strip / pill list, so nothing changes for it."""
        keys = ["box", "strip", "pill"]
        if drug:
            allowed = allowed_units(drug)
            keys = [k for k in ("box", "strip", "pill") if k in allowed]
            keys += [k for k in allowed if str(k).startswith("u:")]
        if not keys:
            keys = ["box"]
        keep = getattr(self, "_pos_unit", "box")
        idx = keys.index(keep) if keep in keys else 0
        self._pos_unit_keys = keys
        self.cb_pos_unit.blockSignals(True)
        self.cb_pos_unit.clear()
        for k in keys:
            label = unit_label(drug, k) if drug else {
                "box": "علبة", "strip": "شريط", "pill": "حبة"}.get(k, k)
            extra = ""
            if drug:
                try:
                    extra = " — %s" % money(unit_price(drug, k))
                except Exception:
                    extra = ""
            self.cb_pos_unit.addItem("%s%s" % (label, extra), userData=k)
        self.cb_pos_unit.setCurrentIndex(idx)
        self._pos_unit = keys[idx]
        self.cb_pos_unit.blockSignals(False)

    def _pos_unit_changed(self, _idx):
        k = self.cb_pos_unit.currentData()
        if k:
            self._pos_unit = k

    def _set_pos_pay(self, val):
        self._pos_pay = val

    def _refresh_customer_combo(self):
        if not hasattr(self, "cb_customer"):
            return
        cur = self.cb_customer.currentText() if self.cb_customer.count() else "عميل نقدي"
        items = ["عميل نقدي"] + [c["name"] for c in self.db.customers()]
        self.cb_customer.clear()
        self.cb_customer.addItems(items)
        idx = self.cb_customer.findText(cur)
        self.cb_customer.setCurrentIndex(idx if idx >= 0 else 0)

    def _f9_complete_sale(self):
        if self._current_tab_index() != 1:
            return
        self.pos_complete_sale()

    def pos_search_refresh(self):
        if not hasattr(self, "list_search"):
            return
        q = self.e_search.text() if hasattr(self, "e_search") else ""
        self.search_results = self.db.search_drugs(q, limit=60)
        self.list_search.fill(self.search_results, empty_message="لا توجد نتائج مطابقة.")

    def pos_scan(self):
        code = self.e_barcode.text().strip()
        if not code:
            return
        drug, pack = self.db.lookup_barcode(code)
        self.e_barcode.clear()
        if not drug:
            self.unknown_barcode_dialog(code)
            return
        self.pos_add_drug(drug, pack or "box", 1)
        self.e_barcode.setFocus()

    def pos_search_enter(self):
        """v6.50: Enter في خانة البحث يضيف النتيجة المحددة (أو أول نتيجة)
        على طول ويرجّع التركيز للباركود، بدل ما يعيد البحث بس."""
        results = getattr(self.list_search, "_results", None) or []
        if not results:
            self.pos_search_refresh()
            results = getattr(self.list_search, "_results", None) or []
            if not results:
                return
        self.pos_add_selected(self.list_search.selected_drug() or results[0])

    def pos_add_selected(self, drug=None):
        drug = drug or self.list_search.selected_drug()
        if not drug:
            messagebox.showinfo("تنبيه", "اختر صنفاً من نتائج البحث أولاً", parent=self)
            return
        self.pos_add_drug(drug, self._pos_unit, safe_int(self.e_qty.text(), 1))
        self.e_barcode.setFocus()
        alts = self.db.alternatives(drug)
        if alts:
            txt = "بدائل بنفس المادة الفعالة (%s): " % drug["scientific"]
            txt += " | ".join("%s %s" % (a["trade_en"], money(a["sell_price"])) for a in alts[:5])
            self.lbl_alt.setText(txt)
        else:
            self.lbl_alt.setText("لا توجد بدائل مسجلة بنفس المادة الفعالة.")
        self.lbl_alt.setVisible(True)

    def pos_add_drug(self, drug, pack_level, qty):
        if pack_level not in allowed_units(drug):
            messagebox.showwarning(
                "وحدة غير متاحة",
                "الوحدة المختارة غير متاحة للشكل الصيدلاني: %s" % (drug.get("form") or "غير محدد"),
                parent=self,
            )
            return
        if qty is None or float(qty) <= 0:
            messagebox.showwarning("كمية غير صالحة", "الكمية يجب أن تكون أكبر من صفر", parent=self)
            return
        if pack_level in ("box", "strip") and float(qty) != int(float(qty)):
            messagebox.showwarning("كمية غير صالحة", "كمية العلبة / الشريط يجب أن تكون عدداً صحيحاً", parent=self)
            return
        need_units = units_for_qty(drug, pack_level, qty)
        # v6.77: مفيش استعلام على خيط الواجهة في كل إضافة — الأرقام اللي
        # جاية مع نتيجة البحث كفاية، والقراءة من الداتابيز بتحصل بس لما
        # تكون الكمية فعلاً مش كفاية (الحالة النادرة).
        avail = int(drug.get("stock_units", 0))
        on_hand = int(drug.get("stock_units_on_hand", avail))
        if avail < need_units:
            fresh = self.db.get_drug(drug["id"]) or drug
            avail = int(fresh.get("stock_units", 0))
            on_hand = int(fresh.get("stock_units_on_hand", avail))
            # v6.75: البيع ممنوع؟ لأ — تحذير واضح باسم الطلبية المحجوزة، والقرار للكاشير
            if on_hand >= need_units and int(fresh.get("reserved_units") or 0) > 0:
                import delivery as _dlv
                res = _dlv.reservation_orders(self.db, drug["id"])
                who = "، ".join("%s (%.0f وحدة)" % (r.get("order_no") or r.get("order_id"),
                                                    r.get("qty_units") or 0)
                               for r in res[:3]) or "طلبية دليفري"
                if not messagebox.askyesno(
                        "محجوز لطلبية دليفري",
                        "المتاح من %s: %.1f — المطلوب: %.1f\n"
                        "الفرق محجوز لطلبية دليفري: %s\n\n"
                        "تبيعها برغم الحجز؟ الحجز هيتفك والكمية تتحسب من الطلبية."
                        % (drug["trade_en"], avail / max(1.0, units_per_box(fresh)),
                           need_units / max(1.0, units_per_box(fresh)), who),
                        parent=self):
                    return
                drug = fresh
            else:
                messagebox.showwarning("مخزون غير كافٍ", "المخزون المتاح من %s غير كافٍ لهذه الكمية." % drug["trade_en"], parent=self)
                return
        for it in self.cart:
            if it["drug"]["id"] == drug["id"] and it["pack_level"] == pack_level:
                it["held"] = False
                it["qty_display"] = float(it["qty_display"]) + float(qty)
                if it.get("disc_mode", "auto") == "auto":
                    it["discount"] = self._line_disc_amount(drug, pack_level, it["qty_display"], "auto")
                else:
                    it["discount"] = self._line_disc_amount(drug, pack_level, it["qty_display"], "manual", it.get("disc_per_unit"))
                break
        else:
            self.cart.append({
                "drug": drug,
                "pack_level": pack_level,
                "qty_display": float(qty),
                "held": False,
                "disc_mode": "auto",
                "discount": self._line_disc_amount(drug, pack_level, qty, "auto"),
            })
        self.cart_tree_refresh()
        try:
            self.e_qty.setText("1")
        except Exception:
            pass

    def pos_remove_line(self):
        idx = ui_theme.selected_row_index(self.tree_cart)
        if idx is None:
            messagebox.showinfo("تنبيه", "اختر سطراً من الفاتورة أولاً", parent=self)
            return
        it = self.cart[idx]
        if it.get("held"):
            messagebox.showinfo("تنبيه", "هذا السطر محذوف مؤقتاً بالفعل — استرجعه بزر «↩ استرجاع» أو أكمل البيع لاعتماد الحذف", parent=self)
            return
        it["held"] = True
        it["held_qty"] = float(it["qty_display"])
        self.cart_tree_refresh()

    def pos_restore_line(self):
        idx = ui_theme.selected_row_index(self.tree_cart)
        if idx is None:
            messagebox.showinfo("تنبيه", "اختر سطراً محذوفاً مؤقتاً من الفاتورة أولاً", parent=self)
            return
        it = self.cart[idx]
        if not it.get("held"):
            messagebox.showinfo("تنبيه", "هذا السطر ليس محذوفاً مؤقتاً", parent=self)
            return
        it["held"] = False
        self.cart_tree_refresh()

    def pos_line_discount_dialog(self):
        idx = ui_theme.selected_row_index(self.tree_cart)
        if idx is None:
            messagebox.showinfo("تنبيه", "اختر سطراً من الفاتورة أولاً", parent=self)
            return
        it = self.cart[idx]
        if it.get("held"):
            messagebox.showinfo("تنبيه", "هذا السطر محذوف مؤقتاً — استرجعه أولاً", parent=self)
            return
        d = it["drug"]
        up = unit_price(d, it["pack_level"])

        win = QDialog(self)
        win.setWindowTitle("خصم السطر — %s" % d["trade_en"])
        win.setLayoutDirection(Qt.RightToLeft)
        win.setStyleSheet(ui_theme.window_qss())
        lay = QVBoxLayout(win)
        lay.setContentsMargins(18, 16, 18, 16)
        lay.setSpacing(8)

        lbl = StrongBodyLabel("%s — %s — سعر الوحدة: %s" % (d["trade_en"], unit_label(d, it["pack_level"]), money(up)))
        lbl.setWordWrap(True)
        lay.addWidget(lbl)
        lay.addWidget(CaptionLabel("خصم الدواء الافتراضي: %s" % (discount_label(d) or "بدون خصم")))
        lay.addWidget(BodyLabel("نوع الخصم لهذا السطر:"))

        state = {"kind": "none"}
        grp = QButtonGroup(win)
        for val, text in (("none", "بدون خصم"), ("percent", "نسبة % من سعر السطر"), ("amount", "مبلغ ثابت (ج.م) لكل وحدة")):
            rb = QRadioButton(text)
            if val == "none":
                rb.setChecked(True)
            rb.toggled.connect(lambda chk, v=val: state.__setitem__("kind", v) if chk else None)
            grp.addButton(rb)
            lay.addWidget(rb)

        lay.addWidget(CaptionLabel("القيمة:"))
        e_val = LineEdit()
        e_val.setText("0")
        lay.addWidget(e_val)

        def apply_disc():
            kind = state["kind"]
            try:
                val = float(e_val.text() or 0)
            except ValueError:
                messagebox.showerror("خطأ", "قيمة الخصم غير صالحة", parent=win)
                return
            if kind == "none" or val <= 0:
                it["discount"] = 0.0
                it["disc_mode"] = "manual"
                it["disc_per_unit"] = 0.0
            elif kind == "percent":
                if val > 100:
                    messagebox.showerror("خطأ", "نسبة الخصم يجب أن تكون بين 0 و 100%", parent=win)
                    return
                it["disc_per_unit"] = round(up * val / 100.0 + 1e-9, 2)
                it["discount"] = self._line_disc_amount(d, it["pack_level"], it["qty_display"], "manual", it["disc_per_unit"])
                it["disc_mode"] = "manual"
            else:
                if val >= up:
                    messagebox.showerror("خطأ", "المبلغ الثابت يجب أن يكون أقل من سعر الوحدة", parent=win)
                    return
                it["disc_per_unit"] = val
                it["discount"] = self._line_disc_amount(d, it["pack_level"], it["qty_display"], "manual", val)
                it["disc_mode"] = "manual"
            win.accept()
            self.cart_tree_refresh()

        btn = PrimaryPushButton("✅ تطبيق خصم السطر")
        btn.clicked.connect(apply_disc)
        lay.addWidget(btn)
        ui_theme.fit_dialog_widget(win, 430, 330)
        win.exec()

    def pos_clear_cart(self):
        if not self.cart:
            messagebox.showinfo("تنبيه", "الفاتورة فارغة أصلاً", parent=self)
            return
        if not messagebox.askyesno("مسح الفاتورة", "هل تريد مسح كل أصناف الفاتورة الحالية؟", parent=self):
            return
        self.cart = []
        self.cart_tree_refresh()

    def pos_hold(self):
        if not self.cart:
            messagebox.showinfo("تنبيه", "الفاتورة فارغة — لا يوجد ما يتم تعليقه", parent=self)
            return
        self.held.append([dict(it) for it in self.cart])
        self.cart = []
        self.cart_tree_refresh()
        messagebox.showinfo("تم", "تم تعليق الفاتورة. عدد الفواتير المعلقة: %d" % len(self.held), parent=self)

    def pos_recall(self):
        if not self.held:
            messagebox.showinfo("تنبيه", "لا توجد فواتير معلقة", parent=self)
            return
        fresh = []
        for it in self.held.pop(0):
            try:
                d = self.db.get_drug(it["drug"]["id"])
            except Exception:
                d = None
            fresh.append({
                "drug": d or it["drug"],
                "pack_level": it["pack_level"],
                "qty_display": it["qty_display"],
                "held": bool(it.get("held")),
                "disc_mode": it.get("disc_mode", "auto"),
                "discount": float(it.get("discount") or 0),
                "disc_per_unit": it.get("disc_per_unit"),
            })
        self.cart = fresh
        self.cart_tree_refresh()

    def _customer_id(self):
        name = self.cb_customer.currentText().strip() if hasattr(self, "cb_customer") else ""
        if not name or name == "عميل نقدي":
            return None
        for c in self.db.customers():
            if c["name"] == name:
                return c["id"]
        return None

    def pos_complete_sale(self):
        active_cart = [it for it in self.cart if not it.get("held")]
        if not active_cart:
            if self.cart:
                messagebox.showinfo("تنبيه", "كل أصناف الفاتورة محذوفة مؤقتاً — استرجع ما تريده بزر «↩ استرجاع» أو أضف صنفاً جديداً", parent=self)
            else:
                messagebox.showinfo("تنبيه", "الفاتورة فارغة", parent=self)
            return
        _, total = self.refresh_pos_totals()
        pay = self._pos_pay
        cust_id = self._customer_id()
        try:
            disc = strict_float(self.e_discount.text(), "الخصم")
            disc = disc if disc is not None else 0.0
            pct = strict_float(self.e_disc_pct.text(), "نسبة الخصم") if hasattr(self, "e_disc_pct") else 0.0
            pct = pct if pct is not None else 0.0
            extra = strict_float(self.e_extra_discount.text(), "الخصم الإضافي") if hasattr(self, "e_extra_discount") else 0.0
            extra = extra if extra is not None else 0.0
            paid_txt = self.e_paid.text().strip()
            paid_entered = strict_float(paid_txt, "المبلغ المدفوع") if paid_txt else None
        except ValueError as e:
            messagebox.showerror("خطأ", str(e), parent=self)
            return
        if pay == "credit":
            if not cust_id:
                messagebox.showerror("خطأ", "البيع الآجل يحتاج عميل مسجل — اختر عميل من القائمة أو أضفه من تبويب العملاء", parent=self)
                return
            paid = paid_entered if paid_entered is not None else 0.0
            cust = [c for c in self.db.customers() if c["id"] == cust_id][0]
            if float(cust["credit_limit"] or 0) > 0 and float(cust["balance"]) + (total - paid) > float(cust["credit_limit"]):
                messagebox.showerror("خطأ", "العميل وصل لحد الائتمان المسموح", parent=self)
                return
        else:
            paid = paid_entered if paid_entered is not None else total
            if pay == "cash" and paid < total:
                messagebox.showerror("خطأ", "المبلغ المدفوع أقل من الإجمالي", parent=self)
                return
        try:
            sale_id, inv, total2, change = self.db.create_sale(
                self.username, active_cart, discount=disc,
                payment_method=pay, customer_id=cust_id, paid=paid,
                shift_id=self.current_shift["id"] if self.current_shift else None,
                discount_pct=pct, extra_discount=extra,
            )
        except sqlite3.OperationalError:
            messagebox.showerror(
                "قاعدة البيانات مشغولة",
                "قاعدة البيانات مشغولة لحظياً (ربما الهاتف يحفظ فاتورة الآن) — أعد المحاولة بعد ثانية",
                parent=self,
            )
            return
        except ValueError as e:
            messagebox.showerror("خطأ", str(e), parent=self)
            return
        try:
            # v6.75: لو اتباع مخزون محجوز، الحجز بيتقصّر على اللي فاضل فعلاً
            import delivery as _dlv
            for _it in active_cart:
                _dlv.reconcile_reservations(self.db, _it["drug"]["id"], self.username)
        except Exception:
            pass
        msg = "تم البيع ✅\nفاتورة: %s\nالإجمالي: %s" % (inv, money(total2))
        if pay == "cash" and change:
            msg += "\nالباقي للعميل: %s" % money(change)
        messagebox.showinfo("تم البيع", msg, parent=self)
        self.show_banner("✅ " + msg.replace("\n", "  •  "), "success")
        self.last_receipt = (inv, list(active_cart), total2, change, pay,
                             (disc, pct, extra, self.db._sale_totals(
                                 sum(unit_price(it["drug"], it["pack_level"]) * float(it["qty_display"])
                                     - float(it.get("discount") or 0) for it in active_cart),
                                 disc, pct, extra)[3]))
        self.cart = []
        self.e_discount.setText("0")
        if hasattr(self, "e_disc_pct"):
            self.e_disc_pct.setText("0")
        if hasattr(self, "e_extra_discount"):
            self.e_extra_discount.setText("0")
        self.e_paid.clear()
        self.cb_customer.setCurrentIndex(0)
        self.cart_tree_refresh()
        self.pos_search_refresh()
        self.e_barcode.setFocus()

    def pos_show_receipt(self):
        if not getattr(self, "last_receipt", None):
            messagebox.showinfo("تنبيه", "لا يوجد إيصال بعد — أتمم بيع أولاً", parent=self)
            return
        inv, cart, total, change, pay = self.last_receipt[:5]
        _disc_info = self.last_receipt[5] if len(self.last_receipt) > 5 else None
        _pharmacy_name = self.db.get_setting("pharmacy_name", "صيدلية المؤسسة") or "صيدلية المؤسسة"
        lines = [_pharmacy_name, "فاتورة: %s" % inv, "-" * 34]
        for it in cart:
            up = unit_price(it["drug"], it["pack_level"])
            lines.append("%s x%s %s @ %s = %s" % (it["drug"]["trade_en"], it["qty_display"],
                                                  unit_label(it["drug"], it["pack_level"]),
                                                  money(up), money(up * float(it["qty_display"]))))
            _dv = (it["drug"].get("dosage_value") or "").strip()
            if _dv:
                lines.append("   الجرعة: %s" % _dv)
        lines.append("-" * 34)
        if _disc_info:
            _d, _p, _x, _pa = _disc_info
            if _p:
                lines.append("خصم الفاتورة: %s%% = %s" % (("%g" % _p), money(_pa)))
            if _d:
                lines.append("خصم الفاتورة (مبلغ): %s" % money(_d))
            if _x:
                lines.append("خصم إضافي: %s" % money(_x))
        _pay_ar = {"cash": "نقدي", "card": "كارت", "wallet": "محفظة", "credit": "آجل",
                   "prepaid": "مدفوع مقدماً"}.get(pay, pay)
        lines += ["الإجمالي: %s" % money(total), "طريقة الدفع: %s" % _pay_ar,
                  "الباقي: %s" % money(change), "شكراً لزيارتك"]
        dlg = messagebox.TextViewerDialog(
            self, "إيصال %s" % inv, "\n".join(lines), width=520, height=470, monospace=True,
            extra_buttons=[("🖨️ طباعة", lambda d: self._pos_receipt_print(d, inv, lines, pay), True)],
        )
        dlg.exec()

    def unknown_barcode_dialog(self, code):
        win = QDialog(self)
        win.setWindowTitle("باركود غير معروف")
        win.setLayoutDirection(Qt.RightToLeft)
        win.setStyleSheet(ui_theme.window_qss())
        ui_theme.fit_dialog_widget(win, 620, 480)
        lay = QVBoxLayout(win)
        lay.setContentsMargins(16, 14, 16, 14)
        lay.setSpacing(8)

        lbl1 = StrongBodyLabel("الباركود %s غير مسجل في قاعدة البيانات." % code)
        lbl1.setWordWrap(True)
        lay.addWidget(lbl1)
        lbl2 = CaptionLabel("الباركود رقم تعريف فقط — لا يحتوي على سعر. اربطه مرة واحدة بدواء موجود، أو أضف دواء جديد بسعره.")
        lbl2.setWordWrap(True)
        lay.addWidget(lbl2)

        e = SearchLineEdit()
        e.setPlaceholderText("ابحث عن الصنف للربط به...")
        lay.addWidget(e)

        lb = self.make_drug_search_tree(min_height=200)
        lay.addWidget(lb, 1)

        def refresh(_t=""):
            res = self.db.search_drugs(e.text(), limit=40)
            lb.fill(res)

        e.textChanged.connect(refresh)
        refresh()

        def link():
            drug = lb.selected_drug()
            if not drug:
                messagebox.showinfo("تنبيه", "اختر صنفاً أولاً", parent=win)
                return
            self.db.link_barcode(code, drug["id"])
            self.db.audit(self.username, "link_barcode", "%s -> drug %s" % (code, drug["id"]))
            messagebox.showinfo("تم", "تم ربط الباركود بالصنف", parent=win)
            win.accept()
            self.pos_add_drug(drug, "box", 1)
            self.e_barcode.setFocus()

        btns = QHBoxLayout()
        b_link = PrimaryPushButton("ربط الباركود بالصنف المحدد")
        b_link.clicked.connect(link)
        b_new = PushButton("إضافة دواء جديد بهذا الباركود")
        b_new.clicked.connect(lambda: (win.accept(), self.drug_dialog(prefill_barcode=code)))
        btns.addWidget(b_link)
        btns.addWidget(b_new)
        btns.addStretch(1)
        lay.addLayout(btns)
        win.exec()

    # =========================================================================
    # Inventory (Tab 2)
    # =========================================================================
    def build_inventory(self, outer=None):
        container = outer or self._tab_widgets[2]
        outer_lay = QVBoxLayout(container)
        outer_lay.setContentsMargins(0, 0, 0, 0)
        scroll, _inner, tab = ui_theme.make_scroll_page("invInner")
        outer_lay.addWidget(scroll)

        _hdr, _ = ui_theme.page_header(
            "المخزون والأصناف",
            "ابحث، عدّل الأسعار، وتابع النواقص وتواريخ الانتهاء من شاشة واحدة.",
        )
        tab.addWidget(_hdr)

        top_card = CardWidget()
        top = QHBoxLayout(top_card)
        top.setContentsMargins(12, 10, 12, 10)
        top.setSpacing(8)
        top.addWidget(StrongBodyLabel("بحث:"))
        self.e_inv_search = SearchLineEdit()
        self.e_inv_search.setPlaceholderText("ابحث بالاسم أو المادة الفعالة أو الباركود...")
        self.e_inv_search.setMinimumWidth(150)
        self.e_inv_search.textChanged.connect(lambda _t: self._debounce("inv_search", 130, self.inv_refresh))
        self.e_inv_search.returnPressed.connect(self.inv_refresh)
        top.addWidget(self.e_inv_search, 1)

        for label, cb, prim in [
            ("تحديث", self.inv_refresh, False),
            ("➕ إضافة دواء", lambda: self.drug_dialog(), True),
            ("✏️ تعديل المحدد", self.drug_edit_selected, False),
            ("📍 أماكن الأصناف", self.locations_dialog, False),
            ("💊 الجرعات الدوائية", self.dosages_dialog, False),
            ("📋 قائمة النواقص", self.show_shortages, False),
            ("⏰ قرب انتهاء الصلاحية", self.show_expiry, False),
            ("🏷️ ملصق باركود", self.barcode_label_dialog, False),
        ]:
            b = PrimaryPushButton(label) if prim else PushButton(label)
            b.clicked.connect(cb)
            top.addWidget(b)
        loc_row = QHBoxLayout()
        loc_row.setContentsMargins(12, 0, 12, 8)
        loc_row.setSpacing(8)
        loc_row.addWidget(BodyLabel("المكان:"))
        self.cb_inv_location = ComboBox()
        self.cb_inv_location.setMinimumWidth(180)
        self.cb_inv_location.currentIndexChanged.connect(lambda _i: self.inv_refresh())
        loc_row.addWidget(self.cb_inv_location)
        loc_row.addStretch(1)
        self._refresh_location_filter()
        tab.addLayout(loc_row)
        tab.addWidget(top_card)

        self.tree_inv = TableWidget()
        cols = ("#", "الصنف", "عربي", "المادة الفعالة", "التركيز", "الشكل", "خصم الدواء",
                "المخزون (علبة)", "الحد الأدنى", "سعر الشراء (ج.م)", "سعر البيع (ج.م)", "باركود",
                "المكان")
        widths = (45, 160, 115, 120, 80, 80, 85, 95, 85,
                  ui_theme.price_column_width(), ui_theme.price_column_width(), 115, 175)
        ui_theme.configure_table(self.tree_inv, cols, widths, stretch_cols=(1,), min_height=360)
        if not self.is_admin:
            self.tree_inv.setColumnHidden(9, True)
        self.tree_inv.cellDoubleClicked.connect(lambda _r, _c: self.show_batches())
        tab.addWidget(self.tree_inv, 1)

        btns = QHBoxLayout()
        btns.setSpacing(8)
        for text, fn in [
            ("عرض التشغيلات / الصلاحية للصنف المحدد", self.show_batches),
            ("جرد / تعديل كمية (بموافقة المدير)", self.adjust_stock_dialog),
            ("🏷️ ملصقات الرفوف (ورقة A4)", self.shelf_labels_dialog),
            ("تصدير الأدوية CSV", self.export_drugs),
        ]:
            b = PushButton(text)
            b.clicked.connect(fn)
            btns.addWidget(b)
        btns.addStretch(1)
        tab.addLayout(btns)
        self.inv_refresh()

    def _refresh_location_filter(self):
        """Fill the inventory place filter without losing the current pick."""
        if not hasattr(self, "cb_inv_location"):
            return
        cur = self.cb_inv_location.currentIndex()
        self.cb_inv_location.blockSignals(True)
        self.cb_inv_location.clear()
        self.cb_inv_location.addItem("كل الأماكن")
        self._loc_filter_ids = [None]
        for r in self.db.locations():
            self.cb_inv_location.addItem(("    " * r["depth"]) + r["path"])
            self._loc_filter_ids.append(r["id"])
        self.cb_inv_location.setCurrentIndex(cur if 0 <= cur < self.cb_inv_location.count() else 0)
        self.cb_inv_location.blockSignals(False)

    def _inv_location_filter(self):
        try:
            idx = self.cb_inv_location.currentIndex()
        except Exception:
            return None
        ids = getattr(self, "_loc_filter_ids", [None])
        return ids[idx] if 0 <= idx < len(ids) else None

    def inv_refresh(self):
        if not hasattr(self, "tree_inv"):
            return
        q = self.e_inv_search.text() if hasattr(self, "e_inv_search") else ""
        self.inv_rows = self.db.search_drugs(q, limit=500)
        _want_loc = self._inv_location_filter()
        if _want_loc:
            self.inv_rows = [d for d in self.inv_rows if d.get("location_id") == _want_loc]
        barcodes = {}
        try:
            inv_ids = [d["id"] for d in self.inv_rows]
            for start in range(0, len(inv_ids), 900):
                chunk = inv_ids[start:start + 900]
                marks = ",".join("?" * len(chunk))
                for r in self.db.conn.execute(
                    "SELECT drug_id, barcode FROM barcodes WHERE pack_level='box' AND drug_id IN (%s)" % marks,
                    chunk,
                ):
                    barcodes.setdefault(r["drug_id"], r["barcode"])
        except Exception:
            pass
        p = ui_theme.palette(self.theme_name, self.ui_accent)
        rows = []
        styles = []
        for d in self.inv_rows:
            bc = barcodes.get(d["id"], "")
            sb = d.get("stock_boxes", 0)
            rows.append((
                d["id"], d["trade_en"], d.get("trade_ar", ""), d.get("scientific", ""),
                d.get("strength", ""), d.get("form", ""), discount_label(d) or "—",
                "%.1f" % sb, d["min_stock"],
                ui_theme.price_cell(d["buy_price"]), ui_theme.price_cell(d["sell_price"]), bc,
                d.get("location_path") or "—",
            ))
            if sb <= d["min_stock"]:
                styles.append((p["danger"], p["danger_bg"]))
            elif sb <= d["min_stock"] * 1.5:
                styles.append((p["warning"], p["warning_bg"]))
            else:
                styles.append(None)
        ui_theme.set_table_rows(self.tree_inv, rows, styles)

    # ------------------------------------------------------------ v6.66
    # ملصقات الرفوف: ورقة A4 فيها ملصق لكل صنف (اسم + سعر + باركود).
    # الملصق الواحد كان موجود من زمان (barcode_label_dialog_for)؛ ده
    # اللي بيتلزق على الرف بالعشرات، فبيتطبع ورقة كاملة مرة واحدة.

    def shelf_labels_dialog(self):
        win = self._shelf_labels_win()
        win.exec()

    def _shelf_labels_win(self):
        pharmacy = self.db.get_setting("pharmacy_name", "صيدلية المؤسسة") or "صيدلية المؤسسة"
        phone = self.db.get_setting("pharmacy_phone", "") or ""

        win = QDialog(self)
        win.setWindowTitle("ملصقات الرفوف — ورقة كاملة")
        win.setLayoutDirection(Qt.RightToLeft)
        win.setStyleSheet(ui_theme.window_qss())
        ui_theme.fit_dialog_widget(win, 1080, 700)
        lay = QVBoxLayout(win)
        lay.setContentsMargins(14, 12, 14, 12)
        lay.setSpacing(8)
        lay.addWidget(SubtitleLabel("🏷️ ملصقات الرفوف — ورقة A4"))
        lay.addWidget(CaptionLabel(
            "اختار الأصناف، وكل ملصق فيه الاسم والسعر والباركود — والورقة تتطبع كلها مرة واحدة."))

        row = QHBoxLayout()
        row.setSpacing(8)
        row.addWidget(BodyLabel("بحث:"))
        e_search = SearchLineEdit()
        e_search.setPlaceholderText("اسم الصنف أو المادة الفعالة أو الباركود...")
        e_search.setMinimumWidth(240)
        row.addWidget(e_search, 1)
        b_all = PushButton("تحديد الكل")
        b_none = PushButton("إلغاء التحديد")
        row.addWidget(b_all)
        row.addWidget(b_none)
        lay.addLayout(row)

        tree = TableWidget()
        ui_theme.configure_table(
            tree, ("#", "الصنف", "عربي", "سعر البيع (ج.م)", "باركود"),
            (45, 260, 170, ui_theme.price_column_width(), 190),
            stretch_cols=(1,), min_height=260, drop_cols=(2,))
        # v6.66: تحديد أكتر من صنف بالماوس (Ctrl/Shift) — الجدول ده للاختيار،
        # ومفيش أي تعديل على الصنف نفسه من هنا.
        tree.setSelectionMode(QAbstractItemView.ExtendedSelection)
        tree.setSelectionBehavior(QAbstractItemView.SelectRows)
        # لون علامة التحديد في الجدول = لون التطبيق (بدل ما الجدول يروح
        # يدوّر على لون الثيم، اللي مش مظبوط في كل بيئة)
        try:
            _acc = ui_theme.palette(self.theme_name, self.ui_accent)["accent"]
            tree.delegate.setCheckedColor(_acc, _acc)
        except Exception:
            pass
        lay.addWidget(tree, 1)

        lbl_count = CaptionLabel("لم يتم اختيار أصناف بعد — اضغط على الصنف، وCtrl أو Shift لأكتر من صنف")
        lbl_count.setAlignment(Qt.AlignRight)
        lay.addWidget(lbl_count)

        opts = QHBoxLayout()
        opts.setSpacing(10)
        opts.addWidget(BodyLabel("مقاس الورقة:"))
        cb_preset = ComboBox()
        for _label, _key in (("A4 — 3×8 (24 ملصق 70×36)", "a4_3x8"),
                             ("A4 — 4×10 (40 ملصق 48×25)", "a4_4x10"),
                             ("A4 — 2×7 (14 ملصق 99×38)", "a4_2x7")):
            cb_preset.addItem(_label, userData=_key)
        cb_preset.setMinimumWidth(235)
        opts.addWidget(cb_preset)
        opts.addWidget(BodyLabel("نسخ لكل صنف:"))
        cb_copies = ComboBox()
        for _n in (1, 2, 3, 5, 10):
            cb_copies.addItem(str(_n), userData=_n)
        opts.addWidget(cb_copies)
        chk_price = CheckBox("السعر")
        chk_price.setChecked(True)
        chk_ar = CheckBox("الاسم العربي")
        chk_ar.setChecked(True)
        chk_gen = CheckBox("باركود داخلي للي مالوش باركود")
        chk_gen.setChecked(True)
        for _w in (chk_price, chk_ar, chk_gen):
            opts.addWidget(_w)
        opts.addStretch(1)
        lay.addLayout(opts)
        lay.addWidget(CaptionLabel("هيظهر على الملصق: %s%s" % (
            pharmacy, (" — " + phone) if phone else "")))
        if not phone:
            lay.addWidget(CaptionLabel(
                "⚠️ مفيش تليفون للصيدلية في الإعدادات — الملصق هيطبع من غير تليفون."))

        btns = QHBoxLayout()
        btns.setSpacing(8)
        b_prev = PushButton("👁️ معاينة الورقة")
        b_a4 = PrimaryPushButton("🖨️ طباعة ورقة A4")
        b_80 = PushButton("🖨️ طباعة 80مم (قائمة)")
        b_close = PushButton("إغلاق")
        for _b in (b_prev, b_a4, b_80):
            btns.addWidget(_b)
        btns.addStretch(1)
        btns.addWidget(b_close)
        lay.addLayout(btns)

        state = {"rows": []}

        def _selected():
            """الأصناف المختارة بالترتيب اللي في القائمة."""
            picked = set()
            for idx in tree.selectionModel().selectedRows():
                r = idx.row()
                if 0 <= r < len(state["rows"]):
                    picked.add(state["rows"][r]["id"])
            return [d for d in state["rows"] if d["id"] in picked]

        def _mark_selection():
            """علامة ✓ وتظليل خفيف للصفوف المختارة — الجدول ده بيتحدد منه
            بالماوس، ولازم اللي مختاره يبان من غير ما يمرّر على كل صف."""
            sel = {idx.row() for idx in tree.selectionModel().selectedRows()}
            for r in range(tree.rowCount()):
                it = tree.item(r, 1)
                if it is None or r >= len(state["rows"]):
                    continue
                base = str(state["rows"][r]["trade_en"] or "")
                want = ("✓ " + base) if r in sel else base
                if it.text() != want:
                    it.setText(want)

        def _update_count():
            _mark_selection()
            n = len(_selected())
            cols, rows = report_tools.sheet_grid(cb_preset.currentData() or "a4_3x8")
            copies = int(cb_copies.currentData() or 1)
            labels = n * copies
            sheets = (labels + cols * rows - 1) // (cols * rows) if labels else 0
            lbl_count.setText(
                "المختار: %d صنف — %d ملصق — %d ورقة A4" % (n, labels, sheets)
                if n else
                "لم يتم اختيار أصناف بعد — اضغط على الصنف، وCtrl أو Shift لأكتر من صنف")

        def load():
            rows = self.db.search_drugs(e_search.text().strip(), limit=500)
            bcs = {}
            ids = [d["id"] for d in rows]
            for start in range(0, len(ids), 900):
                chunk = ids[start:start + 900]
                for r in self.db.conn.execute(
                        "SELECT drug_id, barcode FROM barcodes WHERE pack_level='box'"
                        " AND drug_id IN (%s)" % ",".join("?" * len(chunk)), chunk):
                    bcs.setdefault(r["drug_id"], r["barcode"])
            keep = {d["id"] for d in _selected()}
            state["rows"] = rows
            tree.setRowCount(len(rows))
            keep_rows = []
            for i, d in enumerate(rows):
                vals = (str(d["id"]), d["trade_en"], d.get("trade_ar") or "",
                        ui_theme.price_cell(d["sell_price"]), bcs.get(d["id"], ""))
                for c, v in enumerate(vals):
                    cell = QTableWidgetItem(str(v))
                    if c in (0, 3, 4):
                        cell.setTextAlignment(Qt.AlignCenter)
                    if c == 4:
                        _f = cell.font()
                        _f.setPointSizeF(8.5)
                        cell.setFont(_f)
                    tree.setItem(i, c, cell)
                if d["id"] in keep:
                    keep_rows.append(i)
            # إعادة تحديد اللي كان مختار قبل البحث (الأصناف بتفضل مختارة)
            sm = tree.selectionModel()
            _F = QItemSelectionModel.SelectionFlag
            for pos, i in enumerate(keep_rows):
                flags = _F.ClearAndSelect if pos == 0 else _F.Select
                sm.select(tree.model().index(i, 0), flags | _F.Rows)
            if keep_rows and hasattr(tree, "updateSelectedRows"):
                tree.updateSelectedRows()   # عشان التظليل يبان بعد إعادة التحديد
            _update_count()

        def _need_selection():
            rows = _selected()
            if not rows:
                messagebox.showinfo("تنبيه", "اختر صنفاً واحداً على الأقل", parent=win)
                return None
            return rows

        def _items(rows):
            """(items, عدد الباركودات الداخلية اللي اتولدت)"""
            gen = 0
            items = []
            for d in rows:
                code = self.db.drug_barcode(d["id"])
                if not code and chk_gen.isChecked():
                    try:
                        code = self.db.ensure_drug_barcode(d["id"])
                        gen += 1
                    except Exception:
                        code = ""
                items.append((d["trade_en"], d.get("trade_ar") or "",
                              d.get("sell_price") or 0, code))
            return items, gen

        def _build(rows):
            items, gen = _items(rows)
            preset = cb_preset.currentData() or "a4_3x8"
            copies = int(cb_copies.currentData() or 1)
            doc_html, res = report_tools.labels_doc(
                items, preset, pharmacy, phone,
                show_price=chk_price.isChecked(),
                show_name_ar=chk_ar.isChecked(), copies=copies,
                render_label=report_tools.label_png)
            return items, gen, doc_html, res

        def _log(items, gen):
            try:
                self.db.audit(self.username, "print_shelf_labels",
                              "%d labels from %d items, %d internal barcodes generated"
                              % (len(items), len(items), gen))
            except Exception:
                pass

        def do_print():
            rows = _need_selection()
            if not rows:
                return
            items, gen, doc_html, res = _build(rows)
            ok, msg = report_tools.print_html(win, "ملصقات الرفوف", doc_html, resources=res)
            if ok:
                _log(items, gen)
                self.show_banner("🏷️ %d ملصق (%d صنف)%s — %s" % (
                    len(items), len(rows),
                    (" — %d باركود داخلي اتولد" % gen) if gen else "",
                    msg), "success")
            else:
                messagebox.showinfo("الطباعة", msg, parent=win)

        def do_thermal():
            rows = _need_selection()
            if not rows:
                return
            items, gen = _items(rows)
            lines = report_tools.labels_thermal(
                items, pharmacy=pharmacy, show_price=chk_price.isChecked())
            ok, msg, path = self._print_lines(lines, "shelf_labels_80mm.txt")
            _log(items, gen)
            if ok:
                self.show_banner("🧻 ملصقات الرفوف: %s" % msg, "success")
            else:
                messagebox.showinfo("لم تُطبع بعد", "حُفظ في:\n%s\n%s" % (path, msg), parent=win)

        def do_preview():
            rows = _need_selection()
            if not rows:
                return
            items, gen, doc_html, res = _build(rows)
            prev = QDialog(win)
            prev.setWindowTitle("معاينة ورقة الملصقات — %d ملصق" % len(items))
            prev.setLayoutDirection(Qt.RightToLeft)
            prev.setStyleSheet(ui_theme.window_qss())
            pl = QVBoxLayout(prev)
            pl.setContentsMargins(10, 10, 10, 10)
            pl.setSpacing(8)
            pl.addWidget(CaptionLabel(
                "%d ملصق من %d صنف — اطبع بمقاس 100%% (من غير Fit to page) عشان "
                "كل ملصق يقع في خانته." % (len(items), len(rows))))
            tb = QTextBrowser()
            tb.setOpenLinks(False)
            doc = QTextDocument()
            doc.setDocumentMargin(4)
            for _name, _png in res.items():
                if not _png:
                    continue
                _img = QImage.fromData(_png)
                if not _img.isNull():
                    doc.addResource(QTextDocument.ImageResource, QUrl(_name), _img)
            doc.setHtml(doc_html)
            doc.setTextWidth(780)
            tb.setDocument(doc)
            pl.addWidget(tb, 1)
            pr = QHBoxLayout()
            pr.addStretch(1)
            b_p = PrimaryPushButton("🖨️ طباعة")
            b_c = PushButton("إغلاق")
            pr.addWidget(b_p)
            pr.addWidget(b_c)
            pl.addLayout(pr)
            b_c.clicked.connect(prev.accept)

            def _print_from_preview():
                ok, msg = report_tools.print_html(prev, "ملصقات الرفوف", doc_html, resources=res)
                if ok:
                    _log(items, gen)
                messagebox.showinfo("الطباعة", msg, parent=prev)

            b_p.clicked.connect(_print_from_preview)
            prev.resize(940, 780)
            prev.exec()

        e_search.textChanged.connect(lambda _t: self._debounce("shelf_lbl", 160, load))
        b_all.clicked.connect(tree.selectAll)
        b_none.clicked.connect(tree.clearSelection)
        tree.itemSelectionChanged.connect(lambda: QTimer.singleShot(0, _update_count))
        cb_preset.currentIndexChanged.connect(lambda _i: _update_count())
        cb_copies.currentIndexChanged.connect(lambda _i: _update_count())
        b_prev.clicked.connect(do_preview)
        b_a4.clicked.connect(do_print)
        b_80.clicked.connect(do_thermal)
        b_close.clicked.connect(win.accept)
        load()
        win.btn_preview = b_prev
        win.btn_a4 = b_a4
        win.btn_thermal = b_80
        win.tree = tree
        win.lbl_count = lbl_count
        win.cb_copies = cb_copies
        win.cb_preset = cb_preset
        win.chk_gen = chk_gen
        return win

    def _selected_inv_drug(self):
        idx = ui_theme.selected_row_index(self.tree_inv)
        if idx is None or idx >= len(self.inv_rows):
            messagebox.showinfo("تنبيه", "اختر صنفاً من القائمة أولاً", parent=self)
            return None
        return self.inv_rows[idx]

    def barcode_label_dialog(self):
        drug = self._selected_inv_drug()
        if drug:
            self.barcode_label_dialog_for(drug["id"])

    def barcode_label_dialog_for(self, drug_id):
        drug = self.db.get_drug(drug_id)
        if not drug:
            messagebox.showerror("خطأ", "الصنف غير موجود", parent=self)
            return
        was_auto = not self.db.drug_barcode(drug_id)
        try:
            bc = self.db.ensure_drug_barcode(drug_id)
        except ValueError as e:
            messagebox.showerror("خطأ", str(e), parent=self)
            return
        pharmacy = self.db.get_setting("pharmacy_name", "صيدلية المؤسسة") or "صيدلية المؤسسة"
        phone = self.db.get_setting("pharmacy_phone", "") or ""

        win = QDialog(self)
        win.setWindowTitle("ملصق باركود الصيدلية — %s" % drug["trade_en"])
        win.setLayoutDirection(Qt.RightToLeft)
        win.setStyleSheet(ui_theme.window_qss())
        ui_theme.fit_dialog_widget(win, 480, 620)
        root_lay = QVBoxLayout(win)
        root_lay.setContentsMargins(14, 12, 14, 12)
        root_lay.setSpacing(8)

        scroll, _in, form = ui_theme.make_scroll_page("labelScroll")
        root_lay.addWidget(scroll, 1)

        form.addWidget(SubtitleLabel(drug["trade_en"]))
        if drug.get("trade_ar"):
            form.addWidget(BodyLabel(drug["trade_ar"]))
        form.addWidget(CaptionLabel("التركيز: %s   الشكل: %s" % (drug.get("strength", "") or "—", drug.get("form", "") or "—")))
        bc_lbl = BodyLabel("الباركود: %s%s" % (bc, "  (باركود داخلي مولَّد تلقائياً — ثابت لهذا الدواء)" if was_auto else ""))
        bc_lbl.setWordWrap(True)
        form.addWidget(bc_lbl)

        try:
            _png = ean13_png_bytes(bc, scale=3, height=56)
            pix = QPixmap()
            pix.loadFromData(_png, "PNG")
            img_lbl = QLabel()
            img_lbl.setPixmap(pix)
            img_lbl.setAlignment(Qt.AlignCenter)
            img_lbl.setStyleSheet("background-color: white; padding: 8px; border-radius: 6px;")
            form.addWidget(img_lbl)
            code_lbl = CaptionLabel(bc)
            code_lbl.setAlignment(Qt.AlignCenter)
            form.addWidget(code_lbl)
        except Exception:
            form.addWidget(CaptionLabel("(معاينة الأعمدة غير متاحة — رقم الباركود مطبوع كنص)"))

        form.addWidget(StrongBodyLabel("اختر ما يظهر على الملصق:"))
        vars_ = {}
        for _key, _lbl in (
            ("name", "اسم الدواء"), ("pharmacy", "اسم الصيدلية"),
            ("price", "السعر"), ("phone", "تليفون الصيدلية"),
            ("barcode", "الباركود (أعمدة + رقم)"),
        ):
            chk = CheckBox(_lbl)
            chk.setChecked(True)
            vars_[_key] = chk
            form.addWidget(chk)

        sel_row = QHBoxLayout()
        b_all = PushButton("✅ اختيار الكل")
        b_all.clicked.connect(lambda: [c.setChecked(True) for c in vars_.values()])
        b_none = PushButton("❌ إلغاء الكل")
        b_none.clicked.connect(lambda: [c.setChecked(False) for c in vars_.values()])
        sel_row.addWidget(b_all)
        sel_row.addWidget(b_none)
        sel_row.addStretch(1)
        form.addLayout(sel_row)

        form.addWidget(StrongBodyLabel("حجم الملصق:"))
        sz_state = {"size": "50x25"}
        sz_row = QHBoxLayout()
        grp_sz = QButtonGroup(win)
        for val, lbl_txt in (("50x25", "50 × 25 مم"), ("38x25", "38 × 25 مم")):
            rb = QRadioButton(lbl_txt)
            if val == "50x25":
                rb.setChecked(True)
            rb.toggled.connect(lambda c, v=val: sz_state.__setitem__("size", v) if c else None)
            grp_sz.addButton(rb)
            sz_row.addWidget(rb)
        sz_row.addStretch(1)
        form.addLayout(sz_row)

        form.addWidget(BodyLabel("عدد النسخ:"))
        e_copies = LineEdit()
        e_copies.setText("1")
        e_copies.setFixedWidth(90)
        form.addWidget(e_copies)

        if not phone:
            hint = CaptionLabel("⚠️ لم يُسجَّل تليفون للصيدلية بعد — أضفه من الإعدادات ليظهر على الملصق.")
            hint.setWordWrap(True)
            form.addWidget(hint)

        def do_print_label():
            if not any(c.isChecked() for c in vars_.values()):
                messagebox.showerror("خطأ", "اختر عنصراً واحداً على الأقل للملصق", parent=win)
                return
            try:
                copies = int(e_copies.text() or "1")
            except ValueError:
                messagebox.showerror("خطأ", "عدد النسخ يجب أن يكون رقماً", parent=win)
                return
            copies = max(1, min(50, copies))
            name = drug["trade_en"] + ((" — " + drug["trade_ar"]) if drug.get("trade_ar") else "")
            price_txt = "السعر: %s" % money(drug["sell_price"])
            extra = []
            if vars_["pharmacy"].isChecked():
                extra.append(pharmacy)
            if vars_["phone"].isChecked() and phone:
                extra.append("تليفون: %s" % phone)
            lines = list(extra)
            if vars_["name"].isChecked():
                lines.append(name)
            if vars_["price"].isChecked():
                lines.append(price_txt)
            if vars_["barcode"].isChecked():
                lines.append("الباركود: %s" % bc)
            png_path = ""
            if vars_["barcode"].isChecked() and receipt_printer is not None:
                try:
                    png_path = receipt_printer.save_bytes(BASE, "label_%s.png" % bc, ean13_png_bytes(bc, scale=3, height=64))
                except Exception:
                    png_path = ""
            escpos_data = None
            if receipt_printer is not None:
                ps = self._printer_settings()
                escpos_data = receipt_printer.build_escpos_label(
                    name if vars_["name"].isChecked() else "",
                    price_txt if vars_["price"].isChecked() else "",
                    bc if vars_["barcode"].isChecked() else "",
                    size=sz_state["size"],
                    width_chars=receipt_printer.width_chars_for(ps["width"]),
                    cp864_page=ps["cp864"], cp1256_page=ps["cp1256"],
                    extra_lines=tuple(extra),
                    show_barcode=vars_["barcode"].isChecked(),
                )
            ok, msg, path = (True, "", "")
            for _i in range(copies):
                ok, msg, path = self._print_lines(lines, "label_%s.txt" % bc, is_cash=False, escpos_data=escpos_data)
                if not ok:
                    break
            if ok:
                self.show_banner("🏷️ ملصق %s ×%d — %s" % (drug["trade_en"], copies, msg), "success")
                if png_path:
                    self.show_banner("صورة الباركود (PNG): %s" % png_path, "info")
                win.accept()
            else:
                messagebox.showinfo("لم يُطبع بعد", "حُفظ في:\n%s\n%s" % (path, msg), parent=win)

        b_print = PrimaryPushButton("🏷️ طباعة الملصق")
        b_print.clicked.connect(do_print_label)
        root_lay.addWidget(b_print)
        win.exec()

    def drug_dialog(self, drug=None, prefill_barcode=""):
        if drug is None and not self.is_admin:
            messagebox.showerror("صلاحيات", "الكاشير لا يستطيع إضافة أدوية أو تغيير الأسعار — هذه صلاحية المدير فقط", parent=self)
            return
        if drug is not None and not self.is_admin:
            messagebox.showerror("صلاحيات", "تعديل الأسعار صلاحية المدير فقط", parent=self)
            return

        win = QDialog(self)
        win.setWindowTitle("تعديل دواء" if drug else "إضافة دواء جديد")
        win.setLayoutDirection(Qt.RightToLeft)
        win.setStyleSheet(ui_theme.window_qss())
        ui_theme.fit_dialog_widget(win, 520, 740)

        root_lay = QVBoxLayout(win)
        root_lay.setContentsMargins(14, 12, 14, 12)
        root_lay.setSpacing(8)
        scroll, _in, form = ui_theme.make_scroll_page("drugFormScroll")
        root_lay.addWidget(scroll, 1)

        fields = {}
        labels = [
            ("trade_en", "الاسم التجاري (إنجليزي) *"),
            ("trade_ar", "الاسم التجاري (عربي)"),
            ("scientific", "المادة الفعالة"),
            ("company", "الشركة"),
            ("form", "الشكل الصيدلاني (Tablets / Syrup / Cream...)"),
            ("strength", "التركيز (مثال: 250 أو 250mg)"),
            ("category", "الفئة"),
            ("strips_per_box", "عدد الشرائط في العلبة"),
            ("tablets_per_strip", "عدد الحبات في الشريط"),
            ("buy_price", "سعر الشراء (للعلبة)"),
            ("sell_price", "سعر البيع (للعلبة)"),
            ("min_stock", "الحد الأدنى للمخزون (علبة)"),
            ("barcode", "باركود العلبة (GTIN) — امسح بالماسح ثم Enter"),
        ]
        for key, lbl in labels:
            form.addWidget(CaptionLabel(lbl))
            val = ""
            if drug:
                val = str(drug.get(key, ""))
            elif key == "barcode":
                val = prefill_barcode
            elif key in ("strips_per_box", "tablets_per_strip"):
                val = "1"
            elif key == "min_stock":
                val = "5"

            if key == "form":
                cb = EditableComboBox()
                cb.addItems(list(self.FORM_AR.values()))
                cb.setText(self.FORM_AR.get(str(val).strip(), str(val)))
                form.addWidget(cb)
                fields[key] = cb
            elif key == "barcode":
                row = QHBoxLayout()
                ent = LineEdit()
                ent.setText(val)
                row.addWidget(ent, 1)
                b_cam = PrimaryPushButton("📷 مسح")
                # v6.63: نافذة المسح بتتفتح جوه شاشة الدواء (اللي هي modal)،
                # فلازم تبقى ابنها — قبل كده كانت بتتفتح ورا الشاشة (تحت)
                # بدل ما تطلع قدامها وفي نصها.
                b_cam.clicked.connect(lambda _c=False, e=ent, w=win: self._barcode_scan_dialog(e, parent=w))
                row.addWidget(b_cam)
                form.addLayout(row)
                fields[key] = ent
            else:
                ent = LineEdit()
                ent.setText(val)
                form.addWidget(ent)
                fields[key] = ent

        master = self.add_master_fields(form, drug)

        form.addWidget(BodyLabel("خصم الدواء الافتراضي (يُطبق تلقائياً عند البيع):"))
        disc_state = {"type": "none"}
        if drug:
            _dt = drug.get("discount_type") or "none"
            disc_state["type"] = _dt if _dt in ("none", "percent", "amount") else "none"
        d_row = QHBoxLayout()
        d_grp = QButtonGroup(win)
        for val, lbl_txt in (("none", "بدون خصم"), ("percent", "نسبة %"), ("amount", "مبلغ ثابت (ج.م) لكل وحدة")):
            rb = QRadioButton(lbl_txt)
            if val == disc_state["type"]:
                rb.setChecked(True)
            rb.toggled.connect(lambda chk, v=val: disc_state.__setitem__("type", v) if chk else None)
            d_grp.addButton(rb)
            d_row.addWidget(rb)
        d_row.addStretch(1)
        form.addLayout(d_row)

        form.addWidget(CaptionLabel("قيمة الخصم:"))
        e_disc_val = LineEdit()
        e_disc_val.setText(str(drug.get("discount_value") or 0) if drug else "0")
        form.addWidget(e_disc_val)

        def save():
            if not fields["trade_en"].text().strip():
                messagebox.showerror("خطأ", "الاسم التجاري مطلوب", parent=win)
                return
            data = {k: v.text().strip() for k, v in fields.items()}
            data.update(master["values"]())
            data["discount_type"] = disc_state["type"]
            data["discount_value"] = e_disc_val.text().strip() or "0"
            try:
                data["strips_per_box"] = strict_int(data["strips_per_box"], "عدد الشرائط في العلبة") or 1
                data["tablets_per_strip"] = strict_int(data["tablets_per_strip"], "عدد الحبات في الشريط") or 1
                data["buy_price"] = strict_float(data["buy_price"], "سعر الشراء") or 0.0
                data["sell_price"] = strict_float(data["sell_price"], "سعر البيع") or 0.0
                data["min_stock"] = strict_int(data["min_stock"], "الحد الأدنى للمخزون") or 5
                data["discount_value"] = strict_float(data["discount_value"], "قيمة الخصم") or 0.0
            except ValueError as e:
                messagebox.showerror("خطأ", str(e), parent=win)
                return
            try:
                if drug:
                    self.db.update_drug(drug["id"], data)
                    if data["barcode"]:
                        self.db.link_barcode(data["barcode"], drug["id"])
                    saved_id = drug["id"]
                else:
                    saved_id = self.db.add_drug(data)
            except ValueError as e:
                messagebox.showerror("خطأ", str(e), parent=win)
                return
            win.accept()
            self._refresh_location_filter()
            self.inv_refresh()
            self.pos_search_refresh()
            if messagebox.askyesno("تم الحفظ", "تم الحفظ بنجاح.\nهل تريد طباعة ملصق باركود الصيدلية لهذا الدواء الآن؟", parent=self):
                self.barcode_label_dialog_for(saved_id)
            else:
                messagebox.showinfo("تم", "تم الحفظ بنجاح", parent=self)

        fields["barcode"].returnPressed.connect(save)
        b_save = PrimaryPushButton("💾 حفظ")
        b_save.clicked.connect(save)
        root_lay.addWidget(b_save)
        win.exec()

    def drug_edit_selected(self):
        d = self._selected_inv_drug()
        if d:
            self.drug_dialog(drug=d)

    def show_batches(self):
        d = self._selected_inv_drug()
        if not d:
            return
        win = QDialog(self)
        win.setWindowTitle("تشغيلات: %s" % d["trade_en"])
        win.setLayoutDirection(Qt.RightToLeft)
        win.setStyleSheet(ui_theme.window_qss())
        ui_theme.fit_dialog_widget(win, 640, 380)
        lay = QVBoxLayout(win)
        lay.setContentsMargins(14, 12, 14, 12)
        tv = TableWidget()
        ui_theme.configure_table(tv, ("رقم التشغيلة", "تاريخ الصلاحية", "الكمية (حبة/وحدة)", "سعر شراء الوحدة"), (140, 140, 150, 140), stretch_cols=(0,), min_height=240)
        rows = [(b["batch_no"], ar_date(b["expiry"]) if b["expiry"] else "بدون تاريخ", b["qty_units"], money(b["buy_price_unit"]) if self.is_admin else "—") for b in self.db.batches_for(d["id"])]
        ui_theme.set_table_rows(tv, rows)
        lay.addWidget(tv, 1)
        lay.addWidget(CaptionLabel("البيع يأخذ دائماً من أقرب تشغيلة تنتهي أولاً (FEFO)."))
        win.exec()

    def _barcode_scan_dialog(self, target, parent=None):
        """v6.63: parent = الشاشة اللي فتحت المسح. النافذة بتطلع قدامها وفي
        نصها بالظبط، وبتفضل قابلة للاستخدام وهي مفتوحة (كانت بتتفتح ورا
        شاشة الدواء لأنها كانت بتتعلق بالنافذة الرئيسية)."""
        host = parent if parent is not None else self
        win = QDialog(host)
        win.setWindowTitle("📷 مسح باركود العلبة")
        win.setLayoutDirection(Qt.RightToLeft)
        win.setStyleSheet(ui_theme.window_qss())
        ui_theme.fit_dialog_widget(win, 520, 400)
        if parent is not None:
            try:
                pg = parent.frameGeometry()
                win.move(pg.x() + max(0, (pg.width() - win.width()) // 2),
                         pg.y() + max(0, (pg.height() - win.height()) // 2))
            except Exception:
                pass
        lay = QVBoxLayout(win)
        lay.setContentsMargins(18, 16, 18, 16)
        lay.setSpacing(10)

        state = {"rid": None}
        timer = QTimer(win)
        timer.setInterval(1000)

        def _cleanup():
            timer.stop()
            if state["rid"] is not None and mobile_server:
                try:
                    mobile_server.scan_request_cancel(state["rid"])
                except Exception:
                    pass
                state["rid"] = None

        def _fill_and_close(code):
            code = (code or "").strip()
            if not code:
                return
            try:
                target.setText(code)
            except Exception:
                pass
            _cleanup()
            win.accept()
            self.show_banner("تم مسح الباركود: %s" % code, "success")

        lay.addWidget(StrongBodyLabel("١) ماسح الباركود (USB)"))
        lay.addWidget(CaptionLabel("الماسح يكتب مثل لوحة المفاتيح — المؤشر جاهز بالأسفل، امسح الآن."))
        usb_entry = LineEdit()
        usb_entry.returnPressed.connect(lambda: _fill_and_close(usb_entry.text()))
        lay.addWidget(usb_entry)
        lay.addWidget(ui_theme.make_separator())

        lay.addWidget(StrongBodyLabel("٢) كاميرا الموبايل"))
        status_lbl = CaptionLabel("اطلب المسح ثم امسح من صفحة الموبايل — سيظهر الكود هنا.")
        status_lbl.setWordWrap(True)
        lay.addWidget(status_lbl)

        def _poll_phone():
            rid = state["rid"]
            if rid is None:
                timer.stop()
                return
            try:
                res = mobile_server.scan_request_poll(rid) if mobile_server else None
            except Exception:
                res = None
            if not res:
                status_lbl.setText("تعذّر قراءة حالة الطلب — أعد المحاولة.")
                state["rid"] = None
                timer.stop()
                return
            if res.get("code"):
                _fill_and_close(res["code"])
                return
            if not res.get("pending"):
                status_lbl.setText("انتهت مهلة الطلب — اضغط الزر من جديد.")
                state["rid"] = None
                timer.stop()

        timer.timeout.connect(_poll_phone)

        def _request_phone_scan():
            srv = getattr(self, "mobile_server", None)
            if srv is None or not getattr(srv, "running", False):
                status_lbl.setText("سيرفر الموبايل متوقف — شغّله أولاً من تبويب «📱 موبايل».")
                return
            try:
                state["rid"] = mobile_server.scan_request_open()
            except Exception:
                status_lbl.setText("تعذّر فتح طلب المسح — أعد المحاولة.")
                return
            status_lbl.setText("افتح صفحة الموبايل — سيظهر تنبيه «الكمبيوتر يطلب مسح باركود»…")
            timer.start()

        btn_phone = PrimaryPushButton("📱 اطلب المسح من الموبايل")
        btn_phone.clicked.connect(_request_phone_scan)
        lay.addWidget(btn_phone)
        lay.addStretch(1)

        btn_cancel = PushButton("إلغاء")
        btn_cancel.clicked.connect(win.reject)
        lay.addWidget(btn_cancel)
        win.finished.connect(_cleanup)
        usb_entry.setFocus()
        win.raise_()
        win.activateWindow()
        win.exec()

    def adjust_stock_dialog(self):
        d = self._selected_inv_drug()
        if not d:
            return
        if not self.is_admin:
            messagebox.showerror("صلاحيات", "تعديل المخزون يحتاج موافقة المدير", parent=self)
            return
        qty = messagebox.askinteger("جرد / تعديل", "أدخل فرق الكمية بالحبة/وحدة (+ زيادة، - نقص) لدواء %s:" % d["trade_en"], parent=self)
        if qty is None or qty == 0:
            return
        reason = messagebox.askstring("سبب التعديل", "سبب التعديل (جرد / تالف / ...):", parent=self) or "جرد"
        try:
            self.db.adjust_stock(d["id"], qty, reason, self.username)
        except ValueError as e:
            messagebox.showerror("خطأ", str(e), parent=self)
            return
        messagebox.showinfo("تم", "تم تعديل المخزون", parent=self)
        self.inv_refresh()

    def show_shortages(self):
        # v6.32: the list now covers the whole catalog, so count in SQL and
        # fetch only what fits in the viewer (50k lines would freeze it).
        total = self.db.low_stock_count()
        shown = self.db.low_stock(limit=300)
        lines = ["قائمة النواقص (%d صنف):\n" % total]
        for d in shown:
            lines.append("- %s %s — المخزون %.1f علبة، الحد الأدنى %s" % (d["trade_en"], d.get("strength", ""), d.get("stock_boxes", 0), d["min_stock"]))
        if total > len(shown):
            lines.append("\n… و %d صنف آخر. لعرضهم كاملين استخدم تبويب المخزون أو تصدير CSV." % (total - len(shown)))
        if not total:
            lines.append("لا توجد نواقص حالياً")
        messagebox.TextViewerDialog(self, "قائمة النواقص", "\n".join(lines)).exec()

    def _expiry_rows(self, bands):
        """صفوف الطباعة للصلاحية: الصنف، التشغيلة، الانتهاء، الكمية، الحالة."""
        out = []
        for key, label in (("expired", "منتهية"), ("near", "قريبة"), ("far", "بعيدة")):
            for b in bands[key]:
                out.append((b["trade_en"], b.get("batch_no") or "", ar_date(b.get("expiry") or ""),
                            b.get("qty_units") or 0, label))
        return out

    def _expiry_week_rows(self, bands, days=7):
        """v6.63: صفوف قائمة الأسبوع — كل اللي انتهى بالفعل + اللي بينتهي
        خلال days يوم، مرتب بالأقرب انتهاءً."""
        limit = (date.today() + timedelta(days=days)).isoformat()
        picked = []
        for key, label in (("expired", "منتهية"), ("near", "قريبة"), ("far", "بعيدة")):
            for b in bands[key]:
                exp = (b.get("expiry") or "")[:10]
                if not exp or exp > limit:
                    continue
                picked.append((exp, (b["trade_en"], b.get("batch_no") or "", ar_date(exp),
                                     b.get("qty_units") or 0, label)))
        picked.sort(key=lambda p: p[0])
        return [p[1] for p in picked]

    def _expiry_print(self, title, rows):
        header = ("الصنف", "التشغيلة", "الانتهاء", "الكمية (وحدة)", "الحالة")
        totals = [("عدد التشغيلات", len(rows))]
        self._choose_print_variant(title, header, rows, totals, thermal=self._expiry_thermal)

    def _expiry_thermal(self, title, header, rows, totals, subtitle, pharmacy):
        """v6.63: قائمة الصلاحية على 80مم — الجدول بـ5 أعمدة كان بيتقص عند
        42 حرف (الكمية والتاريخ كانوا بيضيعوا). كل تشغيلة سطرين قصيرين."""
        W = 42
        out = [(pharmacy or "")[:W], (title or "")[:W], report_tools._stamp(), "-" * W]
        for r in rows:
            name, batch, expiry, qty, status = (list(r) + [""] * 5)[:5]
            out.append(("%s — %s" % (status, name))[:W])
            out.append(("تشغيلة %s | %s | %s وحدة" % (batch or "-", expiry or "-", qty))[:W])
        out.append("-" * W)
        for k, v in (totals or []):
            out.append(("%s: %s" % (k, v))[:W])
        return out

    def show_expiry(self):
        """v6.62: تنبيهات الصلاحية — منتهية / خلال 3 شهور / خلال 6 شهور، وطباعة القائمة."""
        bands = self.db.expiry_report()
        near_d, far_d = bands["near_days"], bands["far_days"]
        # v6.63: سطر واحد طويل كان بيلف وحش في أول الديالوج — بقى 3 سطور قصيرة
        lines = [
            "منتهية (اعزلها ولا تبعها): %d تشغيلة" % len(bands["expired"]),
            "تنتهي خلال %d يوم: %d تشغيلة" % (near_d, len(bands["near"])),
            "تنتهي خلال %d يوم: %d تشغيلة" % (far_d, len(bands["far"])),
        ]
        for key, title in (("expired", "منتهية — اعزلها ولا تبعها"),
                           ("near", "تنتهي خلال %d يوم" % near_d),
                           ("far", "تنتهي بين %d و%d يوم" % (near_d, far_d))):
            if not bands[key]:
                continue
            lines.append("\n%s (%d):" % (title, len(bands[key])))
            for b in bands[key][:40]:
                lines.append("- %s — تشغيلة %s تنتهي %s، الكمية %s وحدة" % (
                    b["trade_en"], b["batch_no"], ar_date(b["expiry"]), b["qty_units"]))
            if len(bands[key]) > 40:
                lines.append("… و%d أخرى — استخدم الطباعة للقائمة الكاملة." % (len(bands[key]) - 40))
        if not (bands["expired"] or bands["near"] or bands["far"]):
            lines.append("\nلا توجد أصناف قريبة الانتهاء")

        def _print_all():
            self._expiry_print("تنبيهات الصلاحية", self._expiry_rows(bands))

        def _print_week():
            # v6.63: الفلتر بقى على تاريخ الانتهاء الأصلي (ISO) مش على الخانة
            # المنسّقة — كان بيقارن «11/11/2026» بـ«2026-12-08» فكان بيدخّل
            # كل التشغيلات في قائمة الأسبوع. والترتيب بالأقرب انتهاءً.
            rows = self._expiry_week_rows(bands, days=7)
            if not rows:
                messagebox.showinfo("تنبيه", "لا يوجد شيء ينتهي هذا الأسبوع", parent=self)
                return
            self._expiry_print("قائمة صلاحية الأسبوع", rows)

        messagebox.TextViewerDialog(
            self, "تنبيهات الصلاحية", "\n".join(lines), width=780,
            extra_buttons=[("طباعة كل القائمة", _print_all, False),
                           ("طباعة قائمة الأسبوع", _print_week, True)],
        ).exec()

    def export_drugs(self):
        path = messagebox.get_save_filename(parent=self, initialfile="drugs_export.csv", filetypes=[("CSV", "*.csv")])
        if not path:
            return
        n = self.db.export_drugs_csv(path)
        messagebox.showinfo("تم", "تم تصدير %d صنف إلى:\n%s" % (n, path), parent=self)

    # =========================================================================
    # Purchases & Suppliers (Tab 3)
    # =========================================================================
    def build_purchases(self, outer=None):
        container = outer or self._tab_widgets[3]
        outer_lay = QVBoxLayout(container)
        outer_lay.setContentsMargins(0, 0, 0, 0)
        scroll, _inner, tab = ui_theme.make_scroll_page("purInner")
        outer_lay.addWidget(scroll)

        _hdr, _ = ui_theme.page_header(
            "المشتريات والموردون",
            "سجّل فاتورة المورد بالتشغيلة وتاريخ الانتهاء ليصل المخزون بالأسعار الجديدة.",
        )
        tab.addWidget(_hdr)

        top_card = CardWidget()
        top_v = QVBoxLayout(top_card)
        top_v.setContentsMargins(12, 10, 12, 10)
        top_v.setSpacing(8)

        r1 = QHBoxLayout()
        r1.setSpacing(6)
        r1.addWidget(StrongBodyLabel("المورد:"))
        self.cb_supplier = ComboBox()
        self.cb_supplier.setMinimumWidth(140)
        sups = [s["name"] for s in self.db.suppliers()]
        self.cb_supplier.addItems(sups)
        r1.addWidget(self.cb_supplier)

        r1.addWidget(BodyLabel("رقم المورد #:"))
        self.e_sup_id = LineEdit()
        self.e_sup_id.setFixedWidth(70)
        r1.addWidget(self.e_sup_id)
        b_sid = PushButton("🔎")
        b_sid.clicked.connect(self.supplier_id_search)
        r1.addWidget(b_sid)

        for lbl, fn in [
            ("➕ مورد جديد", self.add_supplier_dialog),
            ("💰 دفع للمورد", self.pay_supplier_dialog),
            ("↩️ مرتجع مشتريات", self.purchase_return_dialog),
        ]:
            b = PushButton(lbl)
            b.clicked.connect(fn)
            r1.addWidget(b)

        r1.addWidget(BodyLabel("رقم الفاتورة:"))
        self.e_pur_inv = LineEdit()
        self.e_pur_inv.setFixedWidth(120)
        r1.addWidget(self.e_pur_inv)

        r1.addWidget(BodyLabel("المدفوع:"))
        self.e_pur_paid = LineEdit()
        self.e_pur_paid.setText("0")
        self.e_pur_paid.setFixedWidth(95)
        r1.addWidget(self.e_pur_paid)
        r1.addStretch(1)
        top_v.addLayout(r1)

        r2 = QHBoxLayout()
        r2.setSpacing(10)
        self.btn_pur_save_top = PrimaryPushButton("💾 حفظ فاتورة الشراء وتحديث المخزون")
        self.btn_pur_save_top.clicked.connect(self.pur_save)
        r2.addWidget(self.btn_pur_save_top)
        b_photo = PushButton("📷 من صورة فاتورة")
        b_photo.clicked.connect(self.invoice_photo_intake)
        r2.addWidget(b_photo)
        self.lbl_pur_total_top = QLabel("إجمالي فاتورة الشراء: 0.00 ج.م")
        self.lbl_pur_total_top.setFont(ui_theme.qfont(14, bold=True))
        self.lbl_pur_total_top.setStyleSheet(f"color: {self.pal['success']}; background: transparent;")
        r2.addWidget(self.lbl_pur_total_top)
        r2.addStretch(1)
        top_v.addLayout(r2)
        tab.addWidget(top_card)

        mid_card = CardWidget()
        mid = QVBoxLayout(mid_card)
        mid.setContentsMargins(12, 12, 12, 12)
        mid.setSpacing(8)
        mid.addWidget(StrongBodyLabel("ابحث عن صنف لإضافته للفاتورة:"))

        srow = QHBoxLayout()
        self.e_pur_search = SearchLineEdit()
        self.e_pur_search.setPlaceholderText("بحث عن صنف...")
        self.e_pur_search.textChanged.connect(lambda _t: self._debounce("pur_search", 120, self.pur_search_refresh))
        self.e_pur_search.returnPressed.connect(self.pur_search_refresh)
        srow.addWidget(self.e_pur_search, 1)
        b_ps = PushButton("بحث")
        b_ps.clicked.connect(self.pur_search_refresh)
        srow.addWidget(b_ps)
        mid.addLayout(srow)

        self.list_pur = self.make_drug_search_tree(min_height=190)
        mid.addWidget(self.list_pur)

        frow1 = QHBoxLayout()
        frow1.setSpacing(8)
        for lbl, var, w in [("عدد العلب:", "qty", 90), ("سعر شراء العلبة:", "buy", 110), ("سعر بيع العلبة (اختياري):", "sell", 110)]:
            frow1.addWidget(BodyLabel(lbl))
            ent = LineEdit()
            ent.setFixedWidth(w)
            frow1.addWidget(ent)
            setattr(self, "e_pur_" + var, ent)
        for lbl, var, w in [("رقم التشغيلة:", "batch", 120), ("الصلاحية (YYYY-MM-DD):", "exp", 120)]:
            frow1.addWidget(BodyLabel(lbl))
            ent = LineEdit()
            ent.setFixedWidth(w)
            frow1.addWidget(ent)
            setattr(self, "e_pur_" + var, ent)
        frow1.addStretch(1)
        self.e_pur_qty.setText("1")
        self.e_pur_exp.setText("2027-12-31")
        mid.addLayout(frow1)

        b_add_ln = PrimaryPushButton("➕ إضافة السطر لفاتورة الشراء")
        b_add_ln.clicked.connect(self.pur_add_line)
        mid.addWidget(b_add_ln, 0, Qt.AlignLeft)

        self.tree_pur = TableWidget()
        ui_theme.configure_table(self.tree_pur, ("الصنف", "عدد العلب", "سعر الشراء", "الإجمالي"), (300, 110, 140, 150), stretch_cols=(0,), min_height=200)
        self.tree_pur.cellDoubleClicked.connect(lambda _r, _c: self.pur_edit_line())
        mid.addWidget(self.tree_pur, 1)

        pb_row = QHBoxLayout()
        self.btn_pur_edit_line = PushButton("✏️ تعديل السطر المحدد")
        self.btn_pur_edit_line.clicked.connect(self.pur_edit_line)
        pb_row.addWidget(self.btn_pur_edit_line)
        self.btn_pur_delete_line = PushButton("🗑 حذف السطر المحدد")
        self.btn_pur_delete_line.setStyleSheet(f"color: {self.pal['danger']}; font-weight: bold;")
        self.btn_pur_delete_line.clicked.connect(self.pur_delete_line)
        pb_row.addWidget(self.btn_pur_delete_line)
        pb_row.addStretch(1)
        self.lbl_pur_total = QLabel("إجمالي فاتورة الشراء: 0.00 ج.م")
        self.lbl_pur_total.setFont(ui_theme.qfont(14, bold=True))
        self.lbl_pur_total.setStyleSheet(f"color: {self.pal['success']}; background: transparent;")
        pb_row.addWidget(self.lbl_pur_total)
        b_save_bot = PrimaryPushButton("💾 حفظ فاتورة الشراء وتحديث المخزون")
        b_save_bot.clicked.connect(self.pur_save)
        pb_row.addWidget(b_save_bot)
        mid.addLayout(pb_row)
        tab.addWidget(mid_card, 1)

        self.pur_search_refresh()

    def invoice_photo_intake(self):
        import invoice_intake_ui
        invoice_intake_ui.open_invoice_intake(self)

    def pur_search_refresh(self):
        if not hasattr(self, "list_pur"):
            return
        q = self.e_pur_search.text() if hasattr(self, "e_pur_search") else ""
        self.pur_results = self.db.search_drugs(q, limit=40)
        self.list_pur.fill(self.pur_results)

    def pur_validate_line(self, qty_raw, buy_raw, sell_raw, expiry_raw):
        try:
            qty = strict_float(qty_raw, "عدد العلب")
        except ValueError as e:
            return None, None, None, None, str(e)
        if qty is None or qty <= 0 or qty != int(qty):
            return None, None, None, None, "عدد العلب يجب أن يكون عدداً صحيحاً أكبر من صفر"
        try:
            buy = strict_float(buy_raw, "سعر الشراء")
        except ValueError as e:
            return None, None, None, None, str(e)
        if buy is None or buy <= 0:
            return None, None, None, None, "أدخل سعر شراء أكبر من صفر"
        sell_txt = str(sell_raw or "").strip()
        sell = None
        if sell_txt:
            try:
                sell = strict_float(sell_txt, "سعر البيع")
            except ValueError as e:
                return None, None, None, None, str(e)
            if sell is None or sell < 0:
                return None, None, None, None, "سعر البيع غير صالح"
        expiry = str(expiry_raw or "").strip() or "2027-12-31"
        try:
            exp_date = datetime.strptime(expiry, "%Y-%m-%d").date()
        except Exception:
            return None, None, None, None, "تاريخ الصلاحية غير صالح — استخدم الصيغة YYYY-MM-DD"
        if exp_date < date.today():
            return None, None, None, None, "تاريخ الصلاحية في الماضي — لا يمكن استلام تشغيلة منتهية"
        return int(qty), buy, sell, expiry, None

    def pur_refresh_table(self):
        if not hasattr(self, "tree_pur"):
            return
        rows = []
        total = 0.0
        for line in self.purchase_lines:
            rows.append((
                line["drug"]["trade_en"],
                line["qty_boxes"],
                money(line["buy_price"]),
                money(line["qty_boxes"] * line["buy_price"]),
            ))
            total += line["qty_boxes"] * line["buy_price"]
        ui_theme.set_table_rows(self.tree_pur, rows)
        txt = "إجمالي فاتورة الشراء: %s" % money(total)
        self.lbl_pur_total.setText(txt)
        if hasattr(self, "lbl_pur_total_top"):
            self.lbl_pur_total_top.setText(txt)

    def pur_selected_line_index(self):
        return ui_theme.selected_row_index(self.tree_pur)

    def pur_add_line(self):
        d = self.list_pur.selected_drug()
        if not d:
            messagebox.showinfo("تنبيه", "اختر صنفاً أولاً", parent=self)
            return
        qty, buy, sell, expiry, err = self.pur_validate_line(
            self.e_pur_qty.text(), self.e_pur_buy.text(), self.e_pur_sell.text(), self.e_pur_exp.text()
        )
        if err:
            messagebox.showerror("خطأ", err, parent=self)
            return
        batch = self.e_pur_batch.text().strip() or "B-%s" % date.today().isoformat()
        for line in self.purchase_lines:
            if (
                line["drug"]["id"] == d["id"]
                and line["batch_no"] == batch
                and line["expiry"] == expiry
                and line["buy_price"] == buy
                and line.get("sell_price") == sell
            ):
                line["qty_boxes"] += qty
                self.pur_refresh_table()
                messagebox.showinfo(
                    "تم الدمج",
                    "الصنف موجود بالفعل في الفاتورة بنفس التشغيلة والأسعار — تمت إضافة الكمية للسطر الموجود (أصبح %s علبة)."
                    % line["qty_boxes"],
                    parent=self,
                )
                return
        self.purchase_lines.append({
            "drug": d, "qty_boxes": qty, "buy_price": buy,
            "sell_price": sell, "batch_no": batch, "expiry": expiry,
        })
        self.pur_refresh_table()

    def pur_delete_line(self):
        idx = self.pur_selected_line_index()
        if idx is None:
            messagebox.showinfo("تنبيه", "اختر سطراً من جدول الفاتورة أولاً", parent=self)
            return
        del self.purchase_lines[idx]
        self.pur_refresh_table()

    def pur_edit_line(self):
        idx = self.pur_selected_line_index()
        if idx is None:
            messagebox.showinfo("تنبيه", "اختر سطراً من جدول الفاتورة أولاً", parent=self)
            return
        line = self.purchase_lines[idx]
        win = QDialog(self)
        win.setWindowTitle("تعديل سطر فاتورة الشراء — %s" % line["drug"]["trade_en"])
        win.setLayoutDirection(Qt.RightToLeft)
        win.setStyleSheet(ui_theme.window_qss())
        lay = QVBoxLayout(win)
        lay.setContentsMargins(16, 14, 16, 14)
        lay.setSpacing(8)
        fields = {}
        for key, lbl, val in [
            ("qty", "عدد العلب:", str(int(line["qty_boxes"]))),
            ("buy", "سعر شراء العلبة:", str(line["buy_price"])),
            ("sell", "سعر بيع العلبة (اختياري):", "" if line.get("sell_price") is None else str(line["sell_price"])),
            ("batch", "رقم التشغيلة:", str(line["batch_no"])),
            ("exp", "تاريخ الصلاحية (YYYY-MM-DD):", str(line["expiry"])),
        ]:
            lay.addWidget(CaptionLabel(lbl))
            ent = LineEdit()
            ent.setText(val)
            lay.addWidget(ent)
            fields[key] = ent

        def save_edit():
            qty, buy, sell, expiry, err = self.pur_validate_line(
                fields["qty"].text(), fields["buy"].text(), fields["sell"].text(), fields["exp"].text()
            )
            if err:
                messagebox.showerror("خطأ", err, parent=win)
                return
            line["qty_boxes"] = qty
            line["buy_price"] = buy
            line["sell_price"] = sell
            line["batch_no"] = fields["batch"].text().strip() or line["batch_no"]
            line["expiry"] = expiry
            self.pur_refresh_table()
            win.accept()

        btns = QHBoxLayout()
        b_save = PrimaryPushButton("💾 حفظ التعديل")
        b_save.clicked.connect(save_edit)
        b_cancel = PushButton("إلغاء")
        b_cancel.clicked.connect(win.reject)
        btns.addWidget(b_save)
        btns.addWidget(b_cancel)
        lay.addLayout(btns)
        ui_theme.fit_dialog_widget(win, 420, 410)
        win.exec()

    def pur_save(self):
        if not self.purchase_lines:
            messagebox.showinfo("تنبيه", "لا توجد أسطر في فاتورة الشراء", parent=self)
            return
        name = self.cb_supplier.currentText().strip()
        sup = next((s for s in self.db.suppliers() if s["name"] == name), None)
        if not sup:
            messagebox.showerror("خطأ", "اختر مورد موجود أو أضف مورد جديد", parent=self)
            return
        inv_no = self.e_pur_inv.text().strip() or "PUR-%s" % date.today().isoformat()
        try:
            paid_amt = strict_float(self.e_pur_paid.text(), "المبلغ المدفوع للمورد")
            paid_amt = paid_amt if paid_amt is not None else 0.0
            pid, total = self.db.record_purchase(sup["id"], inv_no, self.purchase_lines, paid=paid_amt, user=self.username)
        except ValueError as e:
            messagebox.showerror("خطأ", str(e), parent=self)
            return
        messagebox.showinfo("تم", "تم حفظ فاتورة الشراء #%d\nالإجمالي: %s\nتم تحديث المخزون والأسعار" % (pid, money(total)), parent=self)
        self.purchase_lines = []
        self.pur_refresh_table()
        self.inv_refresh()
        self.pos_search_refresh()

    def supplier_id_search(self):
        raw = self.e_sup_id.text().strip().lstrip("#")
        if not raw:
            messagebox.showinfo("تنبيه", "اكتب رقم المورد أولاً (مثال: 12)", parent=self)
            return
        sup = self.db.get_supplier(raw)
        if not sup:
            messagebox.showinfo("المورد غير موجود", "لا يوجد مورد بالرقم #%s — راجع الرقم أو أضف مورد جديد" % raw, parent=self)
            return
        idx = self.cb_supplier.findText(sup["name"])
        if idx >= 0:
            self.cb_supplier.setCurrentIndex(idx)
        self.show_banner("المورد #%d: %s — دينه الحالي: %s" % (sup["id"], sup["name"], money(sup.get("balance") or 0)), "info")

    def add_supplier_dialog(self):
        name = messagebox.askstring("مورد جديد", "اسم المورد:", parent=self)
        if not name:
            return
        phone = messagebox.askstring("مورد جديد", "هاتف المورد (اختياري):", parent=self) or ""
        nid = self.db.add_supplier(name.strip(), phone)
        self.cb_supplier.clear()
        self.cb_supplier.addItems([s["name"] for s in self.db.suppliers()])
        idx = self.cb_supplier.findText(name.strip())
        if idx >= 0:
            self.cb_supplier.setCurrentIndex(idx)
        messagebox.showinfo("تم", "تمت إضافة المورد #%d" % nid, parent=self)

    def pay_supplier_dialog(self):
        name = self.cb_supplier.currentText().strip()
        sup = next((s for s in self.db.suppliers() if s["name"] == name), None)
        if not sup:
            messagebox.showinfo("تنبيه", "اختر مورد أولاً", parent=self)
            return
        amt = messagebox.askfloat(
            "دفع للمورد #%d" % sup["id"],
            "المبلغ المدفوع لـ %s (دينه الحالي: %s):" % (name, money(sup["balance"])),
            parent=self,
        )
        if amt is None or amt <= 0:
            return
        try:
            self.db.pay_supplier(sup["id"], amt, self.username)
        except ValueError as e:
            messagebox.showerror("خطأ", str(e), parent=self)
            return
        messagebox.showinfo("تم", "تم تسجيل الدفع", parent=self)

    def purchase_return_dialog(self):
        sups = self.db.suppliers()
        if not sups:
            messagebox.showinfo("تنبيه", "أضف مورد أولاً", parent=self)
            return
        win = QDialog(self)
        win.setWindowTitle("↩️ مرتجع مشتريات")
        win.setLayoutDirection(Qt.RightToLeft)
        win.setStyleSheet(ui_theme.window_qss())
        ui_theme.fit_dialog_widget(win, 640, 580)
        lay = QVBoxLayout(win)
        lay.setContentsMargins(16, 14, 16, 14)
        lay.setSpacing(8)

        lay.addWidget(CaptionLabel("المورد:"))
        cb_sup = ComboBox()
        cb_sup.addItems([s["name"] for s in sups])
        cur = self.cb_supplier.currentText().strip() if hasattr(self, "cb_supplier") else ""
        if cur:
            idx = cb_sup.findText(cur)
            if idx >= 0:
                cb_sup.setCurrentIndex(idx)
        lay.addWidget(cb_sup)

        lay.addWidget(CaptionLabel("ابحث عن الصنف:"))
        e_search = SearchLineEdit()
        lay.addWidget(e_search)
        lst = self.make_drug_search_tree(min_height=180)
        lay.addWidget(lst, 1)

        lay.addWidget(CaptionLabel("التشغيلة (اتركها فارغة = الأقرب انتهاءً أولاً FEFO):"))
        cb_batch = ComboBox()
        cb_batch.addItem("— الأقرب انتهاءً أولاً —")
        lay.addWidget(cb_batch)

        row = QHBoxLayout()
        row.addWidget(BodyLabel("الكمية:"))
        e_qty = LineEdit()
        e_qty.setText("1")
        e_qty.setFixedWidth(90)
        row.addWidget(e_qty)
        row.addWidget(BodyLabel("الوحدة:"))
        cb_unit = ComboBox()
        cb_unit.addItems(["box", "strip", "pill"])
        row.addWidget(cb_unit)
        row.addStretch(1)
        lay.addLayout(row)

        lay.addWidget(CaptionLabel("السبب (منتهي / قارب على الانتهاء / تالف):"))
        e_reason = LineEdit()
        e_reason.setText("منتهي الصلاحية")
        lay.addWidget(e_reason)

        state = {"batches": []}

        def refresh_drugs(_t=""):
            res = self.db.search_drugs(e_search.text(), limit=40)
            lst.fill(res)
            state["batches"] = []
            cb_batch.clear()
            cb_batch.addItem("— الأقرب انتهاءً أولاً —")

        def on_drug(*_):
            d = lst.selected_drug()
            if not d:
                return
            units = allowed_units(d)
            cb_unit.clear()
            cb_unit.addItems(units)
            if "box" in units:
                cb_unit.setCurrentText("box")
            state["batches"] = [b for b in self.db.batches_for(d["id"]) if b["qty_units"] > 0]
            vals = ["— الأقرب انتهاءً أولاً —"] + [
                "#%d • %s • انتهاء %s • %d وحدة • شراء %s/وحدة"
                % (b["id"], b["batch_no"] or "—", b["expiry"] or "بدون تاريخ", b["qty_units"], money(b["buy_price_unit"]))
                for b in state["batches"]
            ]
            cb_batch.clear()
            cb_batch.addItems(vals)

        e_search.textChanged.connect(refresh_drugs)
        lst.itemSelectionChanged.connect(on_drug)
        refresh_drugs()

        def do_save():
            d = lst.selected_drug()
            if not d:
                messagebox.showinfo("تنبيه", "اختر الصنف أولاً", parent=win)
                return
            name = cb_sup.currentText().strip()
            sup = next((s for s in sups if s["name"] == name), None)
            if not sup:
                messagebox.showerror("خطأ", "اختر مورد موجود", parent=win)
                return
            try:
                qty = float(e_qty.text())
            except ValueError:
                messagebox.showerror("خطأ", "كمية غير صالحة", parent=win)
                return
            if qty <= 0:
                messagebox.showerror("خطأ", "الكمية يجب أن تكون أكبر من صفر", parent=win)
                return
            unit = cb_unit.currentText()
            try:
                qty_units = units_for_qty(d, unit, qty)
            except Exception as ex:
                messagebox.showerror("خطأ", str(ex), parent=win)
                return
            batch_id = state["batches"][cb_batch.currentIndex() - 1]["id"] if cb_batch.currentIndex() > 0 else None
            reason = e_reason.text().strip()
            if not reason:
                messagebox.showerror("خطأ", "أدخل سبب المرتجع", parent=win)
                return
            try:
                rid, total = self.db.create_purchase_return(
                    sup["id"], d["id"], qty_units, unit=unit, reason=reason, cashier=self.username, batch_id=batch_id
                )
            except ValueError as e:
                messagebox.showerror("خطأ", str(e), parent=win)
                return
            sup_after = next(s for s in self.db.suppliers() if s["id"] == sup["id"])
            messagebox.showinfo(
                "تم",
                "تم تسجيل مرتجع المشتريات #%d\nالمبلغ: %s\nدين المورد الآن: %s" % (rid, money(total), money(sup_after["balance"])),
                parent=win,
            )
            win.accept()
            self.reports_refresh()

        btn = PrimaryPushButton("✅ اعتماد مرتجع المشتريات")
        btn.clicked.connect(do_save)
        lay.addWidget(btn)
        win.exec()

    # =========================================================================
    # Customers (Tab 4)
    # =========================================================================
    def build_customers(self, outer=None):
        container = outer or self._tab_widgets[4]
        outer_lay = QVBoxLayout(container)
        outer_lay.setContentsMargins(0, 0, 0, 0)
        scroll, _inner, tab = ui_theme.make_scroll_page("custInner")
        outer_lay.addWidget(scroll)

        _hdr, _ = ui_theme.page_header(
            "العملاء والحسابات",
            "ابحث عن عميل، سجّل دفعة، أو افتح كشف حسابه وسجل مشترياته.",
        )
        tab.addWidget(_hdr)

        top_card = CardWidget()
        top = QHBoxLayout(top_card)
        top.setContentsMargins(12, 10, 12, 10)
        top.setSpacing(8)
        top.addWidget(StrongBodyLabel("بحث:"))
        self.e_cust_search = SearchLineEdit()
        self.e_cust_search.setPlaceholderText("ابحث باسم العميل أو الهاتف...")
        self.e_cust_search.setMinimumWidth(150)
        self.e_cust_search.textChanged.connect(lambda _t: self._debounce("cust_search", 120, self.cust_refresh))
        self.e_cust_search.returnPressed.connect(self.cust_refresh)
        top.addWidget(self.e_cust_search, 1)

        b_add = PrimaryPushButton("➕ عميل جديد")
        b_add.clicked.connect(self.add_customer_dialog)
        b_pay = PushButton("💰 تسجيل دفعة على الحساب")
        b_pay.clicked.connect(self.customer_pay_dialog)
        b_hist = PushButton("📜 سجل مشتريات العميل")
        b_hist.clicked.connect(self.customer_history_dialog)
        b_led = PushButton("📊 كشف حساب")
        b_led.clicked.connect(self.customer_ledger_dialog)
        top.addWidget(b_add)
        top.addWidget(b_pay)
        top.addWidget(b_hist)
        top.addWidget(b_led)
        tab.addWidget(top_card)

        self.tree_cust = TableWidget()
        ui_theme.configure_table(self.tree_cust, ("#", "الاسم", "الهاتف", "حد الائتمان", "الدين الحالي (آجل)"), (60, 240, 160, 160, 180), stretch_cols=(1,), min_height=360)
        tab.addWidget(self.tree_cust, 1)
        self.cust_refresh()

    def cust_refresh(self):
        if not hasattr(self, "tree_cust"):
            return
        q = self.e_cust_search.text() if hasattr(self, "e_cust_search") else ""
        self.cust_rows = self.db.customers(q)
        ui_theme.set_table_rows(
            self.tree_cust,
            [(c["id"], c["name"], c["phone"], money(c["credit_limit"]), money(c["balance"])) for c in self.cust_rows],
        )

    def _selected_customer(self):
        idx = ui_theme.selected_row_index(self.tree_cust)
        if idx is None or idx >= len(self.cust_rows):
            messagebox.showinfo("تنبيه", "اختر عميل أولاً", parent=self)
            return None
        return self.cust_rows[idx]

    def add_customer_dialog(self):
        win = QDialog(self)
        win.setWindowTitle("عميل جديد")
        win.setLayoutDirection(Qt.RightToLeft)
        win.setStyleSheet(ui_theme.window_qss())
        lay = QVBoxLayout(win)
        lay.setContentsMargins(18, 14, 18, 14)
        lay.setSpacing(8)
        ents = {}
        for key, lbl in [("name", "الاسم *"), ("phone", "الهاتف"), ("limit", "حد الائتمان (ج.م)"), ("notes", "ملاحظات")]:
            lay.addWidget(CaptionLabel(lbl))
            e = LineEdit()
            if key == "limit":
                # v6.63: الحد الافتراضي من إعدادات الصيدلية بيتحط هنا كقيمة
                # مبدئية بس — بيتعدل قبل الحفظ، والعملاء القدام بحدّهم زي ما هو.
                _dl = safe_float(self.db.get_setting("credit_default_limit", "0"))
                if _dl > 0:
                    e.setText("%.2f" % _dl)
            lay.addWidget(e)
            ents[key] = e

        def save():
            if not ents["name"].text().strip():
                messagebox.showerror("خطأ", "الاسم مطلوب", parent=win)
                return
            self.db.add_customer(
                ents["name"].text().strip(),
                ents["phone"].text().strip(),
                safe_float(ents["limit"].text()),
                ents["notes"].text().strip(),
            )
            win.accept()
            self.cust_refresh()
            self._refresh_customer_combo()
            messagebox.showinfo("تم", "تمت إضافة العميل", parent=self)

        b = PrimaryPushButton("حفظ")
        b.clicked.connect(save)
        lay.addWidget(b)
        ui_theme.fit_dialog_widget(win, 400, 340)
        win.exec()

    def customer_pay_dialog(self):
        """v7.3: دفعة على الحساب — المبلغ + طريقة الدفع.

        الكاش بس هو اللي بيتحسب في درج الوردية. الكارت والمحفظة بيقلّلوا
        الدين وبيظهروا في الكشف، بس مش بيزوّدوا عدّ النقدية. الشاشة
        الافتراضي فيها «كاش» زي الأول، فلو الكاشير مش بيفتكر يختار حاجة
        السلوك ما اتغيّرش."""
        c = self._selected_customer()
        if not c:
            return
        win = QDialog(self)
        win.setWindowTitle("دفعة على الحساب: %s" % c["name"])
        win.setLayoutDirection(Qt.RightToLeft)
        win.setStyleSheet(ui_theme.window_qss())
        lay = QVBoxLayout(win)
        lay.setContentsMargins(16, 12, 16, 12)
        lay.setSpacing(8)
        lay.addWidget(CaptionLabel("الدين الحالي: %s" % money(c["balance"])))
        lay.addWidget(CaptionLabel("المبلغ المدفوع (ج.م):"))
        e_amt = LineEdit()
        e_amt.setPlaceholderText("%.2f" % float(c["balance"] or 0))
        lay.addWidget(e_amt)
        lay.addWidget(CaptionLabel("طريقة الدفع:"))
        cb_method = ComboBox()
        cb_method.addItem("كاش (بيتحسب في الدرج)", userData="cash")
        cb_method.addItem("كارت (مش بيتحسب في الدرج)", userData="card")
        cb_method.addItem("محفظة إلكترونية (مش بتتحسب في الدرج)", userData="wallet")
        cb_method.setCurrentIndex(0)
        lay.addWidget(cb_method)
        row = QHBoxLayout()
        row.setSpacing(8)
        b_ok = PrimaryPushButton("تسجيل الدفعة")
        b_no = PushButton("إلغاء")
        row.addWidget(b_ok)
        row.addWidget(b_no)
        lay.addLayout(row)

        def save():
            amt = safe_float(e_amt.text())
            if amt <= 0:
                messagebox.showerror("خطأ", "أدخل مبلغ أكبر من صفر", parent=win)
                return
            try:
                self.db.customer_pay(
                    c["id"], amt, self.username,
                    shift_id=self.current_shift["id"] if self.current_shift else None,
                    method=cb_method.currentData() or "cash")
            except ValueError as e:
                messagebox.showerror("خطأ", str(e), parent=win)
                return
            win.accept()

        b_ok.clicked.connect(save)
        b_no.clicked.connect(win.reject)
        ui_theme.fit_dialog_widget(win, 380, 250)
        if not win.exec():
            return
        self.cust_refresh()
        messagebox.showinfo("تم", "تم تسجيل الدفعة", parent=self)

    def customer_history_dialog(self):
        c = self._selected_customer()
        if not c:
            return
        rows = self.db.customer_history(c["id"])
        lines = ["سجل مشتريات %s (دين حالي: %s):\n" % (c["name"], money(c["balance"]))]
        for s in rows:
            lines.append("- %s | %s | %s | %s" % (s["invoice_no"], ar_date(s["date"]), money(s["total"]), s["status"]))
        if not rows:
            lines.append("لا توجد مشتريات مسجلة بعد.")
        messagebox.TextViewerDialog(self, "سجل مشتريات: %s" % c["name"], "\n".join(lines)).exec()

    def customer_ledger_dialog(self):
        """v6.63: كشف حساب العميل — كل حركة على الحساب برصيد جاري، مع مدى
        تواريخ وطباعة (A4 / مختصر / 80مم) وتصدير CSV. للقراءة بس: مش
        بيعدّل رصيد ولا بيعيد حسابه."""
        c = self._selected_customer()
        if not c:
            return
        win = QDialog(self)
        win.setWindowTitle("كشف حساب: %s" % c["name"])
        win.setLayoutDirection(Qt.RightToLeft)
        win.setStyleSheet(ui_theme.window_qss())
        lay = QVBoxLayout(win)
        lay.setContentsMargins(16, 12, 16, 12)
        lay.setSpacing(8)

        head = QHBoxLayout()
        head.setSpacing(6)
        head.addWidget(StrongBodyLabel("من:"))
        e_from = LineEdit()
        e_from.setPlaceholderText("يوم/شهر/سنة")
        e_from.setFixedWidth(130)
        head.addWidget(e_from)
        head.addWidget(StrongBodyLabel("إلى:"))
        e_to = LineEdit()
        e_to.setPlaceholderText("يوم/شهر/سنة")
        e_to.setFixedWidth(130)
        head.addWidget(e_to)
        b_show = PrimaryPushButton("اعرض")
        head.addWidget(b_show)
        head.addStretch(1)
        lay.addLayout(head)

        lbl = BodyLabel("")
        lbl.setWordWrap(True)
        lay.addWidget(lbl)

        tbl = TableWidget()
        # v6.63: عرض الأعمدة مضبوط على أطول قيمة فعلية (تاريخ 10 خانات،
        # «1,500.00 ج.م») — الأضيق من كده كان بيقص التاريخ والفلوس.
        ui_theme.configure_table(
            tbl, ("التاريخ", "الحركة", "المرجع", "مدين", "دائن", "الرصيد", "المستخدم"),
            (125, 150, 170, 130, 130, 140, 105), stretch_cols=(1, 2), min_height=300)
        lay.addWidget(tbl, 1)

        state = {"data": None}

        def _day(raw):
            raw = (raw or "").strip()
            if not raw:
                return None
            m = re.match(r"^(\d{1,2})[/-](\d{1,2})[/-](\d{4})$", raw)
            if m:
                d, mo, y = (int(x) for x in m.groups())
                try:
                    return date(y, mo, d).isoformat()
                except ValueError:
                    return None
            return raw[:10]

        def _kind_txt(r, warn_days):
            k = r["kind"]
            if k == "بيع آجل" and (r.get("date") or "")[:10]:
                cut = (date.today() - timedelta(days=warn_days)).isoformat()
                if r["date"][:10] < cut:
                    k += " (متأخر)"
            return k

        def refresh():
            try:
                data = self.db.customer_ledger(c["id"], _day(e_from.text()), _day(e_to.text()))
            except ValueError as e:
                messagebox.showerror("خطأ", str(e), parent=win)
                return
            state["data"] = data
            ui_theme.set_table_rows(tbl, [
                (ar_date(r["date"]), _kind_txt(r, data["warn_days"]), r["ref"] or "",
                 money(r["debit"]) if r["debit"] else "", money(r["credit"]) if r["credit"] else "",
                 money(r["balance"]), r["user"] or "")
                for r in data["rows"]])
            limit = data["credit_limit"]
            txt = "الدين الحالي: %s" % money(data["stored_balance"])
            if limit > 0:
                txt += "  •  حد الائتمان: %s  •  المتاح: %s" % (
                    money(limit), money(limit - data["stored_balance"]))
            else:
                txt += "  •  حد الائتمان: مفتوح (مفيش حد)"
            if abs(data["gap"]) >= 0.01:
                txt += "  •  فرق بين السجل والرصيد: %s — بيتعرض هنا ومش بيتم شطبه، راجع سجل الدفعات" % money(data["gap"])
            lbl.setText(txt)

        b_show.clicked.connect(refresh)

        def _rows_for_print(data):
            return [(ar_date(r["date"]), _kind_txt(r, data["warn_days"]), r["ref"] or "",
                     money(r["debit"]) if r["debit"] else "",
                     money(r["credit"]) if r["credit"] else "", money(r["balance"]))
                    for r in data["rows"]]

        def do_print():
            data = state["data"]
            if not data or not data["rows"]:
                messagebox.showinfo("تنبيه", "لا توجد حركات في المدى المختار", parent=win)
                return
            header = ("التاريخ", "الحركة", "المرجع", "مدين", "دائن", "الرصيد")
            totals = [("إجمالي المدين", money(data["total_debit"])),
                      ("إجمالي الدائن", money(data["total_credit"])),
                      ("الرصيد", money(data["closing"]))]
            self._choose_print_variant("كشف حساب — %s" % c["name"], header,
                                       _rows_for_print(data), totals,
                                       thermal=self._ledger_thermal)

        def do_csv():
            data = state["data"]
            if not data or not data["rows"]:
                messagebox.showinfo("تنبيه", "لا توجد حركات في المدى المختار", parent=win)
                return
            path = messagebox.get_save_filename(
                parent=win, initialfile="ledger_%s.csv" % c["id"],
                filetypes=[("CSV", "*.csv")])
            if not path:
                return
            try:
                with open(path, "w", encoding="utf-8-sig", newline="") as f:
                    w = csv.writer(f)
                    w.writerow(["التاريخ", "الحركة", "المرجع", "مدين", "دائن", "الرصيد", "المستخدم"])
                    for row in _rows_for_print(data):
                        w.writerow(list(row) + [""])
                    w.writerow([])
                    w.writerow(["إجمالي المدين", money(data["total_debit"])])
                    w.writerow(["إجمالي الدائن", money(data["total_credit"])])
                    w.writerow(["الرصيد", money(data["closing"])])
            except OSError as e:
                messagebox.showerror("خطأ", "تعذر حفظ الملف: %s" % e, parent=win)
                return
            messagebox.showinfo("تم", "تم تصدير كشف الحساب إلى:\n%s" % path, parent=win)

        btns = QHBoxLayout()
        b_pr = PushButton("🖨️ طباعة")
        b_pr.clicked.connect(do_print)
        b_csv = PushButton("📤 تصدير CSV")
        b_csv.clicked.connect(do_csv)
        b_close = PushButton("إغلاق")
        b_close.clicked.connect(win.accept)
        for b in (b_pr, b_csv):
            btns.addWidget(b)
        btns.addStretch(1)
        btns.addWidget(b_close)
        lay.addLayout(btns)

        refresh()
        ui_theme.fit_dialog_widget(win, 1010, 640)
        win.exec()

    def _ledger_thermal(self, title, header, rows, totals, subtitle, pharmacy):
        """v6.63: كشف الحساب على 80مم — حركتين سطرين لكل حركة بدل جدول
        6 أعمدة بيتقص عند 42 حرف."""
        W = 42
        out = [(pharmacy or "")[:W], (title or "")[:W], report_tools._stamp(), "-" * W]
        for r in rows:
            date, kind, ref, debit, credit, bal = (list(r) + [""] * 6)[:6]
            out.append(("%s  %s" % (date, kind))[:W])
            tail = "مدين %s | دائن %s | رصيد %s" % (debit or "-", credit or "-", bal)
            if ref:
                tail = "%s — %s" % (ref, tail)
            out.append(tail[:W])
        out.append("-" * W)
        for k, v in (totals or []):
            out.append(("%s: %s" % (k, v))[:W])
        return out

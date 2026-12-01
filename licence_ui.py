# -*- coding: utf-8 -*-
"""v6.93 — كارت الترخيص في شاشة الإعدادات (للمدير بس).

بيعرض كارت الإصدار كامل: اسم الصيدلية، تاريخ البداية، تاريخ النهاية،
والمفتاح اللي عليها — وبيسيب المدير يلصق مفتاح ويحفظه.

فيه كمان مفتاح «وقف البيع عند انتهاء الترخيص» — **مقفول افتراضياً**.
طول ما هو مقفول البرنامج بيعرض تحذير بس، ومفيش أي بيع بيتوقف في أي
مكان. لما يتشغّل: البيع الجديد وطلبات الدليفري الجديدة بس هي اللي
بتتوقف بعد التحذير وفترة السماح؛ القراءة والتقارير والنسخ والمرتجعات
والتعديل والطباعة مفتوحين دايماً.
"""
import licensing


def build_licence_card(db, base=None):
    """كارت جاهز يتحط في صفحة الإعدادات. بيرجع QWidget."""
    from PySide6.QtWidgets import QHBoxLayout, QVBoxLayout
    from qfluentwidgets import (CardWidget, CheckBox, StrongBodyLabel,
                                CaptionLabel, LineEdit, PrimaryPushButton)

    card = CardWidget()
    lay = QVBoxLayout(card)
    lay.setContentsMargins(14, 12, 14, 12)
    lay.setSpacing(6)
    # v6.95: من غير إيموجي — الإيموجي كان بيطلع مربع فاضي في بعض الخطوط.
    lay.addWidget(StrongBodyLabel("الترخيص"))
    state_lbl = CaptionLabel("")
    state_lbl.setWordWrap(True)
    info_lbl = CaptionLabel("")
    info_lbl.setWordWrap(True)
    dates_lbl = CaptionLabel("")
    dates_lbl.setWordWrap(True)
    lay.addWidget(state_lbl)
    lay.addWidget(info_lbl)
    lay.addWidget(dates_lbl)
    lay.addWidget(CaptionLabel("الصق مفتاح الترخيص اللي وصلك للصيدلية دي:"))
    row = QHBoxLayout()
    key_edit = LineEdit()
    key_edit.setPlaceholderText("PHL1-...")
    btn = PrimaryPushButton("حفظ المفتاح")
    row.addWidget(key_edit, 1)
    row.addWidget(btn)
    lay.addLayout(row)
    msg = CaptionLabel("")
    msg.setWordWrap(True)
    lay.addWidget(msg)

    chk = CheckBox("وقف البيع الجديد عند انتهاء الترخيص")
    chk.setToolTip("مقفول افتراضياً. طول ما هو مقفول: تحذير بس، ومفيش بيع بيتوقف.")
    lay.addWidget(chk)
    hint = CaptionLabel(
        "مقفول افتراضياً على كل الأجهزة. التقارير والنسخ والمرتجعات "
        "والتعديل والطباعة مش بتتوقف أبداً — البيع الجديد وطلبات "
        "الدليفري الجديدة بس.")
    hint.setWordWrap(True)
    lay.addWidget(hint)

    state = {"loading": True}

    def refresh():
        st = licensing.effective(db, base=base)
        state_lbl.setText(licensing.message_for(st["state"], st["days_left"],
                                                st["pharmacy"]))
        if st.get("pharmacy"):
            info_lbl.setText("الصيدلية: %s" % st["pharmacy"])
            dates_lbl.setText("من %s إلى %s" % (st.get("start", ""), st.get("end", "")))
        else:
            info_lbl.setText("مفيش مفتاح على الجهاز ده.")
            dates_lbl.setText("")
        state["loading"] = True
        chk.setChecked(licensing.enforce_enabled(db))
        state["loading"] = False

    def save():
        try:
            payload = licensing.apply_key(db, key_edit.text(), base=base)
        except Exception as exc:
            msg.setText(str(exc) or "المفتاح مش مقبول")
            return
        msg.setText("اتحفظ مفتاح %s — ينتهي %s"
                    % (payload.get("pharmacy", ""), payload.get("end", "")))
        key_edit.clear()
        refresh()

    def toggle(on):
        if state["loading"]:
            return
        licensing.set_enforce(db, bool(on))
        msg.setText("وقف البيع الجديد عند انتهاء الترخيص: %s"
                    % ("مشغّل" if on else "مقفول"))

    btn.clicked.connect(save)
    chk.stateChanged.connect(toggle)
    refresh()
    return card

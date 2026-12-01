# -*- coding: utf-8 -*-
"""v6.92 — كارت الترخيص في شاشة الإعدادات (للمدير بس).

بيعرض حالة الترخيص بالعربي، وبيسمح بلصق مفتاح وحفظه. مفيش أي حجب هنا:
لو الترخيص خلص، البرنامج بيفضل شغال — الحجب هييجي في إصدار بعده.
"""
import licensing


def build_licence_card(db, base=None):
    """كارت جاهز يتحط في صفحة الإعدادات. بيرجع QWidget."""
    from PySide6.QtWidgets import QHBoxLayout, QVBoxLayout
    from qfluentwidgets import (CardWidget, StrongBodyLabel, CaptionLabel,
                                LineEdit, PrimaryPushButton)

    card = CardWidget()
    lay = QVBoxLayout(card)
    lay.setContentsMargins(14, 12, 14, 12)
    lay.setSpacing(6)
    lay.addWidget(StrongBodyLabel("🔑 الترخيص"))
    state_lbl = CaptionLabel("")
    state_lbl.setWordWrap(True)
    info_lbl = CaptionLabel("")
    info_lbl.setWordWrap(True)
    lay.addWidget(state_lbl)
    lay.addWidget(info_lbl)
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

    def refresh():
        st = licensing.status(db, base=base)
        state_lbl.setText(licensing.message_for(st["state"], st["days_left"],
                                                st["pharmacy"]))
        if st.get("pharmacy"):
            info_lbl.setText("الصيدلية: %s — ينتهي: %s" % (st["pharmacy"], st["end"]))
        else:
            info_lbl.setText("")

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

    btn.clicked.connect(save)
    refresh()
    return card

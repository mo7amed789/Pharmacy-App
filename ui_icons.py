# -*- coding: utf-8 -*-
"""أيقونات مرسومة بـ QPainter بدل الإيموجي (v6.47).

الإيموجي في أزرار البرنامج كان بيتعرض على ويندوز كـ"مربعات ملوّنة" أو
رموز غلط حسب نسخة الخطوط. هنا كل أيقونة مرسومة بالكود بنفس الشكل على أي
جهاز، وبألوان الثيم الحالية.

الاستخدام:
    from ui_icons import icon_for, decorate_button
    btn.setIcon(icon_for("trash", "#e5534b"))
    decorate_button(btn)          # يشيل الإيموجي من النص ويحط أيقونة مرسومة
"""
import math
import re

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QIcon, QPainter, QPainterPath, QPen, QPixmap

# إيموجي -> اسم أيقونة مرسومة
EMOJI_ICONS = {
    "🗑": "trash", "🗑️": "trash",
    "🎟": "ticket", "🎟️": "ticket", "🏷": "tag", "🏷️": "tag",
    "⏸": "pause", "⏸️": "pause", "⏯": "pause", "⏯️": "pause",
    "✅": "check", "✔": "check", "✔️": "check", "☑": "check", "☑️": "check",
    "➕": "plus", "＋": "plus",
    "🖨": "print", "🖨️": "print",
    "📊": "chart", "📈": "chart", "📉": "chart",
    "🔍": "search", "🔎": "search",
    "🔄": "refresh", "🔁": "refresh",
    "⬇": "download", "⬇️": "download", "⤓": "download",
    "⬆": "upload", "⬆️": "upload",
    "💾": "save", "📥": "save",
    "⚠": "warning", "⚠️": "warning",
    "🕐": "clock", "⏱": "clock", "⏱️": "clock", "⏰": "clock",
    "🧾": "receipt", "📄": "doc", "📃": "doc",
    "☁": "cloud", "☁️": "cloud",
    "📱": "phone", "🖥": "monitor", "🖥️": "monitor",
    "👤": "user", "👥": "user",
    "🚪": "logout", "⚙": "gear", "⚙️": "gear",
    "📦": "box", "💰": "money", "💵": "money",
    "✏": "edit", "✏️": "edit",
    "❌": "close", "✖": "close", "✖️": "close",
    "📅": "calendar", "🔔": "bell", "📌": "pin", "🔗": "link",
    "🛒": "cart", "🛍": "cart", "🛍️": "cart", "🧺": "box",
    "🧮": "calculator", "🏥": "cross", "💊": "pill", "🩺": "cross",
    "📤": "upload", "📋": "doc", "🗂": "doc", "🗂️": "doc",
    "🚀": "rocket", "🛡": "shield", "🛡️": "shield", "🔒": "lock",
    "🔓": "unlock", "🌙": "moon", "☀": "sun", "☀️": "sun",
    "🔠": "text", "🎨": "palette", "🧹": "broom", "♻": "refresh", "♻️": "refresh",
    "⏹": "stop", "⏹️": "stop", "▶": "play", "▶️": "play",
    "🔧": "gear", "🛠": "gear", "🛠️": "gear",
    "❓": "help", "ℹ": "info", "ℹ️": "info",
}

# أي إيموجي آخر يتشال من نص الزر من غير أيقونة، عشان مايبانش كمربع
_EMOJI_RE = re.compile(
    "[\U0001F000-\U0001FAFF\U00002600-\U000027BF\U0001F1E6-\U0001F1FF"
    "\U00002190-\U000021FF\U00002300-\U000023FF\U000025A0-\U000025FF"
    "\U00002B00-\U00002BFF"
    "\uFE0F\u20E3]+"
)


def strip_emoji(text):
    """نص الزر بدون إيموجي، وبمسافات نظيفة."""
    out = _EMOJI_RE.sub("", str(text or ""))
    return re.sub(r"\s{2,}", " ", out).strip()


def emoji_key(text):
    """أول إيموجي معروف في النص -> اسم الأيقونة (أو "")."""
    s = str(text or "")
    for ch in s:
        if ch in EMOJI_ICONS:
            return EMOJI_ICONS[ch]
    for pair, name in EMOJI_ICONS.items():
        if pair in s:
            return name
    return ""


def _pen(painter, color, width=1.7):
    pen = QPen(QColor(color))
    pen.setWidthF(width)
    pen.setCapStyle(Qt.RoundCap)
    pen.setJoinStyle(Qt.RoundJoin)
    painter.setPen(pen)
    painter.setBrush(Qt.NoBrush)


# الأسماء اللي عندها رسم فعلي. أي اسم تاني مايتحطّش كأيقونة فاضية.
_DRAWN = {
    "trash", "ticket", "pause", "play", "check", "plus", "close", "print",
    "chart", "calculator", "search", "refresh", "download", "upload", "save",
    "box", "warning", "clock", "receipt", "doc", "cloud", "phone", "monitor",
    "user", "gear", "broom", "logout", "money", "edit", "calendar", "cross",
    "tag", "stop", "cart", "pill", "bell", "lock", "help", "info",
}


def _draw(name, p, w, h, color):
    """يرسم الأيقونة داخل مربع w×h. كل المسارات نسبية للحجم."""
    if name not in _DRAWN:
        return False
    _pen(p, color)
    cx, cy = w / 2.0, h / 2.0
    if name == "trash":
        p.drawLine(QPointF(w * 0.28, h * 0.28), QPointF(w * 0.72, h * 0.28))
        p.drawLine(QPointF(w * 0.40, h * 0.28), QPointF(w * 0.42, h * 0.20))
        p.drawLine(QPointF(w * 0.42, h * 0.20), QPointF(w * 0.58, h * 0.20))
        p.drawLine(QPointF(w * 0.58, h * 0.20), QPointF(w * 0.60, h * 0.28))
        p.drawRoundedRect(QRectF(w * 0.33, h * 0.30, w * 0.34, h * 0.48), 2, 2)
        p.drawLine(QPointF(w * 0.44, h * 0.38), QPointF(w * 0.44, h * 0.70))
        p.drawLine(QPointF(w * 0.56, h * 0.38), QPointF(w * 0.56, h * 0.70))
    elif name == "ticket":
        path = QPainterPath()
        path.moveTo(w * 0.20, h * 0.32)
        path.lineTo(w * 0.80, h * 0.32)
        path.lineTo(w * 0.80, h * 0.44)
        path.arcTo(QRectF(w * 0.72, h * 0.40, w * 0.16, h * 0.16), 90, -180)
        path.lineTo(w * 0.80, h * 0.68)
        path.lineTo(w * 0.20, h * 0.68)
        path.lineTo(w * 0.20, h * 0.56)
        path.arcTo(QRectF(w * 0.12, h * 0.40, w * 0.16, h * 0.16), 270, 180)
        path.closeSubpath()
        p.drawPath(path)
        p.drawLine(QPointF(w * 0.62, h * 0.42), QPointF(w * 0.62, h * 0.58))
    elif name == "pause":
        p.setBrush(QColor(color))
        p.drawRoundedRect(QRectF(w * 0.34, h * 0.26, w * 0.11, h * 0.48), 1.5, 1.5)
        p.drawRoundedRect(QRectF(w * 0.55, h * 0.26, w * 0.11, h * 0.48), 1.5, 1.5)
    elif name == "play":
        p.setBrush(QColor(color))
        path = QPainterPath()
        path.moveTo(w * 0.36, h * 0.24)
        path.lineTo(w * 0.74, h * 0.50)
        path.lineTo(w * 0.36, h * 0.76)
        path.closeSubpath()
        p.drawPath(path)
    elif name == "check":
        path = QPainterPath()
        path.moveTo(w * 0.24, h * 0.54)
        path.lineTo(w * 0.42, h * 0.72)
        path.lineTo(w * 0.78, h * 0.30)
        p.drawPath(path)
    elif name == "plus":
        p.drawLine(QPointF(cx, h * 0.24), QPointF(cx, h * 0.76))
        p.drawLine(QPointF(w * 0.24, cy), QPointF(w * 0.76, cy))
    elif name == "close":
        p.drawLine(QPointF(w * 0.28, h * 0.28), QPointF(w * 0.72, h * 0.72))
        p.drawLine(QPointF(w * 0.72, h * 0.28), QPointF(w * 0.28, h * 0.72))
    elif name == "print":
        p.drawRoundedRect(QRectF(w * 0.22, h * 0.40, w * 0.56, h * 0.28), 2, 2)
        p.drawRect(QRectF(w * 0.34, h * 0.20, w * 0.32, h * 0.20))
        p.drawRect(QRectF(w * 0.34, h * 0.60, w * 0.32, h * 0.20))
    elif name in ("chart", "calculator"):
        p.drawLine(QPointF(w * 0.24, h * 0.76), QPointF(w * 0.76, h * 0.76))
        p.drawLine(QPointF(w * 0.34, h * 0.76), QPointF(w * 0.34, h * 0.46))
        p.drawLine(QPointF(w * 0.50, h * 0.76), QPointF(w * 0.50, h * 0.30))
        p.drawLine(QPointF(w * 0.66, h * 0.76), QPointF(w * 0.66, h * 0.56))
    elif name == "search":
        p.drawEllipse(QRectF(w * 0.24, h * 0.22, w * 0.38, h * 0.38))
        p.drawLine(QPointF(w * 0.60, h * 0.60), QPointF(w * 0.78, h * 0.78))
    elif name == "refresh":
        p.drawArc(QRectF(w * 0.24, h * 0.24, w * 0.52, h * 0.52), 40 * 16, 280 * 16)
        path = QPainterPath()
        path.moveTo(w * 0.66, h * 0.18)
        path.lineTo(w * 0.74, h * 0.30)
        path.lineTo(w * 0.60, h * 0.32)
        p.setBrush(QColor(color))
        p.drawPath(path)
    elif name in ("download", "upload"):
        up = name == "upload"
        y1, y2 = (h * 0.28, h * 0.62) if up else (h * 0.28, h * 0.62)
        p.drawLine(QPointF(cx, y1), QPointF(cx, y2))
        if up:
            p.drawLine(QPointF(cx, y1), QPointF(cx - w * 0.13, y1 + h * 0.14))
            p.drawLine(QPointF(cx, y1), QPointF(cx + w * 0.13, y1 + h * 0.14))
        else:
            p.drawLine(QPointF(cx, y2), QPointF(cx - w * 0.13, y2 - h * 0.14))
            p.drawLine(QPointF(cx, y2), QPointF(cx + w * 0.13, y2 - h * 0.14))
        p.drawLine(QPointF(w * 0.26, h * 0.76), QPointF(w * 0.74, h * 0.76))
    elif name in ("save", "box"):
        p.drawRoundedRect(QRectF(w * 0.24, h * 0.22, w * 0.52, h * 0.56), 2, 2)
        p.drawLine(QPointF(w * 0.36, h * 0.22), QPointF(w * 0.36, h * 0.44))
        p.drawLine(QPointF(w * 0.36, h * 0.44), QPointF(w * 0.64, h * 0.44))
        p.drawLine(QPointF(w * 0.64, h * 0.44), QPointF(w * 0.64, h * 0.22))
    elif name == "warning":
        path = QPainterPath()
        path.moveTo(cx, h * 0.20)
        path.lineTo(w * 0.80, h * 0.78)
        path.lineTo(w * 0.20, h * 0.78)
        path.closeSubpath()
        p.drawPath(path)
        p.drawLine(QPointF(cx, h * 0.40), QPointF(cx, h * 0.58))
        p.setBrush(QColor(color))
        p.drawEllipse(QPointF(cx, h * 0.67), w * 0.025, w * 0.025)
    elif name == "clock":
        p.drawEllipse(QRectF(w * 0.22, h * 0.22, w * 0.56, h * 0.56))
        p.drawLine(QPointF(cx, cy), QPointF(cx, h * 0.34))
        p.drawLine(QPointF(cx, cy), QPointF(w * 0.64, cy))
    elif name in ("receipt", "doc"):
        p.drawRoundedRect(QRectF(w * 0.28, h * 0.20, w * 0.44, h * 0.60), 2, 2)
        for k in range(3):
            y = h * (0.34 + k * 0.13)
            p.drawLine(QPointF(w * 0.36, y), QPointF(w * 0.64, y))
    elif name == "cloud":
        path = QPainterPath()
        path.addEllipse(QRectF(w * 0.22, h * 0.42, w * 0.30, h * 0.26))
        path.addEllipse(QRectF(w * 0.40, h * 0.30, w * 0.34, h * 0.34))
        path.addEllipse(QRectF(w * 0.56, h * 0.44, w * 0.24, h * 0.22))
        p.drawPath(path)
    elif name in ("phone", "monitor"):
        p.drawRoundedRect(QRectF(w * 0.30, h * 0.20, w * 0.40, h * 0.56), 3, 3)
        p.drawLine(QPointF(w * 0.42, h * 0.66), QPointF(w * 0.58, h * 0.66))
    elif name == "user":
        p.drawEllipse(QRectF(w * 0.36, h * 0.20, w * 0.28, h * 0.28))
        p.drawArc(QRectF(w * 0.26, h * 0.50, w * 0.48, h * 0.34), 0, 180 * 16)
    elif name in ("gear", "broom"):
        p.drawEllipse(QRectF(w * 0.32, h * 0.32, w * 0.36, h * 0.36))
        for k in range(6):
            import math
            a = k * math.pi / 3.0
            p.drawLine(QPointF(cx + 0.18 * w * math.cos(a), cy + 0.18 * h * math.sin(a)),
                       QPointF(cx + 0.28 * w * math.cos(a), cy + 0.28 * h * math.sin(a)))
    elif name == "logout":
        p.drawRoundedRect(QRectF(w * 0.22, h * 0.24, w * 0.34, h * 0.52), 2, 2)
        p.drawLine(QPointF(w * 0.56, cy), QPointF(w * 0.80, cy))
        p.drawLine(QPointF(w * 0.80, cy), QPointF(w * 0.70, cy - h * 0.12))
        p.drawLine(QPointF(w * 0.80, cy), QPointF(w * 0.70, cy + h * 0.12))
    elif name == "money":
        p.drawRoundedRect(QRectF(w * 0.22, h * 0.30, w * 0.56, h * 0.40), 2, 2)
        p.drawLine(QPointF(cx, h * 0.38), QPointF(cx, h * 0.62))
    elif name == "edit":
        p.drawLine(QPointF(w * 0.28, h * 0.72), QPointF(w * 0.68, h * 0.30))
        p.drawLine(QPointF(w * 0.62, h * 0.24), QPointF(w * 0.74, h * 0.36))
        p.drawLine(QPointF(w * 0.24, h * 0.76), QPointF(w * 0.36, h * 0.74))
    elif name == "calendar":
        p.drawRoundedRect(QRectF(w * 0.24, h * 0.26, w * 0.52, h * 0.50), 2, 2)
        p.drawLine(QPointF(w * 0.24, h * 0.40), QPointF(w * 0.76, h * 0.40))
        p.drawLine(QPointF(w * 0.38, h * 0.18), QPointF(w * 0.38, h * 0.30))
        p.drawLine(QPointF(w * 0.62, h * 0.18), QPointF(w * 0.62, h * 0.30))
    elif name == "cross":
        p.drawLine(QPointF(w * 0.50, h * 0.22), QPointF(w * 0.50, h * 0.78))
        p.drawLine(QPointF(w * 0.22, h * 0.50), QPointF(w * 0.78, h * 0.50))
    elif name == "tag":
        path = QPainterPath()
        path.moveTo(w * 0.24, h * 0.30)
        path.lineTo(w * 0.56, h * 0.30)
        path.lineTo(w * 0.76, h * 0.50)
        path.lineTo(w * 0.56, h * 0.70)
        path.lineTo(w * 0.24, h * 0.70)
        path.closeSubpath()
        p.drawPath(path)
    elif name == "stop":
        p.setBrush(QColor(color))
        p.drawRoundedRect(QRectF(w * 0.30, h * 0.30, w * 0.40, h * 0.40), 2, 2)
    elif name == "cart":
        p.drawLine(QPointF(w * 0.18, h * 0.24), QPointF(w * 0.30, h * 0.24))
        p.drawLine(QPointF(w * 0.30, h * 0.24), QPointF(w * 0.38, h * 0.60))
        p.drawLine(QPointF(w * 0.38, h * 0.60), QPointF(w * 0.76, h * 0.60))
        p.drawLine(QPointF(w * 0.32, h * 0.36), QPointF(w * 0.78, h * 0.36))
        p.drawLine(QPointF(w * 0.78, h * 0.36), QPointF(w * 0.72, h * 0.60))
        p.setBrush(QColor(color))
        p.drawEllipse(QPointF(w * 0.42, h * 0.74), w * 0.055, w * 0.055)
        p.drawEllipse(QPointF(w * 0.70, h * 0.74), w * 0.055, w * 0.055)
    elif name == "pill":
        # كبسولة أفقية: مستطيل بنصف قطر = نصف الارتفاع + خط فاصل في النص
        p.drawRoundedRect(QRectF(w * 0.20, h * 0.36, w * 0.60, h * 0.28),
                          h * 0.14, h * 0.14)
        p.drawLine(QPointF(cx, h * 0.36), QPointF(cx, h * 0.64))
    elif name == "bell":
        path = QPainterPath()
        path.moveTo(w * 0.30, h * 0.66)
        path.lineTo(w * 0.30, h * 0.46)
        path.arcTo(QRectF(w * 0.30, h * 0.22, w * 0.40, h * 0.40), 180, -180)
        path.lineTo(w * 0.70, h * 0.66)
        path.closeSubpath()
        p.drawPath(path)
        p.drawLine(QPointF(w * 0.26, h * 0.66), QPointF(w * 0.74, h * 0.66))
    elif name == "lock":
        p.drawRoundedRect(QRectF(w * 0.28, h * 0.46, w * 0.44, h * 0.34), 2, 2)
        p.drawArc(QRectF(w * 0.36, h * 0.22, w * 0.28, h * 0.34), 0, 180 * 16)
    else:  # help / info: دايرة ونقطة
        p.drawEllipse(QRectF(w * 0.26, h * 0.26, w * 0.48, h * 0.48))
        p.setBrush(QColor(color))
        p.drawEllipse(QPointF(cx, h * 0.62), w * 0.03, w * 0.03)
        p.drawLine(QPointF(cx, h * 0.36), QPointF(cx, h * 0.54))
    return True


def icon_for(name, color="#8a8f98", size=18):
    """QIcon مرسومة بالكود، بنفس الشكل على أي جهاز."""
    if str(name or "") not in _DRAWN:
        return QIcon()
    pix = QPixmap(size, size)
    pix.fill(Qt.transparent)
    painter = QPainter(pix)
    painter.setRenderHint(QPainter.Antialiasing, True)
    try:
        _draw(str(name or ""), painter, size, size, color)
    finally:
        painter.end()
    return QIcon(pix)


def decorate_labels(root):
    """يشيل الإيموجي من نص أي QLabel في الشجرة (العناوين والحالات)،
    عشان مايتحوّلش لمربع فاضي على ويندوز. بيرجع عدد اللي اتغيّر."""
    from PySide6.QtWidgets import QLabel
    changed = 0
    try:
        for lab in root.findChildren(QLabel):
            txt = lab.text()
            clean = strip_emoji(txt)
            if clean != txt:
                lab.setText(clean)
                changed += 1
    except Exception:
        pass
    return changed


def decorate_buttons(root, color=None):
    """نفس decorate_button لكل الأزرار في شجرة واجهة معيّنة."""
    from PySide6.QtWidgets import QAbstractButton
    changed = 0
    try:
        for btn in root.findChildren(QAbstractButton):
            if decorate_button(btn, color):
                changed += 1
    except Exception:
        return changed
    return changed


def decorate_button(btn, color=None):
    """يشيل الإيموجي من نص الزر ويحط أيقونة مرسومة مكانه.

    بيرجع True لو الزر اتغيّر. الأزرار اللي ملهاش أيقونة معروفة بيتشال
    منها الإيموجي بس، فمستحيل يظهر مربع ملوّن.
    """
    try:
        text = btn.text()
    except Exception:
        return False
    if not text:
        return False
    key = emoji_key(text)
    cleaned = strip_emoji(text)
    changed = False
    if cleaned != text.strip():
        # زر نصه إيموجي بس: النص يتفضّى والأيقونة هي اللي تتكلم
        btn.setText(cleaned)
        changed = True
    if key and btn.icon().isNull():
        btn.setIcon(icon_for(key, color or "#8a8f98", 18))
        changed = True
    return changed

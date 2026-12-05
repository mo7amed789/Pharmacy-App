# -*- coding: utf-8 -*-
"""v7.41 — كلمات السر الأولى: شاشة مستحيل تفوتها، ومفيش طريقة تضيع.

قبل كده الكلمات كانت بتتعرض في رسالة عادية (showinfo) على خلفية غامقة،
والصيدلي ممكن ما يقراهاش أو يقفلها بالغلط، وبعد كده مفيش أي طريقة
يشوفها تاني — لا في البرنامج ولا في أي ملف.

اللي هنا:
  * pending_credentials(db) — الكلمات اللي لسه ما اتأكدناش إنه كتبها.
  * clear_pending(db) — بتمسحها بعد ما يتأكد (وبس).
  * make_dialog(passwords) — نافذة كبيرة عالية التباين: نص كبير، زرار نسخ،
    ومربع «كتبتها» اللي بيفتح زرار الإقفال. مفيش Esc ومفيش قفل بالغلط.
  * show_passwords(db, passwords) — بتعرضها وتمسحها لو بس اتأكد.

الكلمات نفسها لسه مش متخزنة كنص بعد ما تتأكد — ولا في أي لوج.
"""
import json

USERS_ORDER = ("admin", "cashier")
USERS_LABEL = {"admin": "المدير", "cashier": "الكاشير"}

TITLE = "كلمات السر الأولى — اكتبها دلوقتي"

WARNING = (
    "البرنامج عمل كلمات سر جديدة للحسابين. دي المرة الوحيدة اللي هتشوفها فيها.\n"
    "لو قفلت الرسالة من غير ما تكتبها، مش هتلاقيها تاني — بس تقدر تعمل كلمة سر "
    "جديدة بسكربت reset_admin_password.py اللي جانب البرنامج (للمدير بس، من غير "
    "ما حسابات الموظفين تتغير). ولو الحسابات نفسها بايظة، reset_admin.py بيعمل "
    "إعادة ضبط كاملة — بس بيمسح حسابات الموظفين."
)

CONFIRM_TEXT = "كتبت كلمات السر في مكان آمن (مش هتظهر تاني)"
DONE_TEXT = "تمام — اقفل الرسالة"
COPY_TEXT = "نسخ كلمات السر"
COPIED_TEXT = "تم النسخ — الصقها في مكان آمن"


# ---------------------------------------------------------------- البيانات
def pending_credentials(db):
    """الكلمات اللي لسه ما اتأكدناش إنه كتبها — {} لو مفيش."""
    try:
        raw = db.get_setting("first_run_credentials", "")
    except Exception:
        return {}
    if not raw:
        return {}
    try:
        data = json.loads(raw) or {}
    except Exception:
        return {}
    if not isinstance(data, dict):
        return {}
    out = {}
    for user in USERS_ORDER:
        pwd = data.get(user)
        if isinstance(pwd, str) and pwd:
            out[user] = pwd
    return out


def clear_pending(db):
    """بتمسح الكلمات المحفوظة. بتتنادى بعد التأكيد بس."""
    try:
        db.set_setting("first_run_credentials", "")
    except Exception:
        pass


def as_text(passwords):
    """النص اللي بيتنسخ على الكليبورد."""
    return "\n".join("%s: %s" % (u, passwords[u])
                     for u in USERS_ORDER if u in passwords)


# ---------------------------------------------------------------- النافذة
def make_dialog(passwords, parent=None):
    """بتبني النافذة وبترجعها من غير ما تفتحها (عشان الاختبارات)."""
    from PySide6.QtCore import Qt
    from PySide6.QtWidgets import (
        QApplication,
        QCheckBox,
        QDialog,
        QHBoxLayout,
        QLabel,
        QPushButton,
        QVBoxLayout,
    )

    app = QApplication.instance()
    if app is not None:
        app.setLayoutDirection(Qt.RightToLeft)

    dlg = QDialog(parent)
    dlg.setObjectName("firstRunDialog")
    dlg.setWindowTitle(TITLE)
    dlg.setLayoutDirection(Qt.RightToLeft)
    dlg.setModal(True)
    dlg.setWindowFlag(Qt.WindowStaysOnTopHint, True)
    dlg.setWindowFlag(Qt.WindowContextHelpButtonHint, False)
    dlg.setMinimumWidth(720)
    dlg.setStyleSheet(
        "QDialog#firstRunDialog { background: #ffffff; }"
        "QDialog#firstRunDialog QLabel { color: #101010; }"
        "QLabel#frTitle { font-size: 26px; font-weight: 800; color: #a8001c; }"
        "QLabel#frWarn { font-size: 17px; font-weight: 600; color: #101010; }"
        "QLabel#frUser { font-size: 19px; font-weight: 700; color: #101010; }"
        "QLabel#frPw { font-size: 30px; font-weight: 800; color: #0b3d91;"
        "  background: #fff2b8; border: 2px solid #9a7400; border-radius: 8px;"
        "  padding: 10px 18px; }"
        "QCheckBox#frCheck { font-size: 19px; font-weight: 700; color: #101010; }"
        "QCheckBox#frCheck::indicator { width: 28px; height: 28px; }"
        "QPushButton#frCopy { font-size: 17px; font-weight: 700; padding: 10px 16px;"
        "  background: #e9eef7; color: #101010; border: 1px solid #9aa6b8;"
        "  border-radius: 8px; }"
        "QPushButton#frDone { font-size: 20px; font-weight: 800; padding: 14px 20px;"
        "  background: #0b6b3a; color: #ffffff; border-radius: 10px; }"
        "QPushButton#frDone:disabled { background: #cfcfcf; color: #6a6a6a; }"
    )

    lay = QVBoxLayout(dlg)
    lay.setContentsMargins(24, 20, 24, 20)
    lay.setSpacing(14)

    title = QLabel(TITLE)
    title.setObjectName("frTitle")
    title.setWordWrap(True)
    lay.addWidget(title)

    warn = QLabel(WARNING)
    warn.setObjectName("frWarn")
    warn.setWordWrap(True)
    lay.addWidget(warn)

    for user in USERS_ORDER:
        if user not in passwords:
            continue
        row = QHBoxLayout()
        row.setSpacing(12)
        lbl = QLabel("%s (%s)" % (USERS_LABEL.get(user, user), user))
        lbl.setObjectName("frUser")
        lbl.setMinimumWidth(190)
        row.addWidget(lbl)
        pw = QLabel(passwords[user])
        pw.setObjectName("frPw")
        pw.setWordWrap(False)
        pw.setTextInteractionFlags(Qt.TextSelectableByMouse)
        pw.setToolTip("اضغط مرتين وحدد، أو استخدم زرار النسخ تحت")
        row.addWidget(pw, 1)
        lay.addLayout(row)

    copy_btn = QPushButton(COPY_TEXT)
    copy_btn.setObjectName("frCopy")
    copy_btn.setCursor(Qt.PointingHandCursor)
    lay.addWidget(copy_btn)

    check = QCheckBox(CONFIRM_TEXT)
    check.setObjectName("frCheck")
    lay.addWidget(check)

    done = QPushButton(DONE_TEXT)
    done.setObjectName("frDone")
    done.setEnabled(False)
    done.setCursor(Qt.PointingHandCursor)
    lay.addWidget(done)

    def _copy():
        try:
            QApplication.clipboard().setText(as_text(passwords))
            copy_btn.setText(COPIED_TEXT)
        except Exception:
            copy_btn.setText("مش عارف أنسخ — حدد الكلمة بالماوس وانسخها بنفسك")

    copy_btn.clicked.connect(_copy)
    check.stateChanged.connect(
        lambda _s: done.setEnabled(bool(check.isChecked())))
    done.clicked.connect(dlg.accept)

    # مش بيتقفل بالغلط: Esc بيتمسك، وزرار القفل بيتسأل تاني
    def _key(event):
        if event.key() == Qt.Key_Escape:
            event.ignore()
            return
        QDialog.keyPressEvent(dlg, event)

    def _close(event):
        if done.isEnabled():
            dlg.accept()
            return
        event.ignore()

    dlg.keyPressEvent = _key
    dlg.closeEvent = _close

    dlg.check_box = check
    dlg.done_button = done
    dlg.copy_button = copy_btn
    dlg.password_labels = [w for w in dlg.findChildren(QLabel)
                           if w.objectName() == "frPw"]
    dlg.adjustSize()
    return dlg


def build_dialog(passwords, parent=None):
    """بتعرض النافذة (modal) وبترجع True لو اتأكد."""
    from PySide6.QtCore import Qt
    from PySide6.QtWidgets import QApplication, QDialog

    app = QApplication.instance()
    if app is None:
        app = QApplication([])
        app.setLayoutDirection(Qt.RightToLeft)
    dlg = make_dialog(passwords, parent=parent)
    try:
        dlg.raise_()
        dlg.activateWindow()
    except Exception:
        pass
    return dlg.exec() == QDialog.Accepted


# ---------------------------------------------------------------- التكامل
def show_passwords(db, passwords, parent=None, dialog_factory=None):
    """بيعرض الكلمات، وبيمسحها من الإعدادات بعد ما يتأكد بس.

    لو Qt مش موجود، بيطبعهم في الـconsole وبيسيبهم محفوظين عشان تظهر
    تاني المرة الجاية (أحسن من إنهم يضيعوا).
    """
    passwords = {u: passwords[u] for u in USERS_ORDER if u in (passwords or {})}
    if not passwords:
        return True
    factory = dialog_factory or build_dialog
    try:
        confirmed = bool(factory(passwords, parent))
    except Exception:
        confirmed = False
    if not confirmed:
        try:
            print(as_text(passwords))
        except Exception:
            pass
        return False
    clear_pending(db)
    return True

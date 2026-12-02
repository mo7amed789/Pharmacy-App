# -*- coding: utf-8 -*-
"""v6.83: مكان واحد لكل رسالة خطأ بتوصل للناس.

القاعدة اللي المستخدم طلبها: اللي بيتعرض في الشاشة جملة عربية واحدة
تقول إيه اللي فشل وإيه اللي يعمله، وكود قصير يقدر يبلّغ بيه. التفاصيل
التقنية (اسم الاستثناء، المسار، الـtraceback) بتروح error.log بس،
ومربوطة بنفس الكود.

الاستخدام:
    import errors
    try:
        ...
    except Exception as e:
        errors.report(e, "حفظ الطلبية", parent=self)
"""
import hashlib
import os
import re
import socket
import sqlite3
import ssl
import traceback
from datetime import datetime

BASE = os.path.dirname(os.path.abspath(__file__))
LOG_PATH = os.path.join(BASE, "error.log")
CODE_LEN = 4


def _text(exc):
    try:
        return str(exc or "")
    except Exception:
        return ""


def _code(exc, context):
    """كود قصير ثابت للحدث الواحد — بيفضل هو هو في الشاشة وفي اللوج."""
    stamp = datetime.now().strftime("%Y%m%d%H%M%S%f")
    raw = "%s|%s|%s|%s" % (type(exc).__name__, context, _text(exc), stamp)
    return hashlib.sha1(raw.encode("utf-8", "replace")).hexdigest()[:CODE_LEN].upper()


def _is_locked(exc):
    msg = _text(exc).lower()
    return "locked" in msg or "busy" in msg


def _is_network(exc):
    if isinstance(exc, (socket.timeout, TimeoutError, ConnectionError)):
        return True
    if isinstance(exc, ssl.SSLError):
        return True
    try:
        import urllib.error
        return isinstance(exc, urllib.error.URLError)
    except Exception:
        return False


def _is_disk_full(exc):
    return getattr(exc, "errno", None) in (28, 112)


# الرسائل المعروفة — (شرط, جملة للمستخدم). الترتيب مهم: الأخص الأول.
def _known(exc, context):
    ctx = (context or "").strip()
    if _is_locked(exc):
        return ("البرنامج مشغول في نفس اللحظة على نفس الملف — استنى ثانية "
                "وجرّب تاني، ولو فضل كده اقفل البرنامج وافتحه من جديد.")
    if ctx in ("driver_code", "code"):
        return ("الكود مش صح. اتأكد من الكود اللي السواق قدامك بيقوله "
                "وجرّب تاني.")
    if ctx == "stock":
        return ("الكمية المطلوبة أكبر من المتاح في المخزن — قلّل الكمية "
                "أو سجّل توريد جديد الأول.")
    if ctx == "printer":
        return ("الطابعة مش متوصّلة أو مش متعرّف عليها — وصّلها وشغّلها "
                "وجرّب تطبع تاني.")
    if ctx == "backup_password":
        return ("كلمة سر النسخة الاحتياطية غلط — اكتبها زي ما سجّلتها، "
                "ولو نسيتها سجّل كلمة سر جديدة واعمل نسخة جديدة.")
    if _is_disk_full(exc):
        return ("مفيش مساحة فاضية على الجهاز — فضّي مساحة وجرّب تاني.")
    if isinstance(exc, MemoryError):
        return ("الجهاز مش قادر يكمّل العملية لضيق الذاكرة — اقفل البرامج "
                "التانية وجرّب تاني.")
    if _is_network(exc):
        return ("مفيش اتصال بالإنترنت دلوقتي — اتأكد من الشبكة وجرّب تاني. "
                "الشغل المحلي شغال عادي.")
    if isinstance(exc, PermissionError):
        return ("الملف مقفول أو مش مسموح للبرنامج يعدّل فيه — اقفل البرنامج "
                "اللي فاتحه (زي Excel) وجرّب تاني.")
    if isinstance(exc, FileNotFoundError):
        return ("مفيش ملف أو مجلد مطلوب في مكانه — راجع المسار وجرّب تاني.")
    if isinstance(exc, sqlite3.IntegrityError):
        return ("البيانات دي متعارضة مع بيانات موجودة بالفعل — راجع القيم "
                "وجرّب تاني.")
    if isinstance(exc, sqlite3.DatabaseError):
        return ("مشكلة في قاعدة البيانات — اقفل البرنامج وافتحه من جديد. "
                "ولو اتكرر خد نسخة احتياطية وكلّم الدعم بالكود اللي تحت.")
    if isinstance(exc, ValueError):
        return ("البيانات اللي اتكتبت مش مظبوطة — راجعها وجرّب تاني.")
    return ""


def friendly(exc, context="", action=""):
    """(الكود, الجملة) — جملة عربية واحدة بس، من غير أي تفاصيل تقنية."""
    code = _code(exc, context)
    sentence = _known(exc, context)
    if not sentence:
        what = ("«%s»" % action) if action else "العملية"
        sentence = ("حصل خطأ أثناء %s. جرّب تاني، ولو اتكرر ابعت الكود اللي "
                    "تحت للدعم." % what)
    return code, sentence


def dialog_text(code, sentence):
    return "%s\n\nكود: %s" % (sentence, code)


def log_exception(exc, context="", code="", action=""):
    """بيكتب التفاصيل الكاملة في error.log. بيرجع المسار أو ''."""
    try:
        stamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        with open(LOG_PATH, "a", encoding="utf-8") as f:
            f.write("\n=== %s | كود %s | %s\n" % (stamp, code or "----",
                                                 context or action or "-"))
            f.write("".join(traceback.format_exception(
                type(exc), exc, exc.__traceback__)))
        return LOG_PATH
    except Exception:
        return ""


def report(exc, context="", action="", parent=None, title="حصل خطأ",
           show=None):
    """يسجّل التفاصيل وبيعرض جملة واحدة + الكود. بيرجع الكود.

    show(dialog_text, title, parent) اختياري — الاختبارات بتستبدله.
    """
    code, sentence = friendly(exc, context, action)
    log_exception(exc, context, code, action)
    text = dialog_text(code, sentence)
    if show is not None:
        try:
            show(text, title, parent)
            return code
        except Exception:
            pass
    try:
        import ui_dialogs
        ui_dialogs.showerror(title, text, parent=parent)
    except Exception:
        pass
    return code


# ------------------------------------------------ الرسائل الجاهزة (نصوص)
_TECH_PATTERNS = (
    r"Traceback \(most recent call last\)",
    r"\b[A-Za-z_][A-Za-z0-9_.]*\s*(?:Error|Exception|Warning)\b",
    r"\bException\b",
    r"[A-Za-z]:\\",
    r"/(?:home|tmp|usr|var|Users)/",
    r"\.py\b",
    r"object at 0x",
)

# أسباب معروفة بنعرفها من نص الرسالة نفسه
_TEXT_CAUSES = (
    # v7.14: تلف الملف كان بيرجّع «جرّب تاني» بس — يعني الكاشير يعيد البيع
    # على ملف تالف ويخسر الفاتورة كل مرة من غير ما يعرف السبب.
    (("malformed", "not a database", "file is encrypted or is not a database",
      "database corruption", "corrupt"),
     "ملف قاعدة البيانات فيه تلف — البرنامج مش هيقدر يكمّل عليه. اقفل "
     "البرنامج، واستعيد آخر نسخة احتياطية سليمة من شاشة النسخ الاحتياطي."),
    (("database is locked", "database is busy", "database table is locked"),
     "البرنامج مشغول في نفس اللحظة على نفس الملف — استنى ثانية وجرّب تاني."),
    (("unique constraint", "constraint failed"),
     "البيانات دي متعارضة مع بيانات موجودة بالفعل — راجع القيم وجرّب تاني."),
    (("permission denied", "access is denied", "being used by another process"),
     "الملف مقفول أو مش مسموح للبرنامج يعدّل فيه — اقفل البرنامج اللي فاتحه وجرّب تاني."),
    (("no such file", "cannot find", "not found"),
     "مفيش ملف أو مجلد مطلوب في مكانه — راجع المسار وجرّب تاني."),
    (("no space", "disk full"),
     "مفيش مساحة فاضية على الجهاز — فضّي مساحة وجرّب تاني."),
    (("timed out", "timeout", "connection refused", "network is unreachable",
      "name or service not known", "getaddrinfo"),
     "مفيش اتصال بالإنترنت أو بالشبكة دلوقتي — اتأكد من الشبكة وجرّب تاني."),
)


def looks_technical(text):
    """هل النص ده فيه تفاصيل تقنية المفروض متوصلش لشاشة حد؟"""
    t = str(text or "")
    for pat in _TECH_PATTERNS:
        if re.search(pat, t):
            return True
    return False


def _arabic_head(text):
    """الجزء العربي المفيد قبل أول تفصيل تقني (لو موجود)."""
    t = str(text or "")
    cut = len(t)
    for pat in _TECH_PATTERNS:
        m = re.search(pat, t)
        if m:
            cut = min(cut, m.start())
    head = t[:cut].strip().rstrip(":：-—\n ")
    if head and re.search(r"[\u0600-\u06FF]", head):
        return head
    return ""


def _sentence_from_text(text):
    low = str(text or "").lower()
    for keys, sentence in _TEXT_CAUSES:
        if any(k in low for k in keys):
            return sentence
    return ""


def log_raw(title, text, code):
    """بيسجّل نص الرسالة كما هو في error.log — التفاصيل التقنية هنا بس."""
    try:
        stamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        with open(LOG_PATH, "a", encoding="utf-8") as f:
            f.write("\n=== %s | كود %s | %s\n%s\n"
                    % (stamp, code, title or "-", str(text or "")))
        return LOG_PATH
    except Exception:
        return ""


def from_dialog_text(title, text):
    """(كود, جملة) لرسالة فيها تفاصيل تقنية — بتسجل الأصل وترجّع جملة واحدة."""
    stamp = datetime.now().strftime("%Y%m%d%H%M%S%f")
    raw = "%s|%s|%s" % (title, str(text or "")[:400], stamp)
    code = hashlib.sha1(raw.encode("utf-8", "replace")).hexdigest()[:CODE_LEN].upper()
    log_raw(title, text, code)
    sentence = _sentence_from_text(text)
    head = _arabic_head(text)
    if sentence:
        return code, (head + ". " + sentence) if head else sentence
    base = ("حصل خطأ أثناء العملية. جرّب تاني، ولو اتكرر ابعت الكود اللي "
            "تحت للدعم.")
    return code, (head + ". " + base) if head else base

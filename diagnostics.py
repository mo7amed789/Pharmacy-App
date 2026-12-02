# -*- coding: utf-8 -*-
"""v7.36: one-click diagnostic file for support. Standard library only.

Writes ONE text file with: the version, Windows and Python versions,
startup.log, error.log and the last lines of the activity log (summary
level only). No passwords, PIN, mail key or customer data: secrets are
redacted line by line, e-mail addresses and phone-like numbers are masked,
the Windows user name in paths is hidden, and the activity log is taken at
summary level (who, what, when, where, never prices, customer names or
before/after values). A missing log is written as missing, never an error.
Nothing is sent anywhere: the file is only written to the desktop.
"""
import os
import platform
import re
import sys
import time

TAIL_LINES = 300          # per log file
ACTIVITY_ROWS = 200
MAX_LINE = 400

_EMAIL = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")
# phone-like: 8+ digits in a row, or digit groups like 010 1234 5678.
# Dates and times (2026-12-02, 14:38:48) are kept: they are what support needs.
_PHONE = re.compile(r"(?<![\w.:-])(?:\+?\d{8,}|(?!\d{4}-\d{2}-\d{2})\+?\d{1,4}(?:[ -]\d{2,4}){2,4})(?![\w.:-])")
_WINUSER = re.compile(r"(?i)([A-Z]:[\\/]+Users[\\/]+)[^\\/\s\"']+")


def scrub(text):
    """Redact secrets, e-mail addresses, phone-like numbers and the Windows user name."""
    from database import redact_text
    t = redact_text(text, 10 ** 7)
    t = _EMAIL.sub("[email]", t)
    t = _WINUSER.sub(r"\1[user]", t)
    t = _PHONE.sub("[number]", t)
    return t


def _tail(path, n=TAIL_LINES):
    if not path or not os.path.isfile(path):
        return None
    try:
        with open(path, "rb") as f:
            f.seek(0, os.SEEK_END)
            size = f.tell()
            f.seek(max(0, size - 400_000))
            data = f.read().decode("utf-8", errors="replace")
    except OSError:
        return None
    lines = data.splitlines()[-n:]
    return [scrub(l)[:MAX_LINE] for l in lines]


def _section(title, lines, missing_note):
    out = ["", "=" * 60, title, "=" * 60]
    if lines is None:
        out.append("[مفقود / MISSING] %s" % missing_note)
    elif not lines:
        out.append("[فاضي / empty]")
    else:
        out += lines
    return out


def _activity(db, rows=ACTIVITY_ROWS):
    if db is None:
        return None
    import remote_monitor as RM
    try:
        found = db.conn.execute(
            "SELECT a.*, COALESCE(b.name,'') AS branch_name FROM audit_log a"
            " LEFT JOIN branches b ON b.id=a.branch_id ORDER BY a.id DESC LIMIT ?", (rows,)).fetchall()
    except Exception:
        return None
    out = []
    for r in reversed(found):
        p = RM.audit_payload(r, "summary")
        out.append(scrub("%s | %s (%s) | %s | %s %s | %s" % (
            p["time"], p["user"], p["role"], p["action"], p["entity"], p["entity_id"], p["branch"])))
    return out


def build_report(db, base_dir, version=""):
    """The whole text. Never raises on a missing or unreadable log."""
    L = ["Pharmacy App diagnostic file",
         "Version: %s" % (version or "?"),
         "Created: %s" % time.strftime("%Y-%m-%d %H:%M:%S"),
         "Windows / OS: %s" % platform.platform(),
         "Python: %s" % sys.version.split()[0],
         "",
         "هذا الملف لا يحتوي على كلمات سر أو PIN أو مفتاح الإيميل أو بيانات عملاء.",
         "This file contains no passwords, PIN, mail key or customer data.",
         "(Secrets are removed, e-mail addresses and numbers are masked, the activity",
         "log is summary only: who, what, when. Nothing is sent: it is only saved here.)"]
    L += _section("startup.log (last %d lines)" % TAIL_LINES,
                  _tail(os.path.join(base_dir, "startup.log")), "startup.log not found")
    L += _section("error.log (last %d lines)" % TAIL_LINES,
                  _tail(os.path.join(base_dir, "error.log")), "error.log not found")
    L += _section("Activity log (last %d rows, summary only)" % ACTIVITY_ROWS,
                  _activity(db), "activity log could not be read")
    return "\n".join(L) + "\n"


def desktop_dir():
    home = os.path.expanduser("~")
    for cand in (os.path.join(home, "Desktop"), os.path.join(home, "OneDrive", "Desktop")):
        if os.path.isdir(cand):
            return cand
    return home


def write_report(db, base_dir, version="", out_dir=None):
    """Write the file and return its path."""
    out_dir = out_dir or desktop_dir()
    v = re.sub(r"[^0-9A-Za-z.]+", "", version or "") or "unknown"
    path = os.path.join(out_dir, "pharmacy-diagnostic-v%s-%s.txt" % (v.lstrip("vV"), time.strftime("%Y%m%d-%H%M%S")))
    with open(path, "w", encoding="utf-8") as f:
        f.write(build_report(db, base_dir, version))
    return path

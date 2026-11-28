# -*- coding: utf-8 -*-
"""Build the application icon from the brand mark (stdlib + Pillow-free Qt).

Reads assets/pharmacy-logo-P-transparent.png (transparent-background brand
mark), crops it to the drawn area, pads it into a square canvas and writes:

    assets/app-icon.png   512x512   (Qt window/taskbar icon, transparent)
    assets/app-icon-256.png         (docs / web, transparent)
    assets/app.ico        multi-size Windows icon (16,24,32,48,64,128,256)
    icon-192.png / icon-512.png     PWA home-screen icons (mark on a teal tile,
                                    so they read on any launcher background)

Run after replacing the source logo:

    .venv/Scripts/python.exe tools/make_app_icons.py
"""
import os
import struct
import sys

from PySide6.QtCore import QRect, Qt
from PySide6.QtGui import QColor, QImage, QPainter

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ASSETS = os.path.join(BASE, "assets")
SOURCE = os.path.join(ASSETS, "pharmacy-logo-P-transparent.png")
ICO_SIZES = (16, 24, 32, 48, 64, 128, 256)
TILE_SIZES = (192, 512)
TILE_BG = "#0B3B39"          # brand dark teal, as in logo-mark-dark.png


def ink_bbox(img, tolerance=18):
    """Bounding box of the drawn area: by alpha when the image has one, else
    by "anything that is not near-white"."""
    w, h = img.width(), img.height()
    by_alpha = img.hasAlphaChannel()
    x0, y0, x1, y1 = w, h, -1, -1
    step = 2 if w > 600 else 1
    for y in range(0, h, step):
        for x in range(0, w, step):
            c = img.pixelColor(x, y)
            drawn = c.alpha() > 8 if by_alpha else (
                c.red() < 255 - tolerance or c.green() < 255 - tolerance
                or c.blue() < 255 - tolerance)
            if drawn:
                if x < x0:
                    x0 = x
                if x > x1:
                    x1 = x
                if y < y0:
                    y0 = y
                if y > y1:
                    y1 = y
    if x1 < 0:
        return QRect(0, 0, w, h)
    return QRect(x0, y0, x1 - x0 + 1, y1 - y0 + 1)


def square_icon(src, box, size, pad_ratio=0.10, background=None):
    """Crop `box` out of `src` and centre it on a `size` square canvas."""
    crop = src.copy(box)
    inner = int(size * (1.0 - 2 * pad_ratio))
    scaled = crop.scaled(inner, inner, Qt.KeepAspectRatio, Qt.SmoothTransformation)
    out = QImage(size, size, QImage.Format_ARGB32)
    out.fill(QColor(background) if background else Qt.transparent)
    p = QPainter(out)
    p.setRenderHint(QPainter.SmoothPixmapTransform, True)
    p.drawImage((size - scaled.width()) // 2, (size - scaled.height()) // 2, scaled)
    p.end()
    return out


def tile_icon(src, box, size, bg=TILE_BG, radius_ratio=0.22):
    """The mark on a rounded brand-coloured tile (PWA / favicon use)."""
    out = QImage(size, size, QImage.Format_ARGB32)
    out.fill(Qt.transparent)
    p = QPainter(out)
    p.setRenderHint(QPainter.Antialiasing, True)
    p.setRenderHint(QPainter.SmoothPixmapTransform, True)
    p.setPen(Qt.NoPen)
    p.setBrush(QColor(bg))
    r = int(size * radius_ratio)
    p.drawRoundedRect(0, 0, size, size, r, r)
    crop = src.copy(box)
    inner = int(size * 0.68)
    scaled = crop.scaled(inner, inner, Qt.KeepAspectRatio, Qt.SmoothTransformation)
    p.drawImage((size - scaled.width()) // 2, (size - scaled.height()) // 2, scaled)
    p.end()
    return out


def write_ico(path, images):
    """Write a PNG-compressed .ico (Windows Vista+ reads every size we emit)."""
    payloads = []
    for img in images:
        tmp = path + ".%d.png" % img.width()
        img.save(tmp, "PNG")
        with open(tmp, "rb") as fh:
            payloads.append((img.width(), fh.read()))
        os.remove(tmp)
    parts = [struct.pack("<HHH", 0, 1, len(payloads))]
    offset = 6 + 16 * len(payloads)
    for size, data in payloads:
        dim = 0 if size >= 256 else size
        parts.append(struct.pack("<BBBBHHII", dim, dim, 0, 0, 1, 32, len(data), offset))
        offset += len(data)
    parts.extend(data for _, data in payloads)
    with open(path, "wb") as fh:
        fh.write(b"".join(parts))


def main():
    if not os.path.exists(SOURCE):
        print("missing source:", SOURCE)
        return 1
    src = QImage(SOURCE)
    if src.isNull():
        print("cannot read:", source)
        return 1
    box = ink_bbox(src)
    print("source %dx%d, ink box %s" % (src.width(), src.height(),
                                       "%d,%d %dx%d" % (box.x(), box.y(), box.width(), box.height())))
    os.makedirs(ASSETS, exist_ok=True)

    big = square_icon(src, box, 512)
    big.save(os.path.join(ASSETS, "app-icon.png"), "PNG")
    square_icon(src, box, 256).save(os.path.join(ASSETS, "app-icon-256.png"), "PNG")
    write_ico(os.path.join(ASSETS, "app.ico"),
              [square_icon(src, box, s) for s in ICO_SIZES])
    for size in TILE_SIZES:
        tile = tile_icon(src, box, size)
        tile.save(os.path.join(BASE, "icon-%d.png" % size), "PNG")
    for name in ("app-icon.png", "app-icon-256.png", "app.ico",
                 "icon-192.png", "icon-512.png"):
        path = os.path.join(ASSETS, name) if name.endswith((".ico", "-256.png")) or name == "app-icon.png"             else os.path.join(BASE, name)
        print("  %-18s %6d bytes" % (name, os.path.getsize(path)))
    return 0


if __name__ == "__main__":
    sys.exit(main())

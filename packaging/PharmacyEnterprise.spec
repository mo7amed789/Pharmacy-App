# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller spec for Pharmacy Enterprise (onedir bundle).

onedir (a folder next to the exe) instead of onefile on purpose:
- the app keeps pharmacy.db, backups/, receipts/ and startup.log beside the exe;
  a onefile build unpacks to a temp folder on every launch, which is much slower
- PySide6 already ships ~300 MB of Qt, so a onefile exe would re-extract that on
  every start
The Inno Setup script in packaging/installer wraps the folder into one Setup.exe.

    .venv\\Scripts\\python.exe -m PyInstaller packaging\\PharmacyEnterprise.spec --noconfirm
"""
import os
import sys

# PyInstaller does not define __file__ inside a spec; SPECPATH is its own hint.
ROOT = os.path.dirname(os.path.abspath(SPECPATH))
sys.path.insert(0, ROOT)

# runtime data files: the mobile PWA shell, the owner monitor page, brand assets.
# supabase_config.json / remote_monitor.json are deliberately NOT included --
# they hold real credentials and are per installation.
FILES = [
    "mobile.html",
    "owner_monitor.html",
    "sw.js",
    "manifest.json",
    "zxing.min.js",
    "icon-192.png",
    "icon-512.png",
    "drugs_template.csv",
    "remote_monitor.example.json",
    "supabase_config.example.json",
]
# pharmacy.db is NOT bundled: a fresh install must create its own empty database
# (the app seeds it), and the developer database holds real shop data.
datas = [(os.path.join(ROOT, f), ".") for f in FILES if os.path.exists(os.path.join(ROOT, f))]
if os.path.isdir(os.path.join(ROOT, "assets")):
    datas.append((os.path.join(ROOT, "assets"), "assets"))

a = Analysis(
    [os.path.join(ROOT, "main.py")],
    pathex=[ROOT],
    binaries=[],
    datas=datas,
    hiddenimports=[
        "PySide6.QtSvg",
        "PySide6.QtXml",
        "PySide6.QtNetwork",
        "qfluentwidgets",
        "ai_forecast",
        "cloud_sync",
        "availability_launcher",
        "mobile_server",
        "remote_monitor",
        "supabase_client",
        "sqlite3",
    ],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[
        "tkinter", "matplotlib", "numpy", "scipy", "pandas", "PIL.ImageQt",
        "PySide6.QtWebEngineCore", "PySide6.QtWebEngineWidgets", "PySide6.Qt3DCore",
        "PySide6.QtMultimedia", "PySide6.QtQuick", "PySide6.QtQml", "PySide6.QtCharts",
        "PySide6.QtDataVisualization", "PySide6.QtDesigner", "PySide6.QtHelp",
        "PySide6.QtBluetooth", "PySide6.QtPositioning", "PySide6.QtSerialPort",
        "PySide6.QtTest", "PySide6.QtWebSockets", "PySide6.QtWinExtras",
    ],
    noarchive=False,
    optimize=0,
)

pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="PharmacyEnterprise",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon=os.path.join(ROOT, "assets", "app.ico"),
)

coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    upx_exclude=[],
    name="PharmacyEnterprise",
)

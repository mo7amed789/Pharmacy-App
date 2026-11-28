@echo off
REM Pharmacy Enterprise — launcher for Windows
REM The UI uses PySide6 + PySide6-Fluent-Widgets, so it needs the local .venv.
REM Create it once with:  py -3 -m venv .venv && .venv\Scripts\python -m pip install -r requirements.txt
cd /d "%~dp0"

set "PY=%~dp0.venv\Scripts\python.exe"
if not exist "%PY%" (
  echo لم يتم العثور على البيئة الافتراضية .venv
  echo شغّل مرة واحدة:  py -3 -m venv .venv ^&^& .venv\Scripts\python -m pip install -r requirements.txt
  pause
  exit /b 1
)

"%PY%" availability_launcher.py
if errorlevel 1 (
  echo.
  echo حدث خطأ اثناء التشغيل. راجع ملف error.log
  pause
)

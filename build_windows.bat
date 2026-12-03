@echo off
setlocal
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
    py -3.13 -m venv .venv
    if errorlevel 1 exit /b 1
)
set "APRPY=.venv\Scripts\python.exe"
"%APRPY%" -m pip install -r requirements.txt pyinstaller==6.22.3 pytest
if errorlevel 1 exit /b 1
"%APRPY%" -m PyInstaller --noconfirm --distpath release\Qt6 AprDC.spec
if errorlevel 1 exit /b 1
set "QT_QPA_PLATFORM=offscreen"
"%APRPY%" -X utf8 -m pytest -q
if errorlevel 1 exit /b 1
echo Build verified: release\Qt6\AprDC\AprDC.exe

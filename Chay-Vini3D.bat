@echo off
cd /d "%~dp0"
where pyw >nul 2>nul
if %errorlevel%==0 (
  start "" pyw mhh_main.py
  exit /b
)
where pythonw >nul 2>nul
if %errorlevel%==0 (
  start "" pythonw mhh_main.py
  exit /b
)
echo Khong tim thay Python. Hay cai Python (python.org, nho tick "Add python.exe to PATH") roi chay Cai-dat-lan-dau.bat
pause

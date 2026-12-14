@echo off
rem Cai thu vien cho Vini3D (chi lam mot lan, can mang)
cd /d "%~dp0"
where py >nul 2>nul
if %errorlevel%==0 (set PY=py) else (set PY=python)
%PY% -m pip install --upgrade -r requirements.txt
echo.
echo Neu khong thay chu "error" o tren thi da xong. Bam Chay-Vini3D.bat de mo.
pause

@echo off
rem Chay co cua so den de xem loi. Them F12 de mo bang cong cu trinh duyet.
cd /d "%~dp0"
set MHH_DEBUG=1
where py >nul 2>nul
if %errorlevel%==0 (py mhh_main.py) else (python mhh_main.py)
pause

@echo off
cd /d "%~dp0"
where py >nul 2>nul && (set PY=py -3) || (set PY=python)
if not exist config.json %PY% tools\setup.py
%PY% server.py
pause

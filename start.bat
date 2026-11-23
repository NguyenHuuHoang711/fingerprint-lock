@echo off
REM Nha An Toan: mot server duy nhat (app + cua van tay + module nuoc + coi), cong 8088.
REM Lan dau: tao data\config.json (in PIN) va cai thu vien vao .venv.
cd /d "%~dp0"
where py >nul 2>nul && (set PY=py -3) || (set PY=python)
if not exist data\config.json %PY% tools\setup.py
if exist .venv\Scripts\python.exe goto run
echo Cai thu vien lan dau, mat vai phut...
%PY% -m venv .venv
.venv\Scripts\python -m pip install -q -r requirements.txt
:run
echo Mo app: http://localhost:8088
.venv\Scripts\python run.py
pause

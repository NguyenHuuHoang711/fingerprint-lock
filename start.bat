@echo off
REM Nha An Toan: bat module nuoc + hub. Lan dau tu tao config va cai thu vien.
cd /d "%~dp0"
where py >nul 2>nul && (set PY=py -3) || (set PY=python)
if not exist host\config.json %PY% host\tools\setup.py
if exist water\.venv goto water
echo Cai module nuoc lan dau, mat vai phut...
%PY% -m venv water\.venv
water\.venv\Scripts\python -m pip install -q -r water\requirements.txt
:water
if not exist water\data mkdir water\data
set SWG_SERVER_HOST=127.0.0.1
set SWG_DB_PATH=data\water.db
set SWG_MQTT_BIND=127.0.0.1
start "Module nuoc" /min cmd /c "cd /d water && .venv\Scripts\python run.py"
echo Mo app: http://localhost:8088
%PY% host\server.py
pause

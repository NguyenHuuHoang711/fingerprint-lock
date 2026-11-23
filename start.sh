#!/usr/bin/env bash
# Nha An Toan: bat module nuoc + hub. Lan dau tu tao config va cai thu vien cho module nuoc.
cd "$(dirname "$0")"
[ -f host/config.json ] || python3 host/tools/setup.py
if [ ! -d water/.venv ]; then
  echo "Cai module nuoc lan dau, mat vai phut..."
  python3 -m venv water/.venv && water/.venv/bin/pip install -q -r water/requirements.txt
fi
mkdir -p water/data
( cd water && SWG_SERVER_HOST=127.0.0.1 SWG_DB_PATH=data/water.db SWG_MQTT_BIND=127.0.0.1 \
    exec .venv/bin/python run.py > data/water.log 2>&1 ) &
WATER=$!
trap 'kill $WATER 2>/dev/null' EXIT
echo "Mo app: http://localhost:8088   (dien thoai cung WiFi: http://<IP may nay>:8088)"
python3 host/server.py

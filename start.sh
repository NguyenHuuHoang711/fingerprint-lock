#!/usr/bin/env bash
# Nha An Toan: mot server duy nhat (app + cua van tay + module nuoc + coi), cong 8088.
# Lan dau: tao data/config.json (in PIN) va cai thu vien vao .venv.
set -e
cd "$(dirname "$0")"
[ -f data/config.json ] || python3 tools/setup.py
if [ ! -x .venv/bin/python ]; then
  echo "Cai thu vien lan dau, mat vai phut..."
  python3 -m venv .venv
  .venv/bin/python -m pip install -q -r requirements.txt
fi
exec .venv/bin/python run.py

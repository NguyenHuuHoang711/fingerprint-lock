#!/usr/bin/env bash
cd "$(dirname "$0")"
[ -f config.json ] || python3 tools/setup.py
exec python3 server.py

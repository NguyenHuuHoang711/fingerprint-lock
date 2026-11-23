#!/usr/bin/env bash
# Mo duong HTTPS ra internet (quick tunnel, dia chi doi moi lan chay).
# Dung HOME rieng de khong vo tinh dung ~/.cloudflared/config.yml cua tunnel khac tren may.
D="${TMPDIR:-/tmp}/nat-cloudflared"
mkdir -p "$D"
HOME="$D" exec cloudflared tunnel --no-autoupdate --url http://127.0.0.1:8088

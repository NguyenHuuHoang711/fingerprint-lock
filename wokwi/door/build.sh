#!/usr/bin/env bash
# Bien dich firmware cua board cua cho mo phong Wokwi (VS Code): AS608 -> 3 nut bam, WiFi Wokwi-GUEST,
# broker = may that qua Private Gateway (host.wokwi.internal). Dung secrets.h that neu co (~/Arduino/esp32_combo).
set -eo pipefail
cd "$(dirname "$0")"
SRC=${SKETCH_DIR:-$HOME/Arduino/esp32_combo}
[ -f "$SRC/esp32_combo.ino" ] || SRC=../../firmware/esp32_combo
arduino-cli compile --fqbn esp32:esp32:esp32 --build-property "compiler.cpp.extra_flags=-DWOKWI ${EXTRA:-}" \
  --output-dir build "$SRC"
echo "Xong: wokwi/build/esp32_combo.ino.bin"

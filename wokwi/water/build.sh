#!/usr/bin/env bash
# Bien dich firmware nut do nuoc cho mo phong Wokwi (VS Code). Dung secrets.h neu dat canh firmware.
set -eo pipefail
cd "$(dirname "$0")"
T=$(mktemp -d)/esp32_smart_water_guardian
mkdir -p "$T"
cp ../../firmware/water/esp32_smart_water_guardian.ino "$T/"
[ -f ../../firmware/water/secrets.h ] && cp ../../firmware/water/secrets.h "$T/"
arduino-cli compile --fqbn esp32:esp32:esp32 --build-property "compiler.cpp.extra_flags=-DWOKWI" --output-dir build "$T"
echo "Xong: wokwi/water/build/esp32_smart_water_guardian.ino.bin"

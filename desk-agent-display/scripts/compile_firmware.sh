#!/bin/sh
# 只编译 T-Display-AMOLED-191-ArduinoGFX。不会选择串口，也不会烧录。
set -eu
cd "$(dirname "$0")/../firmware"
if [ "${1:-}" = "upload" ]; then
  echo "拒绝烧录。需要实板和明确恢复方案后再单独操作。" >&2
  exit 2
fi
if [ -x /opt/homebrew/bin/python3.11 ]; then
  exec /opt/homebrew/bin/python3.11 -m platformio run -e T-Display-AMOLED-191-ArduinoGFX
fi
exec python3 -m platformio run -e T-Display-AMOLED-191-ArduinoGFX

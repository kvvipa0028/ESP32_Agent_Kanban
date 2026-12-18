#!/bin/sh
# 无设备检查：Python 收集器测试，以及同一份固件逻辑的主机编译测试。
# 不扫描串口，不烧录。
set -eu
cd "$(dirname "$0")/.."

echo "== python unittest =="
PYTHONPATH=host python3 -m unittest discover -s tests -v

echo "== native firmware logic =="
mkdir -p build/native
c++ -std=c++17 -Wall -Wextra -Werror \
  -Wno-nullability-completeness -Wno-nullability-completeness-on-arrays \
  -I firmware/src \
  firmware/src/frame_parser.cpp \
  firmware/src/dashboard.cpp \
  firmware/src/link_engine.cpp \
  firmware/src/line_split.cpp \
  firmware/src/relay_session.cpp \
  firmware/src/relay_decode.cpp \
  firmware/src/wifi_setup.cpp \
  firmware/native/test_main.cpp \
  -o build/native/test_dashboard
./build/native/test_dashboard fixtures/plan_example_frame.json

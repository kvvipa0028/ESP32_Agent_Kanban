# 桌面 Agent 状态助手

v0.1 的无设备部分：两条并行会话的状态机、Mac 上的 Python/SQLite 收集器、终端预览、USB CDC 帧，以及 LILYGO T-Display-S3 AMOLED 1.91 寸（RM67162）的 Arduino 看板固件。

正常 Stop 在终端和固件里都显示「本轮结束」。它不是已交付，也不是待验收。Codex Desktop 固定显示「未接入」。USB 仍是默认路径。Wi‑Fi 拉取要手动打开，说明在 [docs/wifi-relay.md](docs/wifi-relay.md)。这版不接 NAS，也不安装真实 hook。

下面四条命令都在本目录执行。测试和预览不需要板子，也不需要安装 hook。

## 安装与运行测试

```bash
chmod +x scripts/run_host.sh
./scripts/run_host.sh
```

等价的两条命令：

```bash
PYTHONPATH=host python3 -m unittest discover -s tests -v
c++ -std=c++17 -Wall -Wextra -Werror \
  -Wno-nullability-completeness -Wno-nullability-completeness-on-arrays \
  -I firmware/src \
  firmware/src/frame_parser.cpp firmware/src/dashboard.cpp firmware/src/link_engine.cpp \
  firmware/native/test_main.cpp -o build/native/test_dashboard
./build/native/test_dashboard fixtures/plan_example_frame.json
```

主机测试只用 Python 标准库。固件逻辑测试编译的是 `firmware/src` 里的同一份解析和看板代码。

## 终端预览回放

```bash
PYTHONPATH=host python3 -m desk_agent_display preview \
  --fixture fixtures/two_sessions.jsonl --boot-id host-demo-1
```

这里打印的是每条生效事件之后的状态。重复的失败事件不会多出一行。`--boot-id host-demo-1` 用来对齐样例；只在终端里看时可以固定。

## 编译固件

```bash
chmod +x scripts/compile_firmware.sh
./scripts/compile_firmware.sh
```

脚本进入 `firmware/` 后只执行：

```bash
/opt/homebrew/bin/python3.11 -m platformio run -e T-Display-AMOLED-191-ArduinoGFX
```

环境与 LilyGo-AMOLED-Series `1f2f3fb67c646e1f8c5184a1640a4f1acc27d6f4` 的 `T-Display-AMOLED-191-ArduinoGFX` 对齐：pioarduino `55.03.311`，GFX Library for Arduino `1.6.9`，16 MB Flash，QSPI PSRAM，`USB CDC On Boot`。源码目录是 `firmware/src`，不会去编上游 Factory 示例。不设置烧录端口，也不烧录。

## 将回放发到指定串口

先安装 pyserial（只在真正发串口时需要）。端口必须写出来；有多支相似设备时不会自动挑，也不会烧录。

```bash
python3 -m pip install 'pyserial==3.5.*'
PYTHONPATH=host python3 -m desk_agent_display replay \
  --port /dev/cu.usbmodemXXX \
  --fixture fixtures/two_sessions.jsonl
```

省略 `--port` 或写成 `auto` 会直接退出。回放默认使用新的 `boot_id`，板子会整帧替换。不要复用旧的 `boot_id`，否则较小的序号会被拒绝。

收集器如果要留下重启前的状态：

```bash
PYTHONPATH=host python3 -m desk_agent_display serve \
  --once --db var/state.sqlite --spool var/spool
```

去掉 `--once` 会一直运行：队列里的新文件会立刻收走，并每 2 秒发一次心跳快照。hook 以后只应调用白名单写入，不能把原始 stdin 写进日志。这版没有把 hook 装进 Claude Code 或 Grok。

## 本机七工具看板

读取 Codex、Antigravity、Zcode、Cursor、Grok Build、OMP、Claude Code。用量来自 `omp usage` 和 `agy usage`；没有读数的工具显示 `--`，不估计百分比。只在终端看一次：

```bash
PYTHONPATH=host python3 -m desk_agent_display local
```

送到已经接上的板子，端口必须写明：

```bash
PYTHONPATH=host python3 -m desk_agent_display local --port /dev/cu.usbmodemXXX
```

## 目录

- `host/desk_agent_display/`：校验、状态机、SQLite、快照、终端预览、串口重连
- `fixtures/`：合成事件和两条会话的预期快照
- `firmware/`：PlatformIO 工程、帧解析、看板、按键和省屏逻辑
- `docs/protocol.md`：字段、状态和串口帧
- `docs/wiring-recovery.md`：以后上板时的接线和恢复边界

屏幕词只内置固定汉字。任务名用项目短名，例如 `DEMO`。

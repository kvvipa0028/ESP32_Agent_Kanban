# DAD-01～03 证据

记录时间：2026-12-18。工作区基线 `443f9bc6a3f5d0ac7383542f22a58190dabfabf1`（first commit）。本目录和计划正文都还没提交。没有推送，没有改 Claude / Grok 配置。

| 层 | 结果 |
| --- | --- |
| Host 测试 | 通过 |
| 固件编译 | 通过 |
| 实板验证 | 部分通过 |
| 真实 CLI 观测 | 未验证 |

主机检查命令：

```bash
./scripts/run_host.sh
```

退出码 0。其中 `python3` 3.9.6 跑通 18 个 unittest；Apple clang 21.0.0 编译并跑通固件逻辑测试，输出 `native checks 281 failed 0`。

固件编译命令（在 `firmware/`）：

```bash
/opt/homebrew/bin/python3.11 -m platformio run -e T-Display-AMOLED-191-ArduinoGFX
```

PlatformIO Core 6.2.0，Python 3.11.18。退出码 0，耗时 444.19 秒。应用约占用 RAM 26200/327680（8.0%），Flash 382172/6553600（5.8%）。

| 产物 | 字节 | SHA-256 |
| --- | --- | --- |
| `firmware/.pio/build/T-Display-AMOLED-191-ArduinoGFX/firmware.bin` | 390320 | `88800d119f81d6e5572b89c1b896e979b9d468f79ddbfbe8d5998f9c50ad8fef` |
| `firmware/.pio/build/T-Display-AMOLED-191-ArduinoGFX/firmware.factory.bin` | 455856 | `bda83d4169480d987164a56bf1f11c9c29090ef0c49808f972e4f870b650141a` |

`firmware.factory.bin` 含 bootloader，没有整片写入。随后按用户要求，用 `firmware.bin` 烧到 `/dev/cu.usbmodem14401`（ESP32-S3，MAC `84:fc:e6:64:9b:04`），esptool 校验通过。

实板画面：同一端口送出合成快照后，板子从 `ACK 1` 连续回了到 `ACK 309`。用户看过这块屏，确认显示符合预期。这次确认的是横屏看板、三条演示和「本轮结束」。按键 GPIO、拔插计时、连续运行 8 小时仍未测。

Host 侧已覆盖：两条并行会话互不覆盖、正常 Stop 显示「本轮结束」、同一事件 10 次只生效一次、终态不被 `started` 拉回、更早的 Stop 不覆盖更新的开始、重启后未结束回合变成「状态未知」、伪 prompt / 伪密钥 / 绝对路径不进入 SQLite、日志和预览、心跳序号递增、串口失败后重试、缺少端口或写成 `auto` 时退出码 2。

固件逻辑已覆盖：计划样例帧、坏 JSON、超长帧、旧序号、新 `boot_id` 整帧替换、6 秒后显示「数据过期」并清空任务、短按切换选中、长按按任务状态消除提醒、有未消除提醒时不熄屏。这些用的是主机时钟和同一份 C++ 源码，不是屏幕测时。

已在这块板上看到：USB 枚举、固件启动横幅 `DAD/1`、ACK 回传，以及用户确认的合成演示画面。

仍未验证：非 BOOT 按键的实际 GPIO（固件保持 `-1`）、1 秒内刷新的秒表测量、拔插恢复、连续运行 8 小时、Claude Code 与 Grok Build 的真实事件和安装版本。

# ESP32 Agent Kanban

Mac 上的桌面 Agent 状态助手。它读取本机 Codex、Antigravity、Zcode、Cursor、Grok Build、OMP、Claude Code 的任务和用量，通过 USB 串口显示在 LILYGO T-Display-S3 AMOLED 1.91 寸屏幕上。

默认只走 USB，不保存提示词、对话正文或密钥。Wi‑Fi 拉取是单独打开的，见 [desk-agent-display/docs/wifi-relay.md](desk-agent-display/docs/wifi-relay.md)。

## 实机画面

每一行先显示任务状态，再显示用量。有任务时显示数字，没有任务时显示「空闲」。

![任务页：Codex、Cursor、Grok Build 各有 1 个进行中的任务](微信图片_20261218173834_327_2014.jpg)

用量跟在任务状态后面。Codex、Antigravity、Grok Build 显示已用百分比。Zcode 显示编码套餐是否可用（`PLAN` 或 `NOPLAN`）。Cursor 显示订阅档，例如 `ULTRA`。Claude Code 和 OMP 不显示用量。

![用量页：Codex 7%，Antigravity 62%，Zcode PLAN，Cursor ULTRA，Grok Build 4%](微信图片_20261218173836_328_2014.jpg)

某个任务结束时，任务页对应的一行会改成项目文件夹名，并显示「本轮结束」，大约停留 20 秒，然后回到剩余任务数。查不到新数据时，保留上一次的状态和用量。

## 硬件

- 板子：LILYGO T-Display-S3 AMOLED 1.91（RM67162，横屏 536×240）
- 连接：USB CDC。Wi‑Fi 默认关闭，插电不会自动切换
- IO21 是状态键。BOOT（GPIO0）只用于下载，RST 是硬件复位

## 运行

源码在 [`desk-agent-display`](desk-agent-display)。在该目录执行，端口要写明，不会自动选择：

```bash
cd desk-agent-display
PYTHONPATH=host python3 -m desk_agent_display local --port /dev/cu.usbmodemXXX
```

只在终端看一次、不连板子：

```bash
PYTHONPATH=host python3 -m desk_agent_display local
```

## 蓝牙配网

安卓应用在 [`desk-agent-provision`](desk-agent-provision)。目标系统是安卓 17，安卓 12 及以上可以安装。它按板子现有的蓝牙命令写入 Wi-Fi、中继地址、读令牌和证书。

主机测试和固件编译说明见 [desk-agent-display/README.md](desk-agent-display/README.md)。

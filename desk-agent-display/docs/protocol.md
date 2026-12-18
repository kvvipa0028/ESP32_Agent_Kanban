# 协议 v1

采集器只接受下面 8 个字段。其它字段直接丢掉，不进日志、SQLite 或串口。

`v` `event_id` `agent` `session_id` `turn_id` `event` `ts` `project_alias`

- `v` 必须是整数 1。
- `agent` 只允许 `claude` 或 `grok`。Codex 事件会被拒绝；屏幕上固定显示「未接入」。
- `event` 只允许 `started` `stopped` `failed` `cancelled`。
- `ts` 形如 `2026-12-18T01:00:00Z`，按字符串比较先后。
- `session_id`、`turn_id`、`project_alias` 各 1–16 个字符，只含字母、数字、`_`、`-`。这样拼出来的 `agent:session:turn` 不超过 40 个字符，也能放进 1 KiB 帧。
- `event_id` 1–64 个字符，字符集同上。

状态只从「进行中」走到终态。终态不能被同一回合更晚的 `started` 拉回去。时间更早的终态也不能覆盖已经记下的更新证据。新回合必须用新的 `turn_id`。

| 事件 | 快照 state | 屏幕文字 |
| --- | --- | --- |
| started | running | 进行中 |
| stopped | ended | 本轮结束 |
| failed | failed | 失败 |
| cancelled | cancelled | 已取消 |
| 收集器重启时仍为 running | unknown | 状态未知 |

`stopped` 只表示这一轮 CLI 正常 Stop。计数进「已结束」，文字用「本轮结束」。

顶栏计数：进行中 = running，需关注 = failed + cancelled + unknown，已结束 = ended。一帧最多 7 行。任务回合预览仍只放最要紧的 3 条；本机七工具看板会把 7 行一次送出，并可以带可选的 `pct`（0–100，已用额度）。没有 `pct` 时不画百分比。Claude Code 和 OMP 不带用量。Zcode 显示编码套餐是否可用（`PLAN` 或 `NOPLAN`）。Cursor 显示本机订阅档，例如 `ULTRA`。这两项都不是百分比。

串口是一行一个 UTF-8 JSON，末尾 LF。不含 LF 时不超过 1024 字节。字段顺序与样例一致：

```json
{"v":1,"boot_id":"host-demo-1","seq":1,"counts":{"running":1,"attention":0,"ended":0},"rows":[{"key":"claude:s1:t1","agent":"claude","label":"DEMO","state":"running"}]}
```

同一 `boot_id` 只接受更大的 `seq`，心跳也加 1。新的 `boot_id` 整帧替换。非法 JSON、超长帧、旧序号都不刷新 6 秒超时。6 秒没有有效帧时清空任务，显示「数据过期」；开机后还没收到帧则显示「未连接」。这两种都不是任务失败。

联调时固件对每个接受的帧回 `ACK <seq>`。ACK 只说明帧到了单片机，不说明屏幕已经画对。

短按在当前最多 3 行之间移动选中框。长按 600 ms 按「任务键 + 状态」记住本地提醒；同样的心跳不会再次亮起，状态变了才会。长按不回写收集器。空闲 60 秒降亮度，5 分钟熄屏；有未消除的需关注，或链路过期时，保持可读亮度。

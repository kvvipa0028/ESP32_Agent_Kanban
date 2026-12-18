# Wi‑Fi 中继

Mac 收集器仍产生原来的 USB 快照。旁边的发布进程把最新快照 `POST` 到中继，ESP32 在手动切到 Wi‑Fi 后每 2 秒 `GET` 一次。任务状态、计数和画面仍走原来的解析与看板。插电默认是 USB，不会自动改走 Wi‑Fi。

公网中继能看到快照正文。这里没有端到端加密。公司项目数据未经许可不要指向公网；先用 `DEMO` 这类短别名。

现有 USB 快照最多 7 行、编码后不超过 1 KiB。中继按这个上限收，不另收成 3 行，否则现在的七工具看板发不出去。

## 本地三端

中继只监听回环地址。复制 `relay/config.example.json`，换成各自至少 16 位的写令牌和读令牌，不要提交 `relay/config.json`。

```bash
cd desk-agent-display
PYTHONPATH=relay python3 -m desk_relay \
  --config relay/config.json \
  --db var/relay.sqlite \
  --bind 127.0.0.1 --port 8787
```

另一个终端把看板镜像成本地文件，并继续走 USB。公网失败不会挡住串口：

```bash
PYTHONPATH=host python3 -m desk_agent_display local \
  --port /dev/cu.usbmodemXXX \
  --mirror var/latest.snapshot.json
```

发布进程单独起。写令牌放在 `chmod 600` 的文件里，或放进钥匙串。公网地址必须是 `https://…/v1/snapshot`；明文只允许 `127.0.0.1` 和 `localhost`。

```bash
PYTHONPATH=host python3 -m desk_agent_display publish \
  --watch var/latest.snapshot.json \
  --url http://127.0.0.1:8787/v1/snapshot \
  --token-file ~/.config/desk-agent/write.token \
  --db var/upload.sqlite
```

停发布进程用 Ctrl-C。可选的登录项模板在 `mac/com.deskagent.publish.plist.example`，`RunAtLoad` 默认是 false，复制到 `~/Library/LaunchAgents` 之前先改路径。停用是 `launchctl bootout gui/$UID ~/Library/LaunchAgents/com.deskagent.publish.plist`。

状态没变时每 5 秒发一次心跳。收集器停了约 8 秒后不再把旧快照续期。中继超过 15 秒没有更高序号，就告诉板子来源离线。

序号冲突时发布进程会停。先看水位，再显式对齐，不要从 0 重传：

```bash
PYTHONPATH=host python3 -m desk_agent_display publish \
  --url http://127.0.0.1:8787/v1/snapshot \
  --token-file ~/.config/desk-agent/write.token \
  --db var/upload.sqlite \
  --sync-seq
```

水位接口是写令牌的 `GET /v1/watermark`，只返回序号。

## 蓝牙配网

板子广播名是 `ESP_Codex_KANBan`。手机或本机脚本按行写入和 USB 相同的 `WCFG` 命令，包括 Wi‑Fi、地址、读令牌和证书。配齐并保存后才会切到 Wi‑Fi；已经配过的板子重新上电会自己连上。

```bash
python3 -m pip install bleak
python3 scripts/ble_provision.py --ssid 你的2.4G网络 --password 你的密码
```

安卓手机用仓库里的 [`desk-agent-provision`](../../desk-agent-provision)。目标版本是安卓 17，写入的是同一套 `WCFG` 命令。

## 板子

USB 串口一行一条命令，密码和令牌不会回显。

```text
WCFG ssid 你的网络
WCFG pass 你的密码
WCFG url https://desk-relay.example/v1/snapshot
WCFG token 板子的读令牌
WCFG ca-begin
-----BEGIN CERTIFICATE-----
...
-----END CERTIFICATE-----
WCFG ca-end
WCFG save
WCFG mode wifi
```

`WCFG show` 只显示有没有配过，不显示内容。`WCFG mode usb` 切回串口。重启后即使 NVS 里有密码，模式仍是 USB，要再发一次 `WCFG mode wifi`。地址必须是 `https://主机/v1/snapshot`。证书校验失败不会改成明文，源码里也没有跳过校验的开关。没有可信时间时不发起请求。

屏幕上的任务词不变。链路另有三句话：中继说没有新鲜快照是「来源离线」；6 秒没有认证通过的响应是「中继不可达」；令牌被拒是「鉴权失败」。这三种都会清掉任务行，不会显示成「无任务」。同一条快照被重复拉到时只续计时，不重放已经按掉的提醒。

## 阿里云，尚未批准

下面这些还没做，做之前要把改动和回滚交给 Tony：

- 沿用现有 ECS 和 443 反代，只加独立子域名 `desk-relay.example`。
- 新增低权限用户 `desk-relay`，不要复用管理面板的账号。
- 应用只监听 `127.0.0.1:8787`。安全组不放行 8787，不改 SSH。
- 反代片段在 `relay/deploy/nginx-location.conf`，systemd 单元在 `relay/deploy/desk-relay.service`。

操作顺序：备份现有反代配置，放入独立 server 块，`nginx -t` 通过后再 reload。证书沿用这台机器现有的签发方式。续期后用板子重做一次握手。

回滚顺序：板子 `WCFG mode usb`，停 Mac 发布进程，撤销读写令牌，停 `desk-relay` 服务并删掉这次加的 server 块，保留其他站点。水位库可以留下，里面没有快照正文。

轮换令牌：改中继配置里的对应令牌并重启服务，再更新 Mac 文件或板子的 `WCFG token`。旧令牌立即失效。不要把新令牌写进仓库。

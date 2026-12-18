# IM-01 基线

记录时间：2026-12-18。无线改动在分支 `wifi-relay` 上，起点是有线版提交 `5795fc7c6b78189a347ed6702faac9d0b27af934`（Show per-agent task counts and usage on the board）。

有线回归命令仍是：

```bash
cd desk-agent-display
./scripts/run_host.sh
./scripts/compile_firmware.sh
```

主机测试不需要板子。固件编译不烧录。

这次开工时 `/dev/cu.usb*` 没有设备，所以没有对 `5795fc7` 再做一次 USB 实机回归。`docs/evidence.md` 里的烧录和画面确认属于更早的固件，不能算这次提交的实机通过。

阿里云只做了只读结论：当前环境没有可用的 ECS、子域名、部署账号或 443 占用者记录。按实施计划，缺部署权限时先做本地三端，不改线上反代、安全组或 SSH。

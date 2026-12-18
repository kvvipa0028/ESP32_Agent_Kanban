#!/usr/bin/env python3
"""把 Wi-Fi 和中继参数写进正在广播 ESP_Codex_KANBan 的板子。"""

from __future__ import annotations

import argparse
import asyncio
import sys
from pathlib import Path

NAME = "ESP_Codex_KANBan"
SERVICE = "6b616e62-0001-4b4e-8a01-657370333273"
WRITE = "6b616e62-0002-4b4e-8a01-657370333273"
STATUS = "6b616e62-0003-4b4e-8a01-657370333273"
ROOT = Path(__file__).resolve().parents[1]


def load_tokens(path: Path) -> dict:
    found = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        if "=" not in line:
            continue
        key, value = line.split("=", 1)
        found[key.strip()] = value.strip()
    if "read" not in found:
        raise SystemExit("令牌文件里没有读令牌")
    return found


async def run(args) -> int:
    try:
        from bleak import BleakClient, BleakScanner
    except ImportError:
        print("需要先安装 bleak：python3 -m pip install bleak", file=sys.stderr)
        return 2

    print("正在寻找", NAME)
    device = await BleakScanner.find_device_by_name(NAME, timeout=20)
    if device is None:
        print("没有找到广播", NAME, file=sys.stderr)
        return 1

    notes = []

    def on_notify(_handle, data: bytearray) -> None:
        text = bytes(data).decode("utf-8", "replace").strip()
        notes.append(text)
        print(text)

    async with BleakClient(device) as client:
        try:
            await client.exchange_mtu(247)
        except Exception:
            pass
        await client.start_notify(STATUS, on_notify)

        async def send(line: str) -> None:
            before = len(notes)
            payload = (line + "\n").encode("utf-8")
            for offset in range(0, len(payload), 180):
                await client.write_gatt_char(WRITE, payload[offset : offset + 180], response=True)
            for _ in range(30):
                if len(notes) > before:
                    return
                await asyncio.sleep(0.1)
            print("没有收到回复:", line.split(" ", 2)[0], file=sys.stderr)

        await send("WCFG ssid " + args.ssid)
        await send("WCFG pass " + args.password)
        await send("WCFG url " + args.url)
        await send("WCFG token " + args.token)
        await send("WCFG ca-begin")
        for line in Path(args.ca).read_text(encoding="utf-8").splitlines():
            if line.strip():
                await send(line)
        await send("WCFG ca-end")
        await send("WCFG save")
        await send("WCFG mode wifi")
        await send("WCFG show")
    failed = [item for item in notes if item.startswith("WERR")]
    return 1 if failed else 0


def main() -> int:
    parser = argparse.ArgumentParser(description="蓝牙配网到 ESP_Codex_KANBan")
    parser.add_argument("--ssid", required=True)
    parser.add_argument("--password", default="")
    parser.add_argument("--url", default="https://desk-relay.example/v1/snapshot")
    parser.add_argument("--token-file", default=str(ROOT / "var" / "aliyun" / "tokens.txt"))
    parser.add_argument("--ca", default=str(ROOT / "var" / "aliyun" / "ca.pem"))
    args = parser.parse_args()
    tokens = load_tokens(Path(args.token_file))
    args.token = tokens["read"]
    if not Path(args.ca).is_file():
        print("找不到证书", args.ca, file=sys.stderr)
        return 2
    return asyncio.run(run(args))


if __name__ == "__main__":
    sys.exit(main())

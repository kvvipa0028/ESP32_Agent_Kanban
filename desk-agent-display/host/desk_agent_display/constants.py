from __future__ import annotations

import json
import uuid
from pathlib import Path

_CACHE = None


def protocol() -> dict:
    global _CACHE
    if _CACHE is None:
        path = Path(__file__).resolve().parents[2] / "protocol" / "v1.json"
        _CACHE = json.loads(path.read_text(encoding="utf-8"))
    return _CACHE


def new_boot_id() -> str:
    return "host-" + uuid.uuid4().hex[:8]


def resolve_boot_id(value: str) -> str:
    boot_id = value.strip() if value else ""
    if not boot_id:
        boot_id = new_boot_id()
    pattern_ok = 1 <= len(boot_id) <= protocol()["max_boot_id"]
    allowed = set("ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789_-")
    if not pattern_ok or any(char not in allowed for char in boot_id):
        raise ValueError("boot_id")
    return boot_id

from __future__ import annotations

import json
from pathlib import Path

from desk_agent_display.validate import validate, whitelist


def enqueue(spool, raw) -> Path:
    """原子写入白名单事件。收集器没启动时调用方也能立刻返回。"""
    event = whitelist(raw)
    validate(event)
    root = Path(spool)
    inbox = root / "inbox"
    inbox.mkdir(parents=True, exist_ok=True)
    seq_path = root / "seq"
    current = 0
    if seq_path.exists():
        current = int(seq_path.read_text(encoding="utf-8") or "0")
    current += 1
    seq_path.write_text(str(current), encoding="utf-8")
    final = inbox / "{:08d}.json".format(current)
    temporary = inbox / ".{:08d}.json.tmp".format(current)
    payload = json.dumps(event, ensure_ascii=False, separators=(",", ":")) + "\n"
    temporary.write_text(payload, encoding="utf-8")
    temporary.replace(final)
    return final


def drain(spool) -> list:
    inbox = Path(spool) / "inbox"
    if not inbox.exists():
        return []
    items = []
    for path in sorted(inbox.glob("[0-9]*.json")):
        try:
            value = json.loads(path.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            path.unlink()
            continue
        if not isinstance(value, dict):
            path.unlink()
            continue
        items.append((path, value))
    return items

from __future__ import annotations

import json
import logging
from pathlib import Path

from desk_agent_display.errors import Rejected
from desk_agent_display.snapshot import build_snapshot
from desk_agent_display.store import Store
from desk_agent_display.validate import event_id_is_loggable, validate, whitelist

LOG = logging.getLogger("desk_agent_display")
TERMINAL = frozenset({"ended", "failed", "cancelled"})
EVENT_STATE = {
    "started": "running",
    "stopped": "ended",
    "failed": "failed",
    "cancelled": "cancelled",
}


def next_state(turn: dict | None, event: dict) -> str | None:
    mapped = EVENT_STATE[event["event"]]
    if turn is None:
        return mapped
    if turn["state"] in TERMINAL:
        return None
    if event["ts"] < turn["evidence_ts"]:
        return None
    if turn["state"] == "unknown":
        if mapped in TERMINAL:
            return mapped
        return None
    if turn["state"] == "running":
        if mapped == "running":
            return None
        return mapped
    return None


def apply_event(store: Store, raw) -> str:
    try:
        event = whitelist(raw)
        validate(event)
    except Rejected:
        return "rejected"
    conn = store.conn
    conn.execute("BEGIN IMMEDIATE")
    try:
        if store.has_event(event["event_id"]):
            conn.execute("COMMIT")
            return "duplicate"
        store.insert_event(event)
        turn = store.get_turn(event["agent"], event["session_id"], event["turn_id"])
        mapped = next_state(turn, event)
        if mapped is None:
            conn.execute("COMMIT")
            return "ignored"
        store.upsert_turn(event, mapped)
        conn.execute("COMMIT")
        return "applied"
    except Exception:
        conn.execute("ROLLBACK")
        raise


def apply_and_log(store: Store, raw) -> str:
    result = apply_event(store, raw)
    event_id = raw.get("event_id") if isinstance(raw, dict) else None
    if event_id_is_loggable(event_id):
        LOG.info("ingest %s %s", event_id, result)
    else:
        LOG.info("ingest rejected")
    return result


def load_events(path) -> list:
    events = []
    text = Path(path).read_text(encoding="utf-8")
    for line in text.splitlines():
        if not line.strip():
            continue
        try:
            value = json.loads(line)
        except json.JSONDecodeError:
            events.append(None)
            continue
        events.append(value if isinstance(value, dict) else None)
    return events


def fold_events(events, boot_id: str = "host-demo-1"):
    """按生效事件给出快照序列。不含启动空帧，也不含心跳。"""
    store = Store(":memory:", boot_id=boot_id)
    snapshots = []
    results = []
    seq = 0
    try:
        for raw in events:
            result = apply_event(store, raw)
            results.append(result)
            if result == "applied":
                seq += 1
                snapshots.append(build_snapshot(store.turns(), boot_id, seq))
    finally:
        store.close()
    return snapshots, results

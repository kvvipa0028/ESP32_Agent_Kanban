from __future__ import annotations

import re
from typing import Any

from desk_agent_display.constants import protocol
from desk_agent_display.errors import Rejected

FIELDS = (
    "v",
    "event_id",
    "agent",
    "session_id",
    "turn_id",
    "event",
    "ts",
    "project_alias",
)
AGENTS = frozenset({"claude", "grok"})
EVENTS = frozenset({"started", "stopped", "failed", "cancelled"})
TS_RE = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$")


def _ident(value: Any, limit: int) -> bool:
    if not isinstance(value, str) or not 1 <= len(value) <= limit:
        return False
    for char in value:
        ok = ("A" <= char <= "Z") or ("a" <= char <= "z") or ("0" <= char <= "9")
        if not ok and char not in "_-":
            return False
    return True


def whitelist(raw: Any) -> dict:
    """只复制合同字段。多余的 prompt、密钥、路径不会进入返回值。"""
    if not isinstance(raw, dict):
        raise Rejected("not-object")
    event = {}
    for key in FIELDS:
        if key not in raw:
            raise Rejected("missing-field")
        event[key] = raw[key]
    return event


def validate(event: dict) -> None:
    rules = protocol()
    if type(event.get("v")) is not int or event["v"] != rules["version"]:
        raise Rejected("version")
    if not _ident(event.get("event_id"), rules["max_event_id"]):
        raise Rejected("event_id")
    if event.get("agent") not in AGENTS:
        raise Rejected("agent")
    if not _ident(event.get("session_id"), rules["max_session_id"]):
        raise Rejected("session_id")
    if not _ident(event.get("turn_id"), rules["max_turn_id"]):
        raise Rejected("turn_id")
    if event.get("event") not in EVENTS:
        raise Rejected("event")
    if not isinstance(event.get("ts"), str) or TS_RE.fullmatch(event["ts"]) is None:
        raise Rejected("ts")
    if not _ident(event.get("project_alias"), rules["max_alias"]):
        raise Rejected("alias")


def event_id_is_loggable(value: Any) -> bool:
    return _ident(value, protocol()["max_event_id"])

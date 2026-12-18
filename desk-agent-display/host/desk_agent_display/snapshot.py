from __future__ import annotations

import json

PRIORITY = {
    "failed": 0,
    "cancelled": 1,
    "unknown": 2,
    "running": 3,
    "ended": 4,
}
ATTENTION = frozenset({"failed", "cancelled", "unknown"})


def build_snapshot(turns: list, boot_id: str, seq: int) -> dict:
    ordered = sorted(turns, key=lambda turn: turn["evidence_ts"], reverse=True)
    ordered = sorted(ordered, key=lambda turn: PRIORITY[turn["state"]])
    counts = {"running": 0, "attention": 0, "ended": 0}
    for turn in ordered:
        state = turn["state"]
        if state == "running":
            counts["running"] += 1
        elif state == "ended":
            counts["ended"] += 1
        elif state in ATTENTION:
            counts["attention"] += 1
        else:
            raise RuntimeError("unknown turn state")
    rows = []
    for turn in ordered[:3]:
        rows.append(
            {
                "key": "{agent}:{session}:{turn}".format(
                    agent=turn["agent"],
                    session=turn["session_id"],
                    turn=turn["turn_id"],
                ),
                "agent": turn["agent"],
                "label": turn["project_alias"],
                "state": turn["state"],
            }
        )
    return {
        "v": 1,
        "boot_id": boot_id,
        "seq": seq,
        "counts": counts,
        "rows": rows,
    }


def encode_snapshot(snapshot: dict) -> str:
    body = json.dumps(snapshot, ensure_ascii=False, separators=(",", ":"))
    if len(body.encode("utf-8")) > 1024:
        raise RuntimeError("frame exceeds 1024 bytes")
    return body

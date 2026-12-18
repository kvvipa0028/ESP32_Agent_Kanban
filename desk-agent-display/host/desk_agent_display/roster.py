from __future__ import annotations

import json
import os
import shutil
import subprocess
import time
from pathlib import Path

from desk_agent_display.preview import format_snapshot
from desk_agent_display.snapshot import encode_snapshot

ROSTER = (
    ("codex", "Codex"),
    ("agy", "Antigravity"),
    ("zcode", "Zcode"),
    ("cursor", "Cursor"),
    ("grok", "GrokBuild"),
    ("omp", "OMP"),
    ("claude", "ClaudeCode"),
)

APP_PATHS = {
    "codex": "/Applications/Codex.app",
    "agy": "/Applications/Antigravity.app",
    "zcode": "/Applications/ZCode.app",
    "cursor": "/Applications/Cursor.app",
    "grok": "/Applications/Grok Build.app",
    "claude": "/Applications/Claude.app",
}

NO_PERCENT = {"claude", "omp", "zcode", "cursor"}
METER_AGENTS = {"zcode", "cursor"}

BINARIES = {
    "codex": "codex",
    "agy": "agy",
    "grok": "grok",
    "omp": "omp",
    "claude": "claude",
    "cursor": "cursor",
}


def _pct(fraction) -> int | None:
    if isinstance(fraction, bool) or not isinstance(fraction, (int, float)):
        return None
    value = int(round(float(fraction) * 100))
    if value < 0:
        return 0
    if value > 100:
        return 100
    return value


def pct_from_omp(data) -> dict:
    found = {"codex": None, "grok": None}
    if not isinstance(data, dict):
        return found
    for report in data.get("reports") or []:
        if not isinstance(report, dict):
            continue
        limits = [item for item in (report.get("limits") or []) if isinstance(item, dict)]
        provider = report.get("provider")
        if provider == "openai-codex":
            values = [
                _pct((item.get("amount") or {}).get("usedFraction")) for item in limits
            ]
            values = [item for item in values if item is not None]
            found["codex"] = max(values) if values else None
        elif provider == "xai-oauth":
            for item in limits:
                label = item.get("label") or ""
                if "Grok Build" in label:
                    found["grok"] = _pct((item.get("amount") or {}).get("usedFraction"))
    return found


def pct_from_agy(data) -> int | None:
    groups = (((data or {}).get("command") or {}).get("data") or {}).get("groups") or []
    best = None
    for group in groups:
        if not isinstance(group, dict):
            continue
        for bucket in group.get("buckets") or []:
            if not isinstance(bucket, dict):
                continue
            remaining = bucket.get("remaining_fraction")
            if isinstance(remaining, bool) or not isinstance(remaining, (int, float)):
                continue
            used = 1.0 - float(remaining)
            best = used if best is None else max(best, used)
    return _pct(best)


def command_base(line: str) -> str:
    part = line.strip().split(" ", 1)[0]
    return part.rsplit("/", 1)[-1]


def states_from_processes(lines, installed, grok_pids=()) -> dict:
    alive = set()
    for pid in grok_pids:
        if isinstance(pid, int) and pid > 0 and _pid_alive(pid):
            alive.add(pid)
    states = {}
    for agent, _label in ROSTER:
        states[agent] = "idle" if agent in installed else "absent"

    def hit(name: str, deny: tuple) -> bool:
        for line in lines:
            if command_base(line) != name:
                continue
            if any(word in line for word in deny):
                continue
            return True
        return False

    if "grok" in installed and (alive or hit("grok", ("grok usage",))):
        states["grok"] = "running"
    if "codex" in installed and hit("codex", ("app-server",)):
        states["codex"] = "running"
    if "claude" in installed and hit("claude", ("--help",)):
        states["claude"] = "running"
    if "omp" in installed and hit("omp", ("omp usage", "omp stats")):
        states["omp"] = "running"
    if "agy" in installed and hit("agy", ("agy usage", "--hub")):
        states["agy"] = "running"
    return states


def _pid_alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except OSError:
        return False
    return True


def zcode_meter(data) -> str | None:
    items = ((data or {}).get("entryStatus") or {}).get("items") or {}
    if not isinstance(items, dict):
        return None
    plans = {
        key: value
        for key, value in items.items()
        if "coding-plan" in key and isinstance(value, dict)
    }
    if not plans:
        return None
    if any(item.get("status") == "available" for item in plans.values()):
        return "PLAN"
    return "NOPLAN"


def cursor_meter(membership, status) -> str | None:
    if not isinstance(membership, str):
        return None
    label = "".join(char for char in membership if char.isalnum()).upper()[:8]
    if not label:
        return None
    if isinstance(status, str) and status.lower() not in {"active", "trialing"}:
        return "OFF"
    return label


def build_rows(pcts: dict, states: dict, meters=None) -> list:
    rows = []
    running = attention = ended = 0
    for agent, label in ROSTER:
        state = states.get(agent, "absent")
        if state == "running":
            running += 1
        elif state == "ended":
            ended += 1
        elif state in {"failed", "cancelled", "unknown"}:
            attention += 1
        row = {
            "key": "{}:local:board".format(agent),
            "agent": agent,
            "label": label,
            "state": state,
        }
        pct = None if agent in NO_PERCENT else pcts.get(agent)
        if pct is not None:
            row["pct"] = pct
        meter = (meters or {}).get(agent)
        if agent in METER_AGENTS and isinstance(meter, str) and meter:
            row["meter"] = meter
        rows.append(row)
    return rows, {"running": running, "attention": attention, "ended": ended}


def roster_snapshot(rows, counts, boot_id: str, seq: int) -> dict:
    return {
        "v": 1,
        "boot_id": boot_id,
        "seq": seq,
        "counts": counts,
        "rows": rows,
    }


def _run_json(argv) -> dict | None:
    try:
        completed = subprocess.run(
            argv,
            check=False,
            capture_output=True,
            timeout=25,
        )
    except (OSError, subprocess.TimeoutExpired):
        return None
    if completed.returncode != 0:
        return None
    try:
        data = json.loads(completed.stdout.decode("utf-8"))
    except (UnicodeError, json.JSONDecodeError):
        return None
    return data if isinstance(data, dict) else None


def installed_agents() -> set:
    found = set()
    for agent, binary in BINARIES.items():
        if shutil.which(binary):
            found.add(agent)
    for agent, path in APP_PATHS.items():
        if Path(path).exists():
            found.add(agent)
    if shutil.which("omp"):
        found.add("omp")
    return found


def grok_session_pids() -> list:
    path = Path.home() / ".grok" / "active_sessions.json"
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return []
    pids = []
    if isinstance(data, list):
        for item in data:
            if isinstance(item, dict) and isinstance(item.get("pid"), int):
                pids.append(item["pid"])
    return pids


def process_lines() -> list:
    try:
        completed = subprocess.run(
            ["ps", "-ax", "-o", "command="],
            check=False,
            capture_output=True,
            timeout=5,
        )
    except (OSError, subprocess.TimeoutExpired):
        return []
    return completed.stdout.decode("utf-8", "replace").splitlines()


def read_zcode_meter() -> str | None:
    path = Path.home() / ".zcode" / "v2" / "coding-plan-cache.json"
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    return zcode_meter(data)


def read_cursor_meter() -> str | None:
    path = Path.home() / "Library/Application Support/Cursor/User/globalStorage/state.vscdb"
    if not path.exists():
        return None
    try:
        import sqlite3

        connection = sqlite3.connect("file:{}?mode=ro".format(path), uri=True)
        try:
            membership = _cursor_value(connection, "cursorAuth/stripeMembershipType")
            status = _cursor_value(connection, "cursorAuth/stripeSubscriptionStatus")
        finally:
            connection.close()
    except sqlite3.Error:
        return None
    return cursor_meter(membership, status)


def _cursor_value(connection, key: str):
    row = connection.execute("SELECT value FROM ItemTable WHERE key = ?", (key,)).fetchone()
    if row is None:
        return None
    value = row[0]
    if isinstance(value, bytes):
        value = value.decode("utf-8", "replace")
    if isinstance(value, str) and value.startswith('"') and value.endswith('"'):
        try:
            value = json.loads(value)
        except json.JSONDecodeError:
            return value
    return value


def read_meters() -> dict:
    return {"zcode": read_zcode_meter(), "cursor": read_cursor_meter()}


def read_usage() -> dict:
    pcts = {agent: None for agent, _label in ROSTER}
    omp_data = _run_json(["omp", "usage", "--json", "--redact"])
    if omp_data is not None:
        pcts.update(pct_from_omp(omp_data))
    agy_data = _run_json(["agy", "usage", "--json"])
    agy_pct = pct_from_agy(agy_data)
    if agy_pct is not None:
        pcts["agy"] = agy_pct
    return pcts


def current_rows():
    pcts = read_usage()
    meters = read_meters()
    states = states_from_processes(
        process_lines(), installed_agents(), grok_session_pids()
    )
    return build_rows(pcts, states, meters)


def serve_local(port: str, interval_s: float = 3.0, probe_s: float = 20.0) -> int:
    from desk_agent_display.constants import new_boot_id
    from desk_agent_display.serial_link import SerialLink

    boot_id = new_boot_id()
    link = SerialLink(port) if port else None
    pcts = {agent: None for agent, _label in ROSTER}
    meters = {}
    last_probe = 0.0
    seq = 0
    try:
        while True:
            now = time.monotonic()
            if now - last_probe >= probe_s:
                pcts = read_usage()
                meters = read_meters()
                last_probe = now
            states = states_from_processes(
                process_lines(), installed_agents(), grok_session_pids()
            )
            rows, counts = build_rows(pcts, states, meters)
            seq += 1
            snapshot = roster_snapshot(rows, counts, boot_id, seq)
            text = format_snapshot(snapshot)
            if link is None:
                print(text)
                return 0
            link.send((encode_snapshot(snapshot) + "\n").encode("utf-8"))
            print(text)
            print("---")
            time.sleep(interval_s)
    except KeyboardInterrupt:
        return 0
    finally:
        if link is not None:
            link.close()

from __future__ import annotations

import json
import os
import shutil
import subprocess
import threading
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
TASK_DONE_S = 20.0
ZCODE_HELPERS = {"plugin-workspace"}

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
            found["codex"] = _codex_windows(limits)
        elif provider == "xai-oauth":
            for item in limits:
                label = item.get("label") or ""
                if "Grok Build" in label:
                    found["grok"] = _pct((item.get("amount") or {}).get("usedFraction"))
    return found


def _codex_windows(limits) -> dict | None:
    five = None
    week = None
    for item in limits:
        label = str(item.get("label") or "").casefold()
        value = _pct((item.get("amount") or {}).get("usedFraction"))
        if value is None:
            continue
        if "5" in label and "hour" in label:
            five = value if five is None else max(five, value)
        elif ("7" in label and "day" in label) or "week" in label:
            week = value if week is None else max(week, value)
    if five is None and week is None:
        return None
    return {"h": five, "w": week}


def _bucket_window(bucket: dict) -> str | None:
    text = " ".join(
        str(bucket.get(key) or "") for key in ("window", "id", "name")
    ).casefold()
    if "5h" in text or "5 hour" in text or "five hour" in text:
        return "h"
    if "week" in text:
        return "w"
    return None


def _gemini_group(name) -> bool:
    if not isinstance(name, str):
        return False
    folded = name.casefold()
    return "gemini" in folded and "claude" not in folded and "gpt" not in folded


def pct_from_agy(data) -> dict | None:
    """Gemini 的 5 小时和周额度。Claude / GPT 分组不显示。"""
    groups = (((data or {}).get("command") or {}).get("data") or {}).get("groups") or []
    five = None
    week = None
    for group in groups:
        if not isinstance(group, dict) or not _gemini_group(group.get("name")):
            continue
        for bucket in group.get("buckets") or []:
            if not isinstance(bucket, dict):
                continue
            kind = _bucket_window(bucket)
            if kind is None:
                continue
            remaining = bucket.get("remaining_fraction")
            if isinstance(remaining, bool) or not isinstance(remaining, (int, float)):
                continue
            used = _pct(1.0 - float(remaining))
            if used is None:
                continue
            if kind == "h":
                five = used if five is None else max(five, used)
            else:
                week = used if week is None else max(week, used)
    if five is None and week is None:
        return None
    return {"h": five, "w": week}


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


def task_alias(path: str) -> str:
    name = str(path or "").rstrip("/").split("/")[-1]
    cleaned = "".join(
        ch for ch in name if ch.isascii() and (ch.isalnum() or ch in "_-")
    )
    return (cleaned or "task")[:16]


def _agent_of(command: str) -> str | None:
    base = command_base(command)
    if base == "codex" and "app-server" not in command and "--listen" not in command:
        return "codex"
    if base == "claude" and "--help" not in command:
        return "claude"
    if base == "omp" and "omp usage" not in command and "omp stats" not in command:
        return "omp"
    if base == "agy" and "--hub" not in command and "agy usage" not in command:
        return "agy"
    if base == "zcode-cli":
        return "zcode"
    if "cursor-agent" in command:
        return "cursor"
    if base == "grok" and "grok usage" not in command:
        return "grok"
    return None


def _worker_dir(command: str) -> str:
    parts = command.split()
    for index, part in enumerate(parts):
        if part == "--worker-dir" and index + 1 < len(parts):
            return parts[index + 1]
    return ""


def grok_tasks_from(data, alive) -> dict:
    tasks = {}
    if not isinstance(data, list):
        return tasks
    for item in data:
        if not isinstance(item, dict):
            continue
        pid = item.get("pid")
        session_id = item.get("session_id")
        cwd = item.get("cwd")
        if not isinstance(pid, int) or pid not in alive:
            continue
        if not isinstance(session_id, str) or not session_id:
            continue
        tasks[session_id] = task_alias(cwd if isinstance(cwd, str) else "")
    return tasks


def select_tasks(records, cwds, grok, installed) -> dict:
    """返回这次真正数到的任务。查不到工作目录的软件不出现在结果里。"""
    found = {agent: {} for agent, _label in ROSTER if agent in installed}
    incomplete = set()
    cwd_known = cwds is not None
    for record in records or []:
        command = record.get("command") or ""
        agent = _agent_of(command)
        if agent is None or agent not in found:
            continue
        pid = record.get("pid")
        if agent == "cursor":
            found[agent][str(pid)] = task_alias(_worker_dir(command))
            continue
        if agent == "grok":
            continue
        if not cwd_known:
            incomplete.add(agent)
            continue
        path = (cwds or {}).get(pid)
        if not path:
            incomplete.add(agent)
            continue
        alias = task_alias(path)
        if agent == "zcode" and alias in ZCODE_HELPERS:
            continue
        found[agent][str(pid)] = alias
    for agent in incomplete:
        found.pop(agent, None)
    if "grok" in found:
        if grok is None:
            found.pop("grok", None)
        else:
            found["grok"] = dict(grok)
    return found


def finished_task(previous: dict, observed: dict) -> dict:
    done = {}
    for agent, old in previous.items():
        if agent not in observed:
            continue
        current = observed[agent]
        names = [name for task_id, name in old.items() if task_id not in current]
        if names:
            done[agent] = names[-1]
    return done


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


def build_rows(pcts: dict, states: dict, meters=None, tasks=None, notices=None) -> list:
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
        quota = None if agent in NO_PERCENT else pcts.get(agent)
        if isinstance(quota, dict):
            if isinstance(quota.get("h"), int) and not isinstance(quota.get("h"), bool):
                row["pct"] = quota["h"]
            if isinstance(quota.get("w"), int) and not isinstance(quota.get("w"), bool):
                row["w"] = quota["w"]
        elif isinstance(quota, int) and not isinstance(quota, bool):
            row["pct"] = quota
        meter = (meters or {}).get(agent)
        if agent in METER_AGENTS and isinstance(meter, str) and meter:
            row["meter"] = meter
        if tasks is not None and agent in tasks:
            row["n"] = min(len(tasks[agent]), 99)
        notice = (notices or {}).get(agent)
        if isinstance(notice, str) and notice:
            row["done"] = notice[:16]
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


def grok_session_pids() -> list | None:
    path = Path.home() / ".grok" / "active_sessions.json"
    try:
        text = path.read_text(encoding="utf-8")
    except FileNotFoundError:
        return []
    except OSError:
        return None
    try:
        data = json.loads(text)
    except json.JSONDecodeError:
        return None
    pids = []
    if isinstance(data, list):
        for item in data:
            if isinstance(item, dict) and isinstance(item.get("pid"), int):
                pids.append(item["pid"])
    return pids


def process_records() -> list | None:
    try:
        completed = subprocess.run(
            ["ps", "-ax", "-o", "pid=,command="],
            check=False,
            capture_output=True,
            timeout=5,
        )
    except (OSError, subprocess.TimeoutExpired):
        return None
    if completed.returncode != 0:
        return None
    records = []
    for line in completed.stdout.decode("utf-8", "replace").splitlines():
        stripped = line.strip()
        if not stripped:
            continue
        pid_text, _, command = stripped.partition(" ")
        if not pid_text.isdigit() or not command:
            continue
        records.append({"pid": int(pid_text), "command": command})
    return records


def process_lines() -> list | None:
    records = process_records()
    if records is None:
        return None
    return [item["command"] for item in records]


def cwds_for(pids) -> dict | None:
    wanted = [pid for pid in pids if isinstance(pid, int) and pid > 0]
    if not wanted:
        return {}
    command = ["lsof", "-n", "-P", "-F", "pn", "-d", "cwd", "-a"]
    for pid in wanted:
        command.extend(["-p", str(pid)])
    try:
        completed = subprocess.run(
            command,
            check=False,
            capture_output=True,
            timeout=3,
        )
    except (OSError, subprocess.TimeoutExpired):
        return None
    if completed.returncode not in (0, 1):
        return None
    found = {}
    current = None
    for line in completed.stdout.decode("utf-8", "replace").splitlines():
        if line.startswith("p") and line[1:].isdigit():
            current = int(line[1:])
        elif line.startswith("n") and current is not None:
            found[current] = line[1:]
    return found


def read_grok_tasks() -> dict | None:
    path = Path.home() / ".grok" / "active_sessions.json"
    try:
        text = path.read_text(encoding="utf-8")
    except FileNotFoundError:
        return {}
    except OSError:
        return None
    try:
        data = json.loads(text)
    except json.JSONDecodeError:
        return None
    alive = set()
    if isinstance(data, list):
        for item in data:
            if isinstance(item, dict) and isinstance(item.get("pid"), int):
                if _pid_alive(item["pid"]):
                    alive.add(item["pid"])
    return grok_tasks_from(data, alive)


def collect_tasks(records, installed) -> dict:
    need_cwd = []
    for record in records:
        agent = _agent_of(record.get("command") or "")
        if agent in installed and agent not in {"cursor", "grok"}:
            need_cwd.append(record["pid"])
    cwds = cwds_for(need_cwd)
    grok = read_grok_tasks() if "grok" in installed else {}
    return select_tasks(records, cwds, grok, installed)


def keep_known(previous: dict, fresh: dict) -> dict:
    """查不到的字段保留上次的值，只写入这次真正读到的结果。"""
    merged = dict(previous)
    for key, value in fresh.items():
        if value is not None:
            merged[key] = value
    return merged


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
    lines = process_lines()
    pids = grok_session_pids()
    states = states_from_processes(
        [] if lines is None else lines,
        installed_agents(),
        [] if pids is None else pids,
    )
    return build_rows(pcts, states, meters)


def serve_local(
    port: str,
    interval_s: float = 3.0,
    probe_s: float = 20.0,
    opener=None,
    max_frames: int | None = None,
    mirror_path=None,
) -> int:
    from desk_agent_display.constants import new_boot_id
    from desk_agent_display.serial_link import SerialLink

    # 固件 6 秒收不到有效帧就清空画面并显示「数据过期」。
    # 用量查询本身要 8 秒左右，不能占着发送循环。
    period = 2.0 if interval_s <= 0 or interval_s > 2.0 else interval_s
    boot_id = new_boot_id()
    link = SerialLink(port, opener=opener) if port else None
    if link is None and not mirror_path:
        rows, counts = current_rows()
        print(format_snapshot(roster_snapshot(rows, counts, boot_id, 1)))
        return 0

    cache = {"pcts": {}, "meters": {}, "states": None, "pids": [], "tasks": {}, "notices": {}}
    lock = threading.Lock()
    stop = threading.Event()

    def probe_loop() -> None:
        while not stop.is_set():
            pcts = None
            meters = None
            try:
                pcts = read_usage()
                meters = read_meters()
            except Exception:
                pcts = None
                meters = None
            with lock:
                if pcts is not None:
                    cache["pcts"] = keep_known(cache["pcts"], pcts)
                if meters is not None:
                    cache["meters"] = keep_known(cache["meters"], meters)
            stop.wait(probe_s)

    thread = threading.Thread(target=probe_loop, name="usage-probe", daemon=True)
    thread.start()
    seq = 0
    sent = 0
    try:
        while not stop.is_set():
            started = time.monotonic()
            records = process_records()
            installed = installed_agents()
            observed = None if records is None else collect_tasks(records, installed)
            with lock:
                pcts = dict(cache["pcts"])
                meters = dict(cache["meters"])
                now = time.monotonic()
                if observed is not None:
                    merged = dict(cache["tasks"])
                    for agent, found in observed.items():
                        old = merged.get(agent, {})
                        for task_id, name in old.items():
                            if task_id not in found:
                                cache["notices"][agent] = (name, now + TASK_DONE_S)
                        merged[agent] = found
                    cache["tasks"] = merged
                    base = dict(cache["states"] or {})
                    if not base and records is not None:
                        base = states_from_processes(
                            [item["command"] for item in records], installed, ()
                        )
                    for agent, found in observed.items():
                        if agent not in installed:
                            base[agent] = "absent"
                        else:
                            base[agent] = "running" if found else "idle"
                    for agent, _label in ROSTER:
                        if agent not in installed:
                            base[agent] = "absent"
                    cache["states"] = base
                states = cache["states"]
                notices = {}
                for agent, item in list(cache["notices"].items()):
                    name, until = item
                    if until <= now:
                        cache["notices"].pop(agent, None)
                    else:
                        notices[agent] = name
                tasks = {agent: dict(items) for agent, items in cache["tasks"].items()}
            if states is None:
                states = {}
            rows, counts = build_rows(pcts, states, meters, tasks, notices)
            seq += 1
            snapshot = roster_snapshot(rows, counts, boot_id, seq)
            if link is not None:
                link.send((encode_snapshot(snapshot) + "\n").encode("utf-8"))
            if mirror_path:
                try:
                    from desk_agent_display.publisher import write_snapshot_file

                    write_snapshot_file(mirror_path, snapshot)
                except Exception:
                    pass
            print(format_snapshot(snapshot))
            print("---")
            sent += 1
            if max_frames is not None and sent >= max_frames:
                return 0
            remain = period - (time.monotonic() - started)
            if remain > 0:
                _wait_link(link, stop, remain)
    except KeyboardInterrupt:
        return 0
    finally:
        stop.set()
        if link is not None:
            link.close()


def _wait_link(link, stop: threading.Event, seconds: float) -> None:
    deadline = time.monotonic() + seconds
    while not stop.is_set():
        drain = getattr(link, "drain", None)
        if callable(drain):
            try:
                drain()
            except Exception:
                pass
        remain = deadline - time.monotonic()
        if remain <= 0:
            return
        stop.wait(remain if remain < 0.05 else 0.05)

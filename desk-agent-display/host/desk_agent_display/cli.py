from __future__ import annotations

import argparse
import json
import logging
import sys
import time
from pathlib import Path

from desk_agent_display.collector import Collector
from desk_agent_display.constants import resolve_boot_id
from desk_agent_display.errors import SerialError, UsageError
from desk_agent_display.machine import fold_events, load_events
from desk_agent_display.preview import format_snapshot
from desk_agent_display.publisher import run_publish, write_snapshot_file
from desk_agent_display.roster import serve_local
from desk_agent_display.serial_link import SerialLink
from desk_agent_display.spool import drain
from desk_agent_display.store import Store


def _print_new(collector: Collector, shown: int) -> int:
    while shown < len(collector.sent_lines):
        body = collector.sent_lines[shown].rstrip("\n")
        sys.stdout.write(format_snapshot(json.loads(body)))
        sys.stdout.write("\n---\n")
        shown += 1
    sys.stdout.flush()
    return shown


def _boot_or_exit(value: str):
    try:
        return resolve_boot_id(value), 0
    except ValueError:
        sys.stderr.write("boot_id 不合法\n")
        return "", 2


def _require_fixture(path: str) -> bool:
    if Path(path).is_file():
        return True
    sys.stderr.write("找不到夹具\n")
    return False


def cmd_preview(args) -> int:
    boot_id, code = _boot_or_exit(args.boot_id)
    if code != 0:
        return code
    if not _require_fixture(args.fixture):
        return 1
    events = load_events(args.fixture)
    snapshots, results = fold_events(events, boot_id=boot_id)
    applied = 0
    for index, result in enumerate(results):
        event = events[index]
        event_id = ""
        if isinstance(event, dict) and isinstance(event.get("event_id"), str):
            event_id = event["event_id"]
        sys.stdout.write("# {} {}\n".format(event_id or "line", result))
        if result == "applied":
            sys.stdout.write(format_snapshot(snapshots[applied]))
            sys.stdout.write("\n---\n")
            applied += 1
    return 0


def _clock():
    return int(time.monotonic() * 1000)


def cmd_replay(args) -> int:
    if not args.port or args.port.strip().lower() == "auto":
        sys.stderr.write("必须用 --port 显式指定串口，不会自动选择\n")
        return 2
    boot_id, code = _boot_or_exit(args.boot_id)
    if code != 0:
        return code
    if not _require_fixture(args.fixture):
        return 1
    store = Store(":memory:", boot_id=boot_id)
    link = None
    try:
        link = SerialLink(args.port)
        collector = Collector(store, _clock, link)
        for event in load_events(args.fixture):
            collector.ingest(event)
        _print_new(collector, 0)
        return 0
    except UsageError as exc:
        sys.stderr.write(str(exc) + "\n")
        return 2
    except SerialError:
        sys.stderr.write("串口发送失败\n")
        return 1
    finally:
        if link is not None:
            link.close()
        store.close()


def cmd_serve(args) -> int:
    boot_id, code = _boot_or_exit(args.boot_id)
    if code != 0:
        return code
    if args.port and args.port.strip().lower() == "auto":
        sys.stderr.write("必须用 --port 显式指定串口，不会自动选择\n")
        return 2
    store = Store(args.db, boot_id=boot_id)
    link = None
    try:
        if args.port:
            link = SerialLink(args.port)

        def sink(snapshot, now, path=args.mirror):
            if not path:
                return
            try:
                write_snapshot_file(path, snapshot)
            except Exception:
                return

        collector = Collector(store, _clock, link, sink if args.mirror else None)
        shown = _print_new(collector, 0)

        def once() -> None:
            nonlocal shown
            for path, event in drain(args.spool):
                collector.ingest(event)
                path.unlink()
                shown = _print_new(collector, shown)

        if args.once:
            once()
            return 0
        while True:
            once()
            collector.tick()
            shown = _print_new(collector, shown)
            time.sleep(0.2)
    except KeyboardInterrupt:
        return 0
    except UsageError as exc:
        sys.stderr.write(str(exc) + "\n")
        return 2
    except SerialError:
        sys.stderr.write("串口发送失败\n")
        return 1
    finally:
        if link is not None:
            link.close()
        store.close()


def cmd_local(args) -> int:
    if args.port and args.port.strip().lower() == "auto":
        sys.stderr.write("必须用 --port 显式指定串口，不会自动选择\n")
        return 2
    try:
        return serve_local(args.port, interval_s=args.interval, mirror_path=args.mirror or None)
    except UsageError as exc:
        sys.stderr.write(str(exc) + "\n")
        return 2
    except SerialError:
        sys.stderr.write("串口发送失败\n")
        return 1


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(prog="desk_agent_display")
    sub = parser.add_subparsers(dest="command")

    preview = sub.add_parser("preview", help="在终端回放夹具，不需要板子")
    preview.add_argument("--fixture", required=True)
    preview.add_argument("--boot-id", default="host-demo-1")

    replay = sub.add_parser("replay", help="把夹具发到显式指定的串口")
    replay.add_argument("--fixture", required=True)
    replay.add_argument("--port", default="")
    replay.add_argument("--boot-id", default="")

    serve = sub.add_parser("serve", help="从本地队列收集事件")
    serve.add_argument("--db", required=True)
    serve.add_argument("--spool", required=True)
    serve.add_argument("--port", default="")
    serve.add_argument("--boot-id", default="")
    serve.add_argument("--once", action="store_true")
    serve.add_argument("--mirror", default="")

    local = sub.add_parser("local", help="读取本机七个工具的状态和用量")
    local.add_argument("--port", default="")
    local.add_argument("--interval", type=float, default=3.0)
    local.add_argument("--mirror", default="")

    publish = sub.add_parser("publish", help="把最新快照推到中继，不碰 USB")
    publish.add_argument("--watch", default="")
    publish.add_argument("--url", default="")
    publish.add_argument("--token-file", default="")
    publish.add_argument("--ca", default="")
    publish.add_argument("--keychain-service", default="")
    publish.add_argument("--keychain-account", default="")
    publish.add_argument("--db", default="var/upload.sqlite")
    publish.add_argument("--set-seq", type=int, default=None)
    publish.add_argument("--sync-seq", action="store_true")
    publish.add_argument("--heartbeat-ms", type=int, default=5000)
    publish.add_argument("--source-ttl-ms", type=int, default=8000)

    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(message)s", stream=sys.stderr)
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    if args.command == "preview":
        return cmd_preview(args)
    if args.command == "replay":
        return cmd_replay(args)
    if args.command == "serve":
        return cmd_serve(args)
    if args.command == "local":
        return cmd_local(args)
    if args.command == "publish":
        try:
            return run_publish(args)
        except UsageError as exc:
            sys.stderr.write(str(exc) + "\n")
            return 2
    parser.print_help()
    return 2

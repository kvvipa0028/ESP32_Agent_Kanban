from __future__ import annotations

import json
import os
import ssl
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

from desk_agent_display.errors import UsageError
from desk_agent_display.snapshot import encode_snapshot

HEARTBEAT_MS = 5000
SOURCE_TTL_MS = 8000
MAX_BODY = 2048


def fingerprint(snapshot: dict) -> str:
    body = {key: value for key, value in snapshot.items() if key != "seq"}
    return json.dumps(body, ensure_ascii=False, separators=(",", ":"), sort_keys=True)


def envelope(seq: int, snapshot: dict) -> bytes:
    body = json.dumps(
        {"upload_seq": seq, "snapshot": snapshot},
        ensure_ascii=False,
        separators=(",", ":"),
    ).encode("utf-8")
    if len(body) > MAX_BODY:
        raise ValueError("body")
    return body


def _replayed(raw: bytes) -> bool:
    try:
        payload = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        return False
    return isinstance(payload, dict) and payload.get("replayed") is True


class UploadStore:
    def __init__(self, path: str):
        import sqlite3

        self.path = path
        if path != ":memory:":
            Path(path).parent.mkdir(parents=True, exist_ok=True)
        self.conn = sqlite3.connect(path, check_same_thread=False, isolation_level=None)
        self.conn.execute(
            """
            CREATE TABLE IF NOT EXISTS publisher (
                id INTEGER PRIMARY KEY CHECK (id = 1),
                committed_seq INTEGER NOT NULL,
                inflight_seq INTEGER,
                inflight_json TEXT,
                inflight_fp TEXT,
                halted INTEGER NOT NULL
            )
            """
        )

    def load(self) -> dict:
        row = self.conn.execute(
            "SELECT committed_seq, inflight_seq, inflight_json, inflight_fp, halted FROM publisher WHERE id = 1"
        ).fetchone()
        if row is None:
            return {
                "committed": 0,
                "inflight_seq": None,
                "inflight_body": None,
                "inflight_fp": None,
                "halted": False,
            }
        body = None if row[2] is None else row[2].encode("utf-8")
        return {
            "committed": int(row[0]),
            "inflight_seq": None if row[1] is None else int(row[1]),
            "inflight_body": body,
            "inflight_fp": row[3],
            "halted": bool(row[4]),
        }

    def save(self, state: dict) -> None:
        text = None if state["inflight_body"] is None else state["inflight_body"].decode("utf-8")
        self.conn.execute(
            """
            INSERT INTO publisher (id, committed_seq, inflight_seq, inflight_json, inflight_fp, halted)
            VALUES (1, ?, ?, ?, ?, ?)
            ON CONFLICT(id) DO UPDATE SET
                committed_seq = excluded.committed_seq,
                inflight_seq = excluded.inflight_seq,
                inflight_json = excluded.inflight_json,
                inflight_fp = excluded.inflight_fp,
                halted = excluded.halted
            """,
            (
                state["committed"],
                state["inflight_seq"],
                text,
                state["inflight_fp"],
                1 if state["halted"] else 0,
            ),
        )

    def close(self) -> None:
        self.conn.close()


class Publisher:
    """只保留最新快照。网络失败留在这里，不回头阻塞 USB 或 Hook。"""

    def __init__(self, transport, store, heartbeat_ms=HEARTBEAT_MS, source_ttl_ms=SOURCE_TTL_MS):
        import threading

        self.transport = transport
        self.store = store
        self.heartbeat_ms = heartbeat_ms
        self.source_ttl_ms = source_ttl_ms
        self.lock = threading.Lock()
        loaded = store.load()
        self.committed = loaded["committed"]
        self.inflight_seq = loaded["inflight_seq"]
        self.inflight_body = loaded["inflight_body"]
        self.inflight_fp = loaded["inflight_fp"]
        self.halted = loaded["halted"]
        self.pending = None
        self.pending_fp = None
        self.source_ms = None
        self.last_fp = None
        self.last_upload_ms = None
        self.force = False
        self.next_try_ms = 0
        self.backoff_ms = 0
        self.sending = False
        self.reason = "wait"

    def offer(self, snapshot, now_ms: int) -> None:
        if not isinstance(snapshot, dict):
            return
        try:
            copied = json.loads(json.dumps(snapshot, ensure_ascii=False))
            digest = fingerprint(copied)
        except (TypeError, ValueError):
            return
        with self.lock:
            self.pending = copied
            self.pending_fp = digest
            self.source_ms = now_ms

    def note_quiet(self) -> None:
        with self.lock:
            self.source_ms = None

    def set_seq(self, seq: int) -> None:
        if isinstance(seq, bool) or not isinstance(seq, int) or seq < 0:
            raise ValueError("seq")
        with self.lock:
            self.committed = seq
            self._clear_inflight()
            self.halted = False
            self.force = False
            self.backoff_ms = 0
            self.next_try_ms = 0
            self._save()

    def sync_watermark(self) -> int:
        status, raw = self.transport.watermark()
        if status != 200:
            raise UsageError("读中继水位失败")
        try:
            payload = json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise UsageError("读中继水位失败") from exc
        seq = payload.get("upload_seq") if isinstance(payload, dict) else None
        if isinstance(seq, bool) or not isinstance(seq, int) or seq < 0:
            raise UsageError("读中继水位失败")
        self.set_seq(seq)
        return seq

    def pump(self, now_ms: int) -> str:
        with self.lock:
            if self.sending:
                return "busy"
            planned = self._plan(now_ms)
            if planned is None:
                return self.reason
            self.sending = True
            seq, body = planned
        try:
            status, raw = self.transport.post(body)
        except Exception:
            status, raw = 0, b""
        with self.lock:
            self.sending = False
            return self._finish(status, raw, seq, now_ms)

    def _plan(self, now_ms: int):
        self.reason = "wait"
        if self.halted:
            self.reason = "halted"
            return None
        if self.next_try_ms and now_ms < self.next_try_ms:
            self.reason = "backoff"
            return None
        fresh = self.source_ms is not None and now_ms - self.source_ms <= self.source_ttl_ms
        if not fresh:
            self.reason = "quiet"
            return None
        if self.inflight_body is not None:
            if self.pending_fp == self.inflight_fp:
                self.reason = "retry"
                return self.inflight_seq, self.inflight_body
            self.committed = max(self.committed, self.inflight_seq or 0)
            self._clear_inflight()
            self._save()
        if self.pending is None:
            return None
        changed = self.pending_fp != self.last_fp
        due = self.last_upload_ms is None or now_ms - self.last_upload_ms >= self.heartbeat_ms
        if not changed and not due and not self.force:
            return None
        seq = self.committed + 1
        try:
            body = envelope(seq, self.pending)
        except ValueError:
            self.halted = True
            self.reason = "halted"
            self._save()
            return None
        self.inflight_seq = seq
        self.inflight_body = body
        self.inflight_fp = self.pending_fp
        self.force = False
        self._save()
        self.reason = "send"
        return seq, body

    def _finish(self, status: int, raw: bytes, seq: int, now_ms: int) -> str:
        if status in (200, 204):
            sent_fp = self.inflight_fp
            replayed = _replayed(raw)
            self.committed = seq
            self.last_fp = sent_fp
            self.last_upload_ms = now_ms
            self._clear_inflight()
            self.backoff_ms = 0
            self.next_try_ms = 0
            if replayed and self.pending_fp == sent_fp:
                self.force = True
            self._save()
            self.reason = "replayed" if replayed else "sent"
            return self.reason
        if status in (0, 429):
            if self.pending_fp and self.pending_fp != self.inflight_fp:
                self.committed = max(self.committed, self.inflight_seq or 0)
                self._clear_inflight()
            self.backoff_ms = 1000 if self.backoff_ms == 0 else min(30000, self.backoff_ms * 2)
            self.next_try_ms = now_ms + self.backoff_ms
            self._save()
            self.reason = "backoff"
            return self.reason
        self.halted = True
        self._save()
        self.reason = "halted"
        return self.reason

    def _clear_inflight(self) -> None:
        self.inflight_seq = None
        self.inflight_body = None
        self.inflight_fp = None

    def _save(self) -> None:
        self.store.save(
            {
                "committed": self.committed,
                "inflight_seq": self.inflight_seq,
                "inflight_body": self.inflight_body,
                "inflight_fp": self.inflight_fp,
                "halted": self.halted,
            }
        )


class HttpTransport:
    def __init__(self, url: str, token: str, timeout: float = 4.0, ca_file: str = ""):
        if not _publish_url_ok(url):
            raise UsageError("发布地址必须是 /v1/snapshot，公网只用 https，明文只允许本机")
        self.url = url
        self.token = token
        self.timeout = timeout
        self.ca_file = ca_file

    def post(self, body: bytes):
        return _request(self.url, self.token, body, "POST", self.timeout, self.ca_file)

    def watermark(self):
        url = self.url[: -len("snapshot")] + "watermark"
        return _request(url, self.token, None, "GET", self.timeout, self.ca_file)


def _publish_url_ok(url: str) -> bool:
    if not url.endswith("/v1/snapshot") or " " in url:
        return False
    if url.startswith("https://"):
        return True
    return url.startswith("http://127.0.0.1") or url.startswith("http://localhost")


def _request(url: str, token: str, body, method: str, timeout: float, ca_file: str = ""):
    headers = {
        "Authorization": "Bearer " + token,
        "Cache-Control": "no-store",
        "Accept": "application/json",
    }
    data = None
    if body is not None:
        headers["Content-Type"] = "application/json"
        data = body
    request = urllib.request.Request(url, data=data, method=method, headers=headers)
    context = ssl.create_default_context(cafile=ca_file) if ca_file else None
    try:
        with urllib.request.urlopen(request, timeout=timeout, context=context) as response:
            return response.status, response.read(4096)
    except urllib.error.HTTPError as exc:
        return exc.code, exc.read(4096)
    except (urllib.error.URLError, TimeoutError, OSError):
        return 0, b""


def write_snapshot_file(path, snapshot: dict) -> None:
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    payload = (encode_snapshot(snapshot) + "\n").encode("utf-8")
    temporary = target.with_name(target.name + ".tmp")
    temporary.write_bytes(payload)
    os.chmod(temporary, 0o600)
    os.replace(temporary, target)
    os.chmod(target, 0o600)


def consider_file(path, publisher: Publisher, wall_now: float, mono_ms: int, ttl_s: float) -> str:
    target = Path(path)
    try:
        modified = target.stat().st_mtime
    except OSError:
        publisher.note_quiet()
        return "missing"
    if wall_now - modified > ttl_s:
        publisher.note_quiet()
        return "quiet"
    try:
        snapshot = json.loads(target.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        publisher.note_quiet()
        return "bad"
    if not isinstance(snapshot, dict):
        publisher.note_quiet()
        return "bad"
    publisher.offer(snapshot, mono_ms)
    return "offered"


def load_token_file(path) -> str:
    target = Path(path)
    try:
        mode = target.stat().st_mode
        token = target.read_text(encoding="utf-8").strip()
    except OSError as exc:
        raise UsageError("读不到写令牌文件") from exc
    if mode & 0o077:
        raise UsageError("令牌文件不能被同组或其他用户读取")
    if len(token) < 16 or any(char.isspace() for char in token):
        raise UsageError("写令牌无效")
    return token


def load_keychain(service: str, account: str) -> str:
    try:
        completed = subprocess.run(
            ["security", "find-generic-password", "-s", service, "-a", account, "-w"],
            check=False,
            capture_output=True,
        )
    except OSError as exc:
        raise UsageError("读不到钥匙串里的写令牌") from exc
    if completed.returncode != 0:
        raise UsageError("读不到钥匙串里的写令牌")
    token = completed.stdout.decode("utf-8", "replace").strip()
    if len(token) < 16 or any(char.isspace() for char in token):
        raise UsageError("写令牌无效")
    return token


def run_publish(args) -> int:
    store = UploadStore(args.db)
    publisher = Publisher(
        None,
        store,
        heartbeat_ms=args.heartbeat_ms,
        source_ttl_ms=args.source_ttl_ms,
    )
    try:
        if args.set_seq is not None:
            publisher.set_seq(args.set_seq)
            if not args.watch and not args.sync_seq:
                return 0
        if args.watch or args.sync_seq:
            token = _token_from_args(args)
            transport = HttpTransport(args.url, token, ca_file=getattr(args, "ca", "") or "")
            publisher.transport = transport
        if args.sync_seq:
            seq = publisher.sync_watermark()
            sys.stdout.write("本地序号已对齐到 {}\n".format(seq))
            if not args.watch:
                return 0
        if not args.watch:
            raise UsageError("要监听快照文件，或只调整序号")
        told = False
        while True:
            now_ms = int(time.monotonic() * 1000)
            consider_file(
                args.watch,
                publisher,
                time.time(),
                now_ms,
                args.source_ttl_ms / 1000.0,
            )
            result = publisher.pump(now_ms)
            if result == "halted" and not told:
                sys.stderr.write("上传序号冲突，先对齐水位再继续\n")
                told = True
            time.sleep(0.2)
    except KeyboardInterrupt:
        return 0
    finally:
        store.close()


def _token_from_args(args) -> str:
    if args.token_file:
        return load_token_file(args.token_file)
    if args.keychain_service and args.keychain_account:
        return load_keychain(args.keychain_service, args.keychain_account)
    raise UsageError("写令牌放在权限受限的文件或钥匙串里，不能写进仓库")

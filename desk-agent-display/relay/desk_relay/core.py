from __future__ import annotations

import hashlib
import hmac
import json
import re
import sqlite3
import threading
from pathlib import Path

MAX_BODY = 2048
MAX_SNAPSHOT = 1024
STALE_MS = 15000
RATE_PER_MINUTE = 60
WINDOW_MS = 60000

_ID = re.compile(r"^[A-Za-z0-9_-]+\Z")
_KEY = re.compile(r"^[A-Za-z0-9_:-]+\Z")
_STATES = {"running", "ended", "failed", "cancelled", "unknown", "idle", "absent"}
_ROW_KEYS = {"key", "agent", "label", "state", "pct", "w", "meter", "n", "done"}
_TOP_KEYS = {"v", "boot_id", "seq", "counts", "rows"}


class ConfigError(ValueError):
    pass


class _Duplicate(Exception):
    pass


def _pairs(pairs):
    found = {}
    for key, value in pairs:
        if key in found:
            raise _Duplicate()
        found[key] = value
    return found


def _parse(data: bytes):
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise ValueError("json") from exc
    try:
        return json.loads(text, object_pairs_hook=_pairs)
    except (json.JSONDecodeError, _Duplicate) as exc:
        raise ValueError("json") from exc


def _int(value, low, high) -> bool:
    return isinstance(value, int) and not isinstance(value, bool) and low <= value <= high


def _text(value, pattern, low, high) -> bool:
    return isinstance(value, str) and low <= len(value) <= high and pattern.fullmatch(value) is not None


def _canonical(snapshot: dict) -> bytes:
    return json.dumps(snapshot, ensure_ascii=False, separators=(",", ":"), sort_keys=True).encode("utf-8")


def _snapshot_ok(snapshot) -> bool:
    if not isinstance(snapshot, dict) or set(snapshot) != _TOP_KEYS:
        return False
    if snapshot.get("v") != 1:
        return False
    if not _text(snapshot.get("boot_id"), _ID, 1, 31):
        return False
    if not _int(snapshot.get("seq"), 1, 4294967295):
        return False
    counts = snapshot.get("counts")
    if not isinstance(counts, dict) or set(counts) != {"running", "attention", "ended"}:
        return False
    if not all(_int(counts[name], 0, 65535) for name in ("running", "attention", "ended")):
        return False
    rows = snapshot.get("rows")
    if not isinstance(rows, list) or len(rows) > 7:
        return False
    for row in rows:
        if not isinstance(row, dict) or not set(row) <= _ROW_KEYS:
            return False
        if not {"key", "agent", "label", "state"} <= set(row):
            return False
        if not _text(row.get("key"), _KEY, 1, 40):
            return False
        if not _text(row.get("agent"), _ID, 1, 12):
            return False
        if not _text(row.get("label"), _ID, 1, 16):
            return False
        if row.get("state") not in _STATES:
            return False
        if "pct" in row and not _int(row.get("pct"), 0, 100):
            return False
        if "w" in row and not _int(row.get("w"), 0, 100):
            return False
        if "n" in row and not _int(row.get("n"), 0, 99):
            return False
        if "meter" in row and not _text(row.get("meter"), _ID, 1, 8):
            return False
        if "done" in row and not _text(row.get("done"), _ID, 1, 16):
            return False
    return len(_canonical(snapshot)) <= MAX_SNAPSHOT


def _token_ok(value, seen: set) -> bool:
    if not isinstance(value, str) or not 16 <= len(value) <= 128:
        return False
    if value.startswith("REPLACE") or any(char.isspace() for char in value):
        return False
    if value in seen:
        return False
    seen.add(value)
    return True


def _same(left: str, right: str) -> bool:
    left_b = left.encode("utf-8")
    right_b = right.encode("utf-8")
    if len(left_b) != len(right_b):
        hmac.compare_digest(right_b, right_b)
        return False
    return hmac.compare_digest(left_b, right_b)


class RelayCore:
    """最新快照只留在内存。SQLite 只留上传序号水位，重启后旧画面不复活。"""

    def __init__(self, db_path, tokens, stale_ms=STALE_MS, rate_per_minute=RATE_PER_MINUTE):
        self.stale_ms = stale_ms
        self.rate_per_minute = rate_per_minute
        self.tokens = tuple(tokens)
        self.live = {}
        self.hits = {}
        self.lock = threading.Lock()
        if db_path != ":memory:":
            Path(db_path).parent.mkdir(parents=True, exist_ok=True)
        self.conn = sqlite3.connect(db_path, check_same_thread=False, isolation_level=None)
        self.conn.execute(
            """
            CREATE TABLE IF NOT EXISTS watermark (
                channel TEXT PRIMARY KEY,
                upload_seq INTEGER NOT NULL,
                content_sha256 TEXT NOT NULL
            )
            """
        )

    def close(self) -> None:
        self.conn.close()

    def post(self, token: str, body: bytes, now_ms: int):
        with self.lock:
            ident = self._identify(token)
            if ident is None:
                if not self._allow("anon", now_ms):
                    return 429, {"error": "rate-limited"}
                return 401, {"error": "unauthorized"}
            if ident == "forbidden":
                return 403, {"error": "forbidden"}
            _channel, role = ident
            if role != "write":
                return 403, {"error": "forbidden"}
            if not self._allow(self._rate_key(token), now_ms):
                return 429, {"error": "rate-limited"}
            if len(body) > MAX_BODY:
                return 413, {"error": "too-large"}
            try:
                payload = _parse(body)
            except ValueError:
                return 400, {"error": "bad-request"}
            if not isinstance(payload, dict) or set(payload) != {"upload_seq", "snapshot"}:
                return 400, {"error": "bad-request"}
            seq = payload.get("upload_seq")
            snapshot = payload.get("snapshot")
            if not _int(seq, 1, 9223372036854775807) or not _snapshot_ok(snapshot):
                if isinstance(snapshot, dict) and _canonical(snapshot).__len__() > MAX_SNAPSHOT:
                    return 413, {"error": "too-large"}
                return 400, {"error": "bad-request"}
            digest = hashlib.sha256(_canonical(snapshot)).hexdigest()
            row = self.conn.execute(
                "SELECT upload_seq, content_sha256 FROM watermark WHERE channel = ?",
                (_channel,),
            ).fetchone()
            if row is not None and seq < row[0]:
                return 409, {"error": "conflict"}
            if row is not None and seq == row[0]:
                if row[1] != digest:
                    return 409, {"error": "conflict"}
                return 200, {"ok": True, "replayed": True}
            self.conn.execute(
                """
                INSERT INTO watermark (channel, upload_seq, content_sha256)
                VALUES (?, ?, ?)
                ON CONFLICT(channel) DO UPDATE SET
                    upload_seq = excluded.upload_seq,
                    content_sha256 = excluded.content_sha256
                """,
                (_channel, seq, digest),
            )
            self.live[_channel] = {"received_ms": now_ms, "snapshot": snapshot, "upload_seq": seq}
            return 200, {"ok": True, "replayed": False}

    def get(self, token: str, now_ms: int):
        with self.lock:
            ident = self._identify(token)
            if ident is None:
                if not self._allow("anon", now_ms):
                    return 429, {"error": "rate-limited"}
                return 401, {"error": "unauthorized"}
            if ident == "forbidden":
                return 403, {"error": "forbidden"}
            channel, role = ident
            if role != "read":
                return 403, {"error": "forbidden"}
            if not self._allow(self._rate_key(token), now_ms):
                return 429, {"error": "rate-limited"}
            return 200, self._view(channel, now_ms)

    def watermark(self, token: str, now_ms: int):
        with self.lock:
            ident = self._identify(token)
            if ident is None:
                if not self._allow("anon", now_ms):
                    return 429, {"error": "rate-limited"}
                return 401, {"error": "unauthorized"}
            if ident == "forbidden":
                return 403, {"error": "forbidden"}
            channel, role = ident
            if role != "write":
                return 403, {"error": "forbidden"}
            if not self._allow(self._rate_key(token), now_ms):
                return 429, {"error": "rate-limited"}
            row = self.conn.execute(
                "SELECT upload_seq FROM watermark WHERE channel = ?",
                (channel,),
            ).fetchone()
            seq = 0 if row is None else int(row[0])
            return 200, {"upload_seq": seq}

    def _view(self, channel: str, now_ms: int) -> dict:
        item = self.live.get(channel)
        if item is None:
            return {"state": "waiting", "age_ms": None, "snapshot": None}
        age = now_ms - item["received_ms"]
        if age >= self.stale_ms:
            return {"state": "stale", "age_ms": age, "snapshot": None}
        return {"state": "fresh", "age_ms": age, "snapshot": item["snapshot"]}

    def _identify(self, token: str):
        if not isinstance(token, str) or not 16 <= len(token) <= 128:
            return None
        matched = None
        for item in self.tokens:
            if _same(item["secret"], token):
                matched = item
                break
        if matched is None:
            return None
        return matched["channel"], matched["role"]

    def _rate_key(self, token: str) -> str:
        return hashlib.sha256(token.encode("utf-8")).hexdigest()

    def _allow(self, key: str, now_ms: int) -> bool:
        bucket = [stamp for stamp in self.hits.get(key, []) if now_ms - stamp < WINDOW_MS]
        if len(bucket) >= self.rate_per_minute:
            self.hits[key] = bucket
            return False
        bucket.append(now_ms)
        self.hits[key] = bucket
        return True


def load_config(path, db_path) -> RelayCore:
    try:
        raw = json.loads(Path(path).read_text(encoding="utf-8"), object_pairs_hook=_pairs)
    except (OSError, json.JSONDecodeError, _Duplicate) as exc:
        raise ConfigError("中继配置无法读取") from exc
    if not isinstance(raw, dict):
        raise ConfigError("中继配置无法读取")
    channels = raw.get("channels")
    if not isinstance(channels, dict) or not channels:
        raise ConfigError("中继配置缺少频道")
    seen = set()
    tokens = []
    for name, channel in channels.items():
        if not _text(name, _ID, 1, 32) or not isinstance(channel, dict):
            raise ConfigError("中继频道无效")
        for role, field in (("write", "write_tokens"), ("read", "read_tokens")):
            values = channel.get(field)
            if not isinstance(values, list) or not values:
                raise ConfigError("每个频道都要有独立的写令牌和读令牌")
            for value in values:
                if not _token_ok(value, seen):
                    raise ConfigError("令牌无效、重复，或仍是示例占位符")
                tokens.append({"secret": value, "channel": name, "role": role})
    stale_ms = raw.get("stale_ms", STALE_MS)
    rate = raw.get("rate_per_minute", RATE_PER_MINUTE)
    if not _int(stale_ms, 1000, 120000) or not _int(rate, 1, 600):
        raise ConfigError("中继限速或过期时间无效")
    return RelayCore(db_path, tokens, stale_ms=stale_ms, rate_per_minute=rate)

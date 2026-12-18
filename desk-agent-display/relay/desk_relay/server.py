from __future__ import annotations

import argparse
import json
import logging
import sys
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from desk_relay.core import MAX_BODY, ConfigError, load_config

LOG = logging.getLogger("desk_relay.access")


def _bearer(header: str) -> str:
    prefix = "Bearer "
    if len(header) > 200 or not header.startswith(prefix):
        return ""
    token = header[len(prefix) :]
    if token.strip() != token or " " in token:
        return ""
    return token


def _read_body(handler, limit: int):
    raw = handler.headers.get("Content-Length")
    if raw is None:
        return b"", "missing"
    try:
        length = int(raw)
    except ValueError:
        return b"", "bad"
    if length < 0:
        return b"", "bad"
    if length > limit:
        return b"", "large"
    data = handler.rfile.read(length)
    if len(data) != length:
        return b"", "bad"
    return data, "ok"


class RelayHandler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    server_version = "desk-relay"

    def handle_one_request(self):
        self._started = time.monotonic()
        try:
            super().handle_one_request()
        except Exception:
            LOG.info("status=500 ms=%s", self._elapsed())
            raise

    def do_GET(self):
        self._dispatch("GET")

    def do_POST(self):
        self._dispatch("POST")

    def do_PUT(self):
        self._send(405, {"error": "method"})

    def do_DELETE(self):
        self._send(405, {"error": "method"})

    def _dispatch(self, method: str) -> None:
        path = self.path or ""
        if "?" in path or path not in ("/v1/snapshot", "/v1/watermark"):
            self._send(404, {"error": "not-found"})
            return
        token = _bearer(self.headers.get("Authorization", ""))
        now_ms = int(time.monotonic() * 1000)
        core = self.server.core
        if method == "GET" and path == "/v1/snapshot":
            status, payload = core.get(token, now_ms)
            self._send(status, payload)
            return
        if method == "GET" and path == "/v1/watermark":
            status, payload = core.watermark(token, now_ms)
            self._send(status, payload)
            return
        if method == "POST" and path == "/v1/watermark":
            self._send(405, {"error": "method"})
            return
        body, state = _read_body(self, MAX_BODY)
        if state == "large":
            self.close_connection = True
            self._send(413, {"error": "too-large"})
            return
        if state != "ok":
            self._send(400, {"error": "bad-request"})
            return
        status, payload = core.post(token, body, now_ms)
        self._send(status, payload)

    def _send(self, status: int, payload: dict) -> None:
        raw = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(raw)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        self.wfile.write(raw)
        LOG.info("status=%s ms=%s", status, self._elapsed())

    def _elapsed(self) -> int:
        started = getattr(self, "_started", None)
        if started is None:
            return 0
        return int((time.monotonic() - started) * 1000)

    def log_request(self, code="-", size="-"):
        return None

    def log_message(self, fmt, *args):
        return None

    def log_error(self, fmt, *args):
        return None


class RelayHTTPServer(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self, address, core):
        self.core = core
        super().__init__(address, RelayHandler)


def serve(core, host: str, port: int) -> None:
    if host not in ("127.0.0.1", "::1"):
        raise ConfigError("中继只绑定回环地址")
    server = RelayHTTPServer((host, port), core)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        return
    finally:
        server.server_close()
        core.close()


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(prog="desk_relay")
    parser.add_argument("--config", required=True)
    parser.add_argument("--db", required=True)
    parser.add_argument("--bind", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8787)
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(message)s", stream=sys.stderr)
    if args.bind not in ("127.0.0.1", "::1"):
        sys.stderr.write("中继只绑定回环地址\n")
        return 2
    try:
        core = load_config(args.config, args.db)
    except ConfigError as exc:
        sys.stderr.write(str(exc) + "\n")
        return 2
    try:
        serve(core, args.bind, args.port)
    except ConfigError as exc:
        sys.stderr.write(str(exc) + "\n")
        return 2
    return 0

from __future__ import annotations

from desk_agent_display.constants import protocol
from desk_agent_display.machine import apply_and_log
from desk_agent_display.snapshot import build_snapshot, encode_snapshot


class Collector:
    """变更即发。心跳也递增 seq。同一进程内重复事件不额外发送。"""

    def __init__(self, store, clock, link=None, sink=None):
        self.store = store
        self.clock = clock
        self.link = link
        self.sink = sink
        self.seq = 0
        self.last_tx = None
        self.sent_lines = []
        self.transmit()

    def ingest(self, raw) -> str:
        result = apply_and_log(self.store, raw)
        if result == "applied":
            self.transmit()
        return result

    def tick(self, now=None) -> None:
        current = self.clock() if now is None else now
        if self.last_tx is None or current - self.last_tx >= protocol()["heartbeat_ms"]:
            self.transmit(current)

    def transmit(self, now=None) -> dict:
        current = self.clock() if now is None else now
        self.seq += 1
        snapshot = build_snapshot(self.store.turns(), self.store.boot_id, self.seq)
        line = encode_snapshot(snapshot) + "\n"
        data = line.encode("utf-8")
        if self.link is not None:
            self.link.send(data)
        self.sent_lines.append(line)
        self.last_tx = current
        sink = self.sink
        if sink is not None:
            try:
                sink(snapshot, current)
            except Exception:
                pass
        return snapshot

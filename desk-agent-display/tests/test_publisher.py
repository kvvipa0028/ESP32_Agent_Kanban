import json
import os
import stat
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "host"))

from desk_agent_display.collector import Collector
from desk_agent_display.constants import new_boot_id
from desk_agent_display.errors import UsageError
from desk_agent_display.publisher import (
    HttpTransport,
    Publisher,
    UploadStore,
    consider_file,
    load_token_file,
    write_snapshot_file,
)
from desk_agent_display.store import Store


def snap(seq, label, state="running"):
    counts = {"running": 1 if state == "running" else 0, "attention": 0, "ended": 1 if state == "ended" else 0}
    return {
        "v": 1,
        "boot_id": "host-demo-1",
        "seq": seq,
        "counts": counts,
        "rows": [{"key": "claude:s1:t1", "agent": "claude", "label": label, "state": state}],
    }


def decoded(body):
    return json.loads(body.decode("utf-8"))


class Script:
    def __init__(self, replies):
        self.replies = list(replies)
        self.bodies = []
        self.entered = threading.Event()
        self.release = threading.Event()
        self.block = False

    def post(self, body):
        self.bodies.append(body)
        if self.block:
            self.entered.set()
            self.release.wait(2)
        if not self.replies:
            return 200, b'{"ok":true,"replayed":false}'
        return self.replies.pop(0)


class PublisherTest(unittest.TestCase):
    def setUp(self):
        self.store = UploadStore(":memory:")

    def tearDown(self):
        self.store.close()

    def make(self, replies=()):
        script = Script(replies)
        return Publisher(script, self.store), script

    def test_keeps_only_the_latest_and_heartbeats_unchanged_content(self):
        publisher, script = self.make()
        publisher.offer(snap(1, "ONE"), 0)
        publisher.offer(snap(2, "TWO"), 0)
        self.assertEqual(publisher.pump(0), "sent")
        self.assertEqual(len(script.bodies), 1)
        self.assertEqual(decoded(script.bodies[0])["snapshot"]["rows"][0]["label"], "TWO")
        self.assertEqual(decoded(script.bodies[0])["upload_seq"], 1)
        publisher.offer(snap(3, "TWO"), 1000)
        self.assertEqual(publisher.pump(1000), "wait")
        self.assertEqual(len(script.bodies), 1)
        publisher.offer(snap(4, "TWO"), 5000)
        self.assertEqual(publisher.pump(5000), "sent")
        self.assertEqual(decoded(script.bodies[1])["upload_seq"], 2)
        self.assertEqual(decoded(script.bodies[1])["snapshot"]["seq"], 4)
        publisher.offer(snap(5, "THREE", "ended"), 5100)
        self.assertEqual(publisher.pump(5100), "sent")
        self.assertEqual(decoded(script.bodies[2])["snapshot"]["rows"][0]["state"], "ended")

    def test_quiet_source_is_not_renewed_and_recovery_sends_latest(self):
        publisher, script = self.make()
        publisher.offer(snap(1, "ONE"), 0)
        self.assertEqual(publisher.pump(0), "sent")
        publisher.note_quiet()
        publisher.offer(snap(2, "STALE"), 0)
        publisher.note_quiet()
        self.assertEqual(publisher.pump(5000), "quiet")
        self.assertEqual(len(script.bodies), 1)
        publisher.offer(snap(3, "NOW"), 9000)
        self.assertEqual(publisher.pump(9000), "sent")
        self.assertEqual(decoded(script.bodies[-1])["snapshot"]["rows"][0]["label"], "NOW")
        self.assertEqual(len(script.bodies), 2)

    def test_retry_same_body_then_skip_when_content_changes(self):
        publisher, script = self.make([(0, b""), (200, b'{"ok":true,"replayed":false}')])
        publisher.offer(snap(1, "ONE"), 0)
        self.assertEqual(publisher.pump(0), "backoff")
        self.assertEqual(publisher.pump(999), "backoff")
        self.assertEqual(publisher.pump(1000), "sent")
        self.assertEqual(script.bodies[0], script.bodies[1])
        script.block = True
        script.replies.append((0, b""))
        publisher.offer(snap(2, "MID"), 2000)
        worker = threading.Thread(target=publisher.pump, args=(2000,))
        worker.start()
        self.assertTrue(script.entered.wait(1))
        publisher.offer(snap(3, "NEXT", "ended"), 2000)
        script.release.set()
        worker.join(2)
        self.assertEqual(publisher.pump(2000), "backoff")
        self.assertEqual(publisher.pump(3000), "sent")
        self.assertEqual(decoded(script.bodies[-1])["snapshot"]["rows"][0]["label"], "NEXT")
        self.assertEqual(decoded(script.bodies[-1])["upload_seq"], 3)

    def test_lost_response_replay_sends_a_new_seq_without_blocking_offer(self):
        publisher, script = self.make([(200, b'{"ok":true,"replayed":true}')])
        script.block = True
        publisher.offer(snap(1, "ONE"), 0)
        worker = threading.Thread(target=publisher.pump, args=(0,))
        worker.start()
        self.assertTrue(script.entered.wait(1))
        started = time.monotonic()
        publisher.offer(snap(1, "ONE"), 0)
        self.assertLess(time.monotonic() - started, 0.2)
        script.release.set()
        worker.join(2)
        self.assertEqual(publisher.pump(0), "sent")
        self.assertEqual(decoded(script.bodies[0])["upload_seq"], 1)
        self.assertEqual(decoded(script.bodies[1])["upload_seq"], 2)

    def test_conflict_stops_until_seq_is_set(self):
        publisher, script = self.make([(409, b'{"error":"conflict"}')])
        publisher.offer(snap(1, "ONE"), 0)
        self.assertEqual(publisher.pump(0), "halted")
        publisher.offer(snap(2, "TWO"), 10)
        self.assertEqual(publisher.pump(10), "halted")
        self.assertEqual(len(script.bodies), 1)
        publisher.set_seq(7)
        publisher.offer(snap(2, "TWO"), 20)
        self.assertEqual(publisher.pump(20), "sent")
        self.assertEqual(decoded(script.bodies[-1])["upload_seq"], 8)

    def test_usb_send_happens_before_sink_and_sink_errors_do_not_escape(self):
        events = []

        class Link:
            def send(self, data):
                events.append(("usb", data))

            def close(self):
                return None

        def sink(snapshot, now):
            events.append(("sink", snapshot["rows"][0]["label"], now))
            raise RuntimeError("network down")

        store = Store(":memory:", boot_id=new_boot_id())
        try:
            collector = Collector(store, lambda: 0, Link(), sink)
            self.assertEqual(events[0][0], "usb")
            self.assertEqual(collector.sent_lines[0][:1], "{")
        finally:
            store.close()
        events.clear()

        class Later:
            def send(self, data):
                events.append("usb")

            def close(self):
                return None

        def slow(snapshot, now):
            events.append("sink")

        store = Store(":memory:", boot_id=new_boot_id())
        try:
            Collector(store, lambda: 0, Later(), slow)
        finally:
            store.close()
        self.assertEqual(events, ["usb", "sink"])

    def test_snapshot_file_expires_with_the_source(self):
        publisher, script = self.make()
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "latest.snapshot.json"
            write_snapshot_file(path, snap(1, "FILE"))
            mode = stat.S_IMODE(path.stat().st_mode)
            self.assertEqual(mode & 0o077, 0)
            self.assertEqual(consider_file(path, publisher, path.stat().st_mtime, 0, 8), "offered")
            self.assertEqual(publisher.pump(0), "sent")
            os.utime(path, (path.stat().st_mtime - 30, path.stat().st_mtime - 30))
            self.assertEqual(consider_file(path, publisher, time.time(), 5000, 8), "quiet")
            self.assertEqual(publisher.pump(5000), "quiet")
            self.assertEqual(len(script.bodies), 1)

    def test_public_url_must_be_https(self):
        with self.assertRaises(UsageError):
            HttpTransport("http://desk-relay.example/v1/snapshot", "write-token-zzzz-0001")
        HttpTransport("https://desk-relay.example/v1/snapshot", "write-token-zzzz-0001")
        HttpTransport("http://127.0.0.1:8787/v1/snapshot", "write-token-zzzz-0001")

    def test_world_readable_token_file_is_refused(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "write.token"
            path.write_text("write-token-zzzz-0001\n", encoding="utf-8")
            os.chmod(path, 0o644)
            with self.assertRaises(UsageError):
                load_token_file(path)
            os.chmod(path, 0o600)
            self.assertEqual(load_token_file(path), "write-token-zzzz-0001")

import json
import logging
import sys
import threading
import unittest
from http.client import HTTPConnection
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "relay"))
sys.path.insert(0, str(ROOT / "host"))

from desk_agent_display.roster import ROSTER, build_rows, roster_snapshot
from desk_relay.core import ConfigError, RelayCore, load_config
from desk_relay.server import RelayHTTPServer

WRITE = "write-token-zzzz-0001"
READ = "read-token-zzzz-0001"
WRITE_B = "write-token-zzzz-0002"
READ_B = "read-token-zzzz-0002"


def tokens():
    return (
        {"secret": WRITE, "channel": "desk", "role": "write"},
        {"secret": READ, "channel": "desk", "role": "read"},
        {"secret": WRITE_B, "channel": "other", "role": "write"},
        {"secret": READ_B, "channel": "other", "role": "read"},
    )


def snap(seq=1, state="running", label="DEMO", boot="host-demo-1", key="claude:s1:t1"):
    counts = {"running": 0, "attention": 0, "ended": 0}
    if state == "running":
        counts["running"] = 1
    elif state == "ended":
        counts["ended"] = 1
    else:
        counts["attention"] = 1
    return {
        "v": 1,
        "boot_id": boot,
        "seq": seq,
        "counts": counts,
        "rows": [{"key": key, "agent": "claude", "label": label, "state": state}],
    }


def body(seq, snapshot):
    return json.dumps(
        {"upload_seq": seq, "snapshot": snapshot},
        ensure_ascii=False,
        separators=(",", ":"),
    ).encode("utf-8")


class RelayCoreTest(unittest.TestCase):
    def setUp(self):
        self.core = RelayCore(":memory:", tokens(), rate_per_minute=60)

    def tearDown(self):
        self.core.close()

    def test_sequence_goes_offline_without_reviving_old_tasks(self):
        fixture = json.loads((ROOT / "fixtures" / "relay_sequence.json").read_text(encoding="utf-8"))
        for step in fixture["steps"][:2]:
            status, payload = self.core.post(WRITE, body(step["upload_seq"], step["snapshot"]), step["at_ms"])
            self.assertEqual(status, 200)
            self.assertFalse(payload["replayed"])
            view_status, view = self.core.get(READ, step["at_ms"])
            self.assertEqual(view_status, 200)
            self.assertEqual(view["state"], "fresh")
            self.assertEqual(view["snapshot"]["rows"][0]["state"], step["snapshot"]["rows"][0]["state"])
        ended = fixture["steps"][1]
        status, payload = self.core.post(WRITE, body(ended["upload_seq"], ended["snapshot"]), 10000)
        self.assertEqual(status, 200)
        self.assertTrue(payload["replayed"])
        status, view = self.core.get(READ, 14999)
        self.assertEqual(view["state"], "fresh")
        self.assertEqual(view["snapshot"]["rows"][0]["state"], "ended")
        status, view = self.core.get(READ, ended["at_ms"] + fixture["offline_after_ms"])
        self.assertEqual(status, 200)
        self.assertEqual(view["state"], "stale")
        self.assertIsNone(view["snapshot"])
        restored = fixture["steps"][2]
        status, payload = self.core.post(
            WRITE, body(restored["upload_seq"], restored["snapshot"]), restored["at_ms"]
        )
        self.assertFalse(payload["replayed"])
        status, view = self.core.get(READ, restored["at_ms"])
        self.assertEqual(view["state"], "fresh")
        self.assertEqual(view["snapshot"]["rows"][0]["key"], "claude:s1:t2")

    def test_rejected_requests_do_not_refresh_or_replace(self):
        status, _payload = self.core.post(WRITE, body(2, snap(2, "running")), 0)
        self.assertEqual(status, 200)
        self.assertEqual(self.core.post(WRITE, body(1, snap(9, "ended", "OLD")), 1000)[0], 409)
        changed = snap(2, "ended", "OTHER")
        self.assertEqual(self.core.post(WRITE, body(2, changed), 2000)[0], 409)
        self.assertEqual(self.core.post(READ, body(3, snap(3)), 3000)[0], 403)
        self.assertEqual(self.core.get(WRITE, 3000)[0], 403)
        self.assertEqual(self.core.post("", body(3, snap(3)), 3000)[0], 401)
        self.assertEqual(self.core.post(WRITE, b"{}", 3000)[0], 400)
        self.assertEqual(self.core.post(WRITE, b'{"upload_seq":1,"upload_seq":2}', 3000)[0], 400)
        leaked = snap(3, "running", "Users")
        leaked["rows"][0]["label"] = "/Users/me"
        self.assertEqual(self.core.post(WRITE, body(3, leaked), 3000)[0], 400)
        leaked = snap(3)
        leaked["rows"][0]["prompt"] = "secret"
        self.assertEqual(self.core.post(WRITE, body(3, leaked), 3000)[0], 400)
        wide = snap(3)
        wide["rows"] = [dict(wide["rows"][0], key="k{}".format(i), label="R{}".format(i)) for i in range(8)]
        self.assertEqual(self.core.post(WRITE, body(3, wide), 3000)[0], 400)
        self.assertEqual(self.core.post(WRITE, b"x" * 2049, 3000)[0], 413)
        huge = snap(3, label="DEMO")
        huge["rows"][0]["label"] = "A" * 16
        huge["rows"] = [dict(huge["rows"][0], key="row-{}".format(i), label="L{}".format(i)) for i in range(7)]
        padded = {"upload_seq": 3, "snapshot": huge, "pad": "Z" * 1800}
        raw = json.dumps(padded, separators=(",", ":")).encode("utf-8")
        self.assertGreater(len(raw), 2048)
        self.assertEqual(self.core.post(WRITE, raw[:2048] + b"yyyy", 3000)[0], 413)
        status, view = self.core.get(READ, 3000)
        self.assertEqual(view["state"], "fresh")
        self.assertEqual(view["age_ms"], 3000)
        self.assertEqual(view["snapshot"]["rows"][0]["label"], "DEMO")
        self.assertNotIn("prompt", view["snapshot"]["rows"][0])

    def test_channels_rate_limit_and_watermark_do_not_refresh(self):
        self.assertEqual(self.core.post(WRITE_B, body(1, snap(1, label="OTHER")), 0)[0], 200)
        status, view = self.core.get(READ, 0)
        self.assertEqual(view["state"], "waiting")
        self.assertIsNone(view["snapshot"])
        self.assertEqual(self.core.get(READ_B, 0)[1]["snapshot"]["rows"][0]["label"], "OTHER")
        self.core.rate_per_minute = 2
        self.assertEqual(self.core.post(WRITE, body(1, snap(1)), 0)[0], 200)
        self.assertEqual(self.core.post(WRITE, body(2, snap(2, "ended")), 10)[0], 200)
        self.assertEqual(self.core.post(WRITE, body(3, snap(3)), 20)[0], 429)
        status, view = self.core.get(READ, 20)
        self.assertEqual(view["snapshot"]["seq"], 2)
        status, mark = self.core.watermark(WRITE, 70000)
        self.assertEqual(status, 200)
        self.assertEqual(mark["upload_seq"], 2)
        self.assertNotIn("snapshot", mark)
        self.assertEqual(self.core.watermark(READ, 70000)[0], 403)
        status, view = self.core.get(READ, 70000)
        self.assertEqual(view["state"], "stale")
        self.assertIsNone(view["snapshot"])

    def test_restart_keeps_the_watermark_and_drops_the_snapshot(self):
        import tempfile

        with tempfile.TemporaryDirectory() as folder:
            path = str(Path(folder) / "relay.sqlite")
            first = RelayCore(path, tokens())
            raw = body(4, snap(4, "ended"))
            self.assertEqual(first.post(WRITE, raw, 0)[0], 200)
            first.close()
            second = RelayCore(path, tokens())
            self.assertEqual(second.get(READ, 0)[1]["state"], "waiting")
            status, payload = second.post(WRITE, raw, 50)
            self.assertEqual(status, 200)
            self.assertTrue(payload["replayed"])
            self.assertEqual(second.get(READ, 50)[1]["state"], "waiting")
            self.assertEqual(second.watermark(WRITE, 50)[1]["upload_seq"], 4)
            status, payload = second.post(WRITE, body(5, snap(5)), 80)
            self.assertFalse(payload["replayed"])
            self.assertEqual(second.get(READ, 80)[1]["state"], "fresh")
            second.close()

    def test_roster_snapshot_is_accepted_and_key_order_is_idempotent(self):
        rows, counts = build_rows(
            {"codex": 7, "agy": 10, "grok": 4},
            {agent: "idle" for agent, _label in ROSTER},
            {"zcode": "PLAN", "cursor": "ULTRA"},
        )
        snapshot = roster_snapshot(rows, counts, "host-demo-1", 1)
        self.assertEqual(self.core.post(WRITE, body(1, snapshot), 0)[0], 200)
        reordered = json.dumps(
            {"snapshot": snapshot, "upload_seq": 1},
            ensure_ascii=False,
            separators=(",", ":"),
            sort_keys=True,
        ).encode("utf-8")
        status, payload = self.core.post(WRITE, reordered, 1000)
        self.assertEqual(status, 200)
        self.assertTrue(payload["replayed"])
        self.assertEqual(self.core.get(READ, 1000)[1]["age_ms"], 1000)

    def test_example_config_cannot_start(self):
        with self.assertRaises(ConfigError):
            load_config(ROOT / "relay" / "config.example.json", ":memory:")


class RelayHttpTest(unittest.TestCase):
    def test_http_hides_tokens_and_snapshot_text(self):
        core = RelayCore(":memory:", tokens())
        server = RelayHTTPServer(("127.0.0.1", 0), core)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        port = server.server_address[1]
        label = "ZZSECRET"
        try:
            with self.assertLogs("desk_relay.access", level=logging.INFO) as captured:
                connection = HTTPConnection("127.0.0.1", port, timeout=2)
                connection.request(
                    "POST",
                    "/v1/snapshot",
                    body=body(1, snap(1, label=label)),
                    headers={
                        "Authorization": "Bearer " + WRITE,
                        "Content-Type": "application/json",
                    },
                )
                posted = connection.getresponse()
                self.assertEqual(posted.status, 200)
                self.assertEqual(posted.getheader("Cache-Control"), "no-store")
                posted.read()
                connection.request(
                    "GET",
                    "/v1/snapshot",
                    headers={"Authorization": "Bearer " + READ},
                )
                got = connection.getresponse()
                payload = json.loads(got.read().decode("utf-8"))
                self.assertEqual(payload["state"], "fresh")
                self.assertEqual(payload["snapshot"]["rows"][0]["label"], label)
                connection.request(
                    "GET",
                    "/v1/snapshot?token=" + WRITE,
                    headers={"Authorization": "Bearer " + READ},
                )
                hidden = connection.getresponse()
                self.assertEqual(hidden.status, 404)
                hidden.read()
                connection.close()
            text = "\n".join(captured.output)
            self.assertNotIn(WRITE, text)
            self.assertNotIn(READ, text)
            self.assertNotIn(label, text)
        finally:
            server.shutdown()
            server.server_close()
            core.close()

    def test_firmware_keeps_certificate_checks(self):
        text = []
        for path in sorted((ROOT / "firmware" / "src").glob("*")):
            if path.suffix in {".cpp", ".h"}:
                text.append(path.read_text(encoding="utf-8"))
        joined = "\n".join(text)
        self.assertNotIn("setInsecure", joined)
        self.assertIn("setCACert", joined)
        self.assertIn("setHandshakeTimeout(4)", joined)

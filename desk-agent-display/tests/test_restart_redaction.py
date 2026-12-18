import logging
import os
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "host"))

from desk_agent_display.cli import main
from desk_agent_display.errors import Rejected
from desk_agent_display.machine import apply_event
from desk_agent_display.preview import format_snapshot
from desk_agent_display.snapshot import build_snapshot
from desk_agent_display.spool import enqueue
from desk_agent_display.store import Store

MARKERS = (
    b"fakeprompt-do-not-store",
    b"fakekey-not-a-real-secret",
    b"fake-transcript-body",
    b"/Users/nobody/secret-project",
)


def sample(event_id, agent, name, ts, turn="t1"):
    return {
        "v": 1,
        "event_id": event_id,
        "agent": agent,
        "session_id": "s1",
        "turn_id": turn,
        "event": name,
        "ts": ts,
        "project_alias": "DEMO",
    }


def assert_clean(testcase, blob):
    for marker in MARKERS:
        testcase.assertNotIn(marker, blob)


class RestartRedactionTest(unittest.TestCase):
    def test_restart_marks_running_unknown_until_new_terminal_evidence(self):
        path = ROOT / "build" / "restart.sqlite"
        path.parent.mkdir(parents=True, exist_ok=True)
        if path.exists():
            path.unlink()
        store = Store(str(path), boot_id="boot-aaa")
        self.assertEqual(
            apply_event(store, sample("c1", "claude", "started", "2026-12-18T01:00:00Z")),
            "applied",
        )
        self.assertEqual(
            apply_event(store, sample("c2", "claude", "stopped", "2026-12-18T01:00:06Z")),
            "applied",
        )
        self.assertEqual(
            apply_event(store, sample("g1", "grok", "started", "2026-12-18T01:00:05Z")),
            "applied",
        )
        store.close()

        reopened = Store(str(path), boot_id="boot-bbb")
        try:
            states = {(turn["agent"], turn["turn_id"]): turn["state"] for turn in reopened.turns()}
            self.assertEqual(states[("claude", "t1")], "ended")
            self.assertEqual(states[("grok", "t1")], "unknown")
            self.assertNotIn("failed", states.values())
            self.assertEqual(
                apply_event(reopened, sample("g1", "grok", "started", "2026-12-18T01:00:05Z")),
                "duplicate",
            )
            self.assertEqual(
                apply_event(reopened, sample("g2", "grok", "started", "2026-12-18T01:00:07Z")),
                "ignored",
            )
            self.assertEqual(
                apply_event(reopened, sample("g3", "grok", "stopped", "2026-12-18T01:00:01Z")),
                "ignored",
            )
            self.assertEqual(reopened.get_turn("grok", "s1", "t1")["state"], "unknown")
            unknown_text = format_snapshot(build_snapshot(reopened.turns(), "boot-bbb", 1))
            self.assertIn("UNK DEMO grok 状态未知", unknown_text)
            self.assertNotIn("FAIL ", unknown_text)
            self.assertEqual(
                apply_event(reopened, sample("g4", "grok", "stopped", "2026-12-18T01:00:08Z")),
                "applied",
            )
            self.assertEqual(reopened.get_turn("grok", "s1", "t1")["state"], "ended")
            self.assertEqual(
                apply_event(reopened, sample("g5", "grok", "started", "2026-12-18T01:00:09Z", "t2")),
                "applied",
            )
            self.assertEqual(reopened.get_turn("grok", "s1", "t2")["state"], "running")
            self.assertEqual(reopened.get_turn("claude", "s1", "t1")["state"], "ended")
            text = format_snapshot(build_snapshot(reopened.turns(), "boot-bbb", 1))
            self.assertIn("本轮结束", text)
            self.assertIn("进行中", text)
        finally:
            reopened.close()

    def test_secrets_never_reach_disk_logs_or_preview(self):
        raw = {
            "v": 1,
            "event_id": "e-redact",
            "agent": "claude",
            "session_id": "s1",
            "turn_id": "t1",
            "event": "started",
            "ts": "2026-12-18T01:00:00Z",
            "project_alias": "DEMO",
            "prompt": "fakeprompt-do-not-store",
            "api_key": "fakekey-not-a-real-secret",
            "transcript": "fake-transcript-body",
            "path": "/Users/nobody/secret-project",
        }
        spool = ROOT / "build" / "spool-redact"
        if spool.exists():
            for child in spool.rglob("*"):
                if child.is_file():
                    child.unlink()
        queued = enqueue(spool, raw)
        assert_clean(self, queued.read_bytes())
        assert_clean(self, (spool / "seq").read_bytes())

        records = []

        class ListHandler(logging.Handler):
            def emit(self, record):
                records.append(record.getMessage())

        logger = logging.getLogger("desk_agent_display")
        logger.setLevel(logging.INFO)
        handler = ListHandler()
        logger.addHandler(handler)
        path = ROOT / "build" / "redact.sqlite"
        if path.exists():
            path.unlink()
        try:
            from desk_agent_display.machine import apply_and_log

            store = Store(str(path), boot_id="host-demo-1")
            try:
                self.assertEqual(apply_and_log(store, raw), "applied")
                bad = dict(raw)
                bad["event_id"] = "e-path"
                bad["project_alias"] = "/Users/nobody/secret-project"
                self.assertEqual(apply_and_log(store, bad), "rejected")
                text = format_snapshot(build_snapshot(store.turns(), "host-demo-1", 1))
            finally:
                store.close()
        finally:
            logger.removeHandler(handler)
        assert_clean(self, path.read_bytes())
        assert_clean(self, text.encode("utf-8"))
        assert_clean(self, "\n".join(records).encode("utf-8"))
        self.assertIn("DEMO", text)
        self.assertTrue(any("e-redact applied" in line for line in records))
        with self.assertRaises(Rejected):
            enqueue(spool, {"project_alias": "/Users/nobody/secret-project"})
        for child in spool.rglob("*"):
            if child.is_file():
                assert_clean(self, child.read_bytes())

        env = dict(os.environ)
        env["PYTHONPATH"] = str(ROOT / "host")
        preview = subprocess.run(
            [
                sys.executable,
                "-m",
                "desk_agent_display",
                "preview",
                "--fixture",
                str(ROOT / "fixtures" / "poison_line.jsonl"),
                "--boot-id",
                "host-demo-1",
            ],
            cwd=str(ROOT),
            env=env,
            capture_output=True,
        )
        self.assertEqual(preview.returncode, 0, preview.stderr.decode("utf-8", "replace"))
        assert_clean(self, preview.stdout)
        assert_clean(self, preview.stderr)
        self.assertIn("进行中".encode("utf-8"), preview.stdout)

        db = ROOT / "build" / "serve.sqlite"
        if db.exists():
            db.unlink()
        serve_spool = ROOT / "build" / "serve-spool"
        if serve_spool.exists():
            for child in serve_spool.rglob("*"):
                if child.is_file():
                    child.unlink()
        enqueue(serve_spool, raw)
        code = main(
            [
                "serve",
                "--once",
                "--db",
                str(db),
                "--spool",
                str(serve_spool),
                "--boot-id",
                "host-demo-1",
            ]
        )
        self.assertEqual(code, 0)
        assert_clean(self, db.read_bytes())
        self.assertEqual(list((serve_spool / "inbox").glob("*.json")), [])

    def test_columns_are_only_the_whitelist(self):
        store = Store(":memory:", boot_id="host-demo-1")
        try:
            columns = {
                row[1]
                for row in store.conn.execute("PRAGMA table_info(events)").fetchall()
            }
        finally:
            store.close()
        self.assertEqual(
            columns,
            {
                "event_id",
                "v",
                "agent",
                "session_id",
                "turn_id",
                "event",
                "ts",
                "project_alias",
            },
        )


if __name__ == "__main__":
    unittest.main()

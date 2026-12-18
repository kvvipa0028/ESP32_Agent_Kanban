import json
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "host"))

from desk_agent_display.cli import main
from desk_agent_display.collector import Collector
from desk_agent_display.constants import new_boot_id
from desk_agent_display.errors import SerialError, UsageError
from desk_agent_display.serial_link import SerialLink
from desk_agent_display.store import Store


class ManualClock:
    def __init__(self):
        self.now = 0

    def __call__(self):
        return self.now


def started():
    return {
        "v": 1,
        "event_id": "e1",
        "agent": "claude",
        "session_id": "s1",
        "turn_id": "t1",
        "event": "started",
        "ts": "2026-12-18T01:00:00Z",
        "project_alias": "DEMO",
    }


class OpenFlaky:
    def __init__(self):
        self.fail_open = 2
        self.opened = 0
        self.writes = []

    def opener(self, port):
        self.opened += 1
        if self.fail_open:
            self.fail_open -= 1
            raise OSError("down")
        return self

    def write(self, data):
        self.writes.append(data)

    def flush(self):
        return None

    def close(self):
        return None


class WriteFlaky:
    def __init__(self):
        self.fail_write = 1
        self.writes = []

    def opener(self, port):
        return self

    def write(self, data):
        if self.fail_write:
            self.fail_write -= 1
            raise OSError("write")
        self.writes.append(data)

    def flush(self):
        return None

    def close(self):
        return None


class SerialCliTest(unittest.TestCase):
    def test_heartbeat_bumps_seq_without_changing_rows(self):
        clock = ManualClock()
        store = Store(":memory:", boot_id="host-demo-1")
        try:
            collector = Collector(store, clock)
            self.assertEqual(collector.seq, 1)
            first = json.loads(collector.sent_lines[0])
            self.assertEqual(first["rows"], [])
            self.assertEqual(collector.ingest(started()), "applied")
            self.assertEqual(collector.ingest(started()), "duplicate")
            self.assertEqual(collector.seq, 2)
            clock.now = 1999
            collector.tick(1999)
            self.assertEqual(collector.seq, 2)
            clock.now = 2000
            collector.tick(2000)
            self.assertEqual(collector.seq, 3)
            second = json.loads(collector.sent_lines[1])
            third = json.loads(collector.sent_lines[2])
            self.assertEqual(second["rows"], third["rows"])
            self.assertEqual(second["counts"], third["counts"])
            self.assertEqual(third["seq"], 3)
            self.assertEqual(third["rows"][0]["key"], "claude:s1:t1")
            self.assertLessEqual(len(collector.sent_lines[-1].encode("utf-8")), 1025)
        finally:
            store.close()

    def test_serial_retries_then_sends_only_the_explicit_port(self):
        flaky = OpenFlaky()
        link = SerialLink("/dev/cu.explicit-test", opener=flaky.opener, attempts=3)
        store = Store(":memory:", boot_id="host-demo-1")
        try:
            Collector(store, ManualClock(), link)
        finally:
            store.close()
        self.assertEqual(flaky.opened, 3)
        self.assertEqual(len(flaky.writes), 1)
        self.assertTrue(flaky.writes[0].endswith(b"\n"))
        self.assertNotIn(b"fakeprompt", flaky.writes[0])

        writer = WriteFlaky()
        again = SerialLink("/dev/cu.explicit-test", opener=writer.opener, attempts=3)
        again.send(b"{\"v\":1}\n")
        self.assertEqual(writer.writes, [b"{\"v\":1}\n"])

        with self.assertRaises(UsageError):
            SerialLink("")
        with self.assertRaises(UsageError):
            SerialLink("auto")
        with self.assertRaises(UsageError):
            SerialLink(" Auto ")

        dead = SerialLink("/dev/cu.explicit-test", opener=lambda port: (_ for _ in ()).throw(OSError("no")), attempts=2)
        with self.assertRaises(SerialError):
            dead.send(b"{}\n")

    def test_replay_refuses_to_guess_a_port(self):
        fixture = str(ROOT / "fixtures" / "plan_example_event.json")
        self.assertEqual(main(["replay", "--fixture", fixture]), 2)
        self.assertEqual(main(["replay", "--fixture", fixture, "--port", "auto"]), 2)
        left = new_boot_id()
        right = new_boot_id()
        self.assertNotEqual(left, right)
        self.assertTrue(left.startswith("host-"))

    def test_preview_command_exits_zero(self):
        import os
        import subprocess

        env = dict(os.environ)
        env["PYTHONPATH"] = str(ROOT / "host")
        proc = subprocess.run(
            [
                sys.executable,
                "-m",
                "desk_agent_display",
                "preview",
                "--fixture",
                str(ROOT / "fixtures" / "two_sessions.jsonl"),
                "--boot-id",
                "host-demo-1",
            ],
            cwd=str(ROOT),
            env=env,
            capture_output=True,
        )
        self.assertEqual(proc.returncode, 0, proc.stderr.decode("utf-8", "replace"))
        stdout = proc.stdout.decode("utf-8")
        self.assertIn("END DEMO claude 本轮结束", stdout)
        self.assertIn("FAIL DEMO grok 失败", stdout)
        self.assertIn("RUN DEMO grok 进行中", stdout)
        self.assertIn("CODEX 未接入", stdout)
        self.assertNotIn("已交付", stdout)
        self.assertNotIn("待验收", stdout)


if __name__ == "__main__":
    unittest.main()

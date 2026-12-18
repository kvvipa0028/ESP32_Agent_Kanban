import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "host"))

from desk_agent_display.machine import apply_event, fold_events, load_events
from desk_agent_display.preview import format_snapshot
from desk_agent_display.snapshot import encode_snapshot
from desk_agent_display.store import Store


def rows(snapshot):
    return [(row["key"], row["state"]) for row in snapshot["rows"]]


def sample(event_id, agent, session, turn, name, ts, alias="DEMO"):
    return {
        "v": 1,
        "event_id": event_id,
        "agent": agent,
        "session_id": session,
        "turn_id": turn,
        "event": name,
        "ts": ts,
        "project_alias": alias,
    }


class SessionTest(unittest.TestCase):
    def test_two_parallel_sessions_do_not_cross(self):
        events = load_events(ROOT / "fixtures" / "two_sessions.jsonl")
        self.assertEqual(sum(1 for event in events if event["event_id"] == "g-fail"), 10)
        snapshots, results = fold_events(events, boot_id="host-demo-1")
        self.assertEqual(results.count("applied"), 5)
        self.assertEqual(results.count("duplicate"), 9)
        self.assertEqual(results.count("ignored"), 1)
        self.assertEqual(rows(snapshots[0]), [("claude:s1:t1", "running")])
        self.assertEqual(snapshots[0]["counts"], {"running": 1, "attention": 0, "ended": 0})
        self.assertEqual(
            rows(snapshots[1]),
            [("grok:s1:t1", "running"), ("claude:s1:t1", "running")],
        )
        self.assertEqual(snapshots[1]["counts"]["running"], 2)
        self.assertEqual(
            rows(snapshots[2]),
            [("grok:s1:t1", "running"), ("claude:s1:t1", "ended")],
        )
        self.assertEqual(snapshots[2]["counts"], {"running": 1, "attention": 0, "ended": 1})
        self.assertEqual(
            rows(snapshots[3]),
            [("grok:s1:t1", "failed"), ("claude:s1:t1", "ended")],
        )
        self.assertEqual(
            rows(snapshots[4]),
            [
                ("grok:s1:t1", "failed"),
                ("grok:s1:t2", "running"),
                ("claude:s1:t1", "ended"),
            ],
        )
        self.assertEqual(snapshots[4]["counts"], {"running": 1, "attention": 1, "ended": 1})
        text = "\n".join(format_snapshot(snapshot) for snapshot in snapshots)
        self.assertIn("END DEMO claude 本轮结束", text)
        self.assertIn("FAIL DEMO grok 失败", text)
        self.assertIn("RUN DEMO grok 进行中", text)
        self.assertNotIn("已交付", text)
        self.assertNotIn("待验收", text)
        for line in text.splitlines():
            if line.startswith("END "):
                self.assertIn("本轮结束", line)
                self.assertNotIn("grok", line)
            if line.startswith("FAIL "):
                self.assertNotIn("claude", line)
        expected_lines = [
            line
            for line in (ROOT / "fixtures" / "two_sessions.expected.jsonl")
            .read_text(encoding="utf-8")
            .splitlines()
            if line.strip()
        ]
        self.assertEqual([encode_snapshot(snapshot) for snapshot in snapshots], expected_lines)

    def test_stop_then_later_start_stays_ended(self):
        snapshots, results = fold_events(
            load_events(ROOT / "fixtures" / "reorder_stop_then_start.jsonl"),
            boot_id="host-demo-1",
        )
        self.assertEqual(results, ["applied", "ignored"])
        self.assertEqual(rows(snapshots[-1]), [("claude:s1:t1", "ended")])
        self.assertIn("本轮结束", format_snapshot(snapshots[-1]))
        self.assertNotIn("RUN ", format_snapshot(snapshots[-1]))

    def test_older_stop_does_not_end_a_newer_start(self):
        snapshots, results = fold_events(
            load_events(ROOT / "fixtures" / "reorder_old_stop.jsonl"),
            boot_id="host-demo-1",
        )
        self.assertEqual(results, ["applied", "ignored"])
        self.assertEqual(rows(snapshots[-1]), [("claude:s9:t9", "running")])

    def test_cancel_is_attention_not_round_end(self):
        events = [
            sample("a", "claude", "s1", "t1", "started", "2026-12-18T01:00:00Z"),
            sample("b", "claude", "s1", "t1", "cancelled", "2026-12-18T01:00:01Z"),
        ]
        snapshots, results = fold_events(events, boot_id="host-demo-1")
        self.assertEqual(results, ["applied", "applied"])
        self.assertEqual(snapshots[-1]["counts"], {"running": 0, "attention": 1, "ended": 0})
        self.assertEqual(rows(snapshots[-1]), [("claude:s1:t1", "cancelled")])
        text = format_snapshot(snapshots[-1])
        self.assertIn("CANCEL DEMO claude 已取消", text)
        self.assertNotIn("本轮结束", text)

    def test_failure_priority_keeps_only_three_rows(self):
        path = ROOT / "build" / "priority.sqlite"
        path.parent.mkdir(parents=True, exist_ok=True)
        if path.exists():
            path.unlink()
        store = Store(str(path), boot_id="boot-priority")
        try:
            pairs = [
                sample("run", "claude", "sa", "t1", "started", "2026-12-18T01:00:03Z", "RUN1"),
                sample("end1", "claude", "sb", "t1", "started", "2026-12-18T01:00:01Z", "END1"),
                sample("end2", "claude", "sb", "t1", "stopped", "2026-12-18T01:00:04Z", "END1"),
                sample("fail1", "grok", "sc", "t1", "started", "2026-12-18T01:00:01Z", "FAIL1"),
                sample("fail2", "grok", "sc", "t1", "failed", "2026-12-18T01:00:02Z", "FAIL1"),
                sample("can1", "grok", "sd", "t1", "started", "2026-12-18T01:00:01Z", "CAN1"),
                sample("can2", "grok", "sd", "t1", "cancelled", "2026-12-18T01:00:02Z", "CAN1"),
                sample("unk", "claude", "se", "t1", "started", "2026-12-18T01:00:06Z", "UNK1"),
            ]
            for event in pairs:
                self.assertEqual(apply_event(store, event), "applied")
        finally:
            store.close()
        reopened = Store(str(path), boot_id="boot-priority-2")
        try:
            from desk_agent_display.snapshot import build_snapshot

            snapshot = build_snapshot(reopened.turns(), reopened.boot_id, 1)
        finally:
            reopened.close()
        self.assertEqual(
            rows(snapshot),
            [
                ("grok:sc:t1", "failed"),
                ("grok:sd:t1", "cancelled"),
                ("claude:se:t1", "unknown"),
            ],
        )
        # 重新打开后，原来进行中的回合也会变成状态未知，已结束的回合不占前三行。
        self.assertEqual(snapshot["counts"], {"running": 0, "attention": 4, "ended": 1})
        self.assertNotIn(("claude:sb:t1", "ended"), rows(snapshot))
        self.assertLessEqual(len(__import__("json").dumps(snapshot).encode("utf-8")), 1024)


if __name__ == "__main__":
    unittest.main()

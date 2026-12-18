import sys
import threading
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "host"))

from desk_agent_display.preview import format_snapshot
from desk_agent_display import roster as roster_module
from desk_agent_display.roster import (
    ROSTER,
    build_rows,
    cursor_meter,
    finished_task,
    keep_known,
    select_tasks,
    task_alias,
    pct_from_agy,
    pct_from_omp,
    roster_snapshot,
    serve_local,
    states_from_processes,
    zcode_meter,
)
from desk_agent_display.snapshot import encode_snapshot


OMP = {
    "reports": [
        {
            "provider": "xai-oauth",
            "limits": [
                {
                    "label": "Grok Build (Weekly)",
                    "amount": {"usedFraction": 0.04},
                },
                {
                    "label": "GrokChat (Weekly)",
                    "amount": {"usedFraction": 0.9},
                },
            ],
        },
        {
            "provider": "openai-codex",
            "limits": [
                {"label": "5 hours", "amount": {"usedFraction": 0.02}},
                {"label": "7 days", "amount": {"usedFraction": 0.05}},
            ],
        },
    ]
}

AGY = {
    "command": {
        "data": {
            "groups": [
                {
                    "name": "Gemini Models",
                    "buckets": [
                        {"id": "gemini-5h", "window": "5h", "remaining_fraction": 0.5},
                        {"id": "gemini-weekly", "window": "weekly", "remaining_fraction": 0.8},
                    ],
                },
                {
                    "name": "Claude and GPT models",
                    "buckets": [{"remaining_fraction": 0.1}],
                },
            ]
        }
    }
}


class RosterTest(unittest.TestCase):
    def test_usage_percentages_come_from_named_meters(self):
        parsed = pct_from_omp(OMP)
        self.assertEqual(parsed["codex"], {"h": 2, "w": 5})
        self.assertEqual(parsed["grok"], 4)
        self.assertEqual(pct_from_agy(AGY), {"h": 50, "w": 20})
        self.assertIsNone(pct_from_agy({}))
        claude_only = {
            "command": {
                "data": {
                    "groups": [
                        {
                            "name": "Claude and GPT models",
                            "buckets": [{"remaining_fraction": 0.1}],
                        }
                    ]
                }
            }
        }
        self.assertIsNone(pct_from_agy(claude_only))

    def test_seven_rows_keep_order_and_do_not_invent_percent(self):
        installed = {"codex", "agy", "zcode", "cursor", "grok", "omp", "claude"}
        lines = [
            "/usr/bin/grok --resume abc",
            "/Applications/Gemini.app/Contents/Helpers/agy --hub --hub-port=1",
            "/Applications/Codex.app/Contents/MacOS/codex app-server --listen",
            "/Applications/ZCode.app/Contents/MacOS/ZCode",
        ]
        states = states_from_processes(lines, installed, grok_pids=(3131,))
        self.assertEqual(states["grok"], "running")
        self.assertEqual(states["agy"], "idle")
        self.assertEqual(states["codex"], "idle")
        self.assertEqual(states["zcode"], "idle")
        pcts = pct_from_omp(OMP)
        pcts["agy"] = pct_from_agy(AGY)
        pcts["claude"] = 80
        pcts["cursor"] = 33
        meters = {"zcode": "PLAN", "cursor": "ULTRA", "claude": "HIDDEN"}
        rows, counts = build_rows(pcts, states, meters)
        self.assertEqual([row["label"] for row in rows], [label for _agent, label in ROSTER])
        self.assertEqual(rows[0]["pct"], 2)
        self.assertEqual(rows[0]["w"], 5)
        self.assertEqual(rows[1]["pct"], 50)
        self.assertEqual(rows[1]["w"], 20)
        self.assertNotIn("pct", rows[2])
        self.assertEqual(rows[2]["meter"], "PLAN")
        self.assertNotIn("pct", rows[3])
        self.assertEqual(rows[3]["meter"], "ULTRA")
        self.assertEqual(rows[4]["state"], "running")
        self.assertNotIn("pct", rows[5])
        self.assertNotIn("meter", rows[5])
        self.assertNotIn("pct", rows[6])
        self.assertNotIn("meter", rows[6])
        self.assertEqual(counts["running"], 1)
        snapshot = roster_snapshot(rows, counts, "host-demo-1", 1)
        encoded = encode_snapshot(snapshot)
        self.assertLessEqual(len(encoded.encode("utf-8")), 1024)
        text = format_snapshot(snapshot)
        self.assertIn("IDLE Codex codex 空闲 5h   2% W   5%", text)
        self.assertIn("IDLE Antigravity agy 空闲 5h  50% W  20%", text)
        self.assertIn("RUN GrokBuild grok 进行中   4%", text)
        self.assertIn("IDLE Zcode zcode 空闲 PLAN", text)
        self.assertIn("IDLE Cursor cursor 空闲 ULTRA", text)
        self.assertNotIn("ClaudeCode claude 空闲 ", text)
        self.assertNotIn("OMP omp 空闲 ", text)
        self.assertNotIn("已交付", text)

    def test_plan_meters_are_not_percentages(self):
        cache = {
            "entryStatus": {
                "items": {
                    "builtin:bigmodel-coding-plan": {"status": "available"},
                    "builtin:zai-coding-plan": {"status": "unavailable"},
                }
            }
        }
        self.assertEqual(zcode_meter(cache), "PLAN")
        self.assertEqual(cursor_meter("ultra", "active"), "ULTRA")
        self.assertEqual(cursor_meter("pro", "canceled"), "OFF")
        self.assertIsNone(zcode_meter({}))
        states = states_from_processes([], set(), ())
        rows, _counts = build_rows({}, states)
        self.assertTrue(all(row["state"] == "absent" for row in rows))

    def test_slow_usage_probe_does_not_stall_frames(self):
        entered = threading.Event()
        release = threading.Event()

        def slow_usage():
            entered.set()
            release.wait(3)
            return {agent: None for agent, _label in ROSTER}

        def opener(_port):
            class Port:
                def write(self, data):
                    return len(data)

                def flush(self):
                    return None

                def drain(self):
                    return None

                def close(self):
                    return None

            return Port()

        original = roster_module.read_usage
        roster_module.read_usage = slow_usage
        try:
            started = time.monotonic()
            code = serve_local(
                "/dev/cu.explicit-test",
                interval_s=0.1,
                probe_s=30,
                opener=opener,
                max_frames=3,
            )
            elapsed = time.monotonic() - started
            self.assertTrue(entered.wait(0.5))
        finally:
            release.set()
            roster_module.read_usage = original
        self.assertEqual(code, 0)
        self.assertLess(elapsed, 1.5)

    def test_failed_lookup_keeps_previous_values(self):
        previous = {"codex": 5, "grok": 4, "agy": 62, "zcode": "PLAN", "cursor": "ULTRA"}
        missed = {"codex": None, "grok": None, "agy": None, "zcode": None, "cursor": None}
        kept = keep_known(previous, missed)
        self.assertEqual(kept, previous)
        changed = keep_known(kept, {"codex": 8, "agy": None, "cursor": "OFF"})
        self.assertEqual(changed["codex"], 8)
        self.assertEqual(changed["agy"], 62)
        self.assertEqual(changed["cursor"], "OFF")
        self.assertEqual(changed["zcode"], "PLAN")

    def test_task_counts_and_completion_name(self):
        self.assertEqual(task_alias("/Users/me/Desktop/ESP32"), "ESP32")
        self.assertEqual(task_alias("/tmp/项目"), "task")
        records = [
            {
                "pid": 7,
                "command": "/opt/cursor-agent --worker-dir /Users/me/Desktop/ESP32 --api-key REDACTED",
            },
            {"pid": 8, "command": "/bin/agy --hub --hub-port=1"},
            {"pid": 9, "command": "/bin/zcode-cli"},
            {"pid": 10, "command": "/bin/zcode-cli"},
            {"pid": 11, "command": "/bin/codex --listen unix://daemon"},
        ]
        cwds = {9: "/tmp/plugin-workspace", 10: "/work/macOSandIOS"}
        grok = {"sess-1": "wechat_cli", "sess-2": "wechat_cli"}
        installed = {"cursor", "agy", "zcode", "codex", "grok", "claude", "omp"}
        found = select_tasks(records, cwds, grok, installed)
        self.assertEqual(found["cursor"], {"7": "ESP32"})
        self.assertEqual(found["agy"], {})
        self.assertEqual(found["zcode"], {"10": "macOSandIOS"})
        self.assertEqual(found["codex"], {})
        self.assertEqual(len(found["grok"]), 2)
        self.assertNotIn("REDACTED", str(found))
        missed = select_tasks(records, None, grok, installed)
        self.assertNotIn("zcode", missed)
        self.assertIn("cursor", missed)
        done = finished_task(found, {"cursor": {}, "zcode": found["zcode"]})
        self.assertEqual(done["cursor"], "ESP32")
        self.assertNotIn("zcode", done)
        kept = finished_task({"cursor": {"7": "ESP32"}}, {})
        self.assertEqual(kept, {})
        rows, counts = build_rows(
            {},
            {"cursor": "running", "codex": "idle"},
            tasks={"cursor": found["cursor"], "codex": {}},
            notices={"cursor": "ESP32"},
        )
        cursor = rows[3]
        self.assertEqual(cursor["n"], 1)
        self.assertEqual(cursor["done"], "ESP32")
        self.assertEqual(counts["running"], 1)
        text = format_snapshot(roster_snapshot(rows, counts, "host-demo-1", 1))
        self.assertIn("完成:ESP32", text)
        self.assertIn("1个", text)


if __name__ == "__main__":
    unittest.main()

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "host"))

from desk_agent_display.preview import format_snapshot
from desk_agent_display.roster import (
    ROSTER,
    build_rows,
    cursor_meter,
    pct_from_agy,
    pct_from_omp,
    roster_snapshot,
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
                    "buckets": [
                        {"remaining_fraction": 0.5},
                        {"remaining_fraction": 0.8},
                    ]
                }
            ]
        }
    }
}


class RosterTest(unittest.TestCase):
    def test_usage_percentages_come_from_named_meters(self):
        parsed = pct_from_omp(OMP)
        self.assertEqual(parsed["codex"], 5)
        self.assertEqual(parsed["grok"], 4)
        self.assertEqual(pct_from_agy(AGY), 50)
        self.assertIsNone(pct_from_agy({}))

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
        self.assertEqual(rows[0]["pct"], 5)
        self.assertEqual(rows[1]["pct"], 50)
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
        self.assertIn("IDLE Codex codex 空闲 5%", text)
        self.assertIn("RUN GrokBuild grok 进行中 4%", text)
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


if __name__ == "__main__":
    unittest.main()

import json
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "host"))

from desk_agent_display.machine import fold_events, load_events
from desk_agent_display.snapshot import encode_snapshot
from desk_agent_display.validate import validate, whitelist
from desk_agent_display.errors import Rejected


PHRASES = (
    "进行中",
    "需关注",
    "已结束",
    "本轮结束",
    "失败",
    "已取消",
    "状态未知",
    "未连接",
    "数据过期",
    "未接入",
    "同步",
    "空闲",
    "任务",
    "用量",
    "周",
    "来源离线",
    "中继不可达",
    "鉴权失败",
    "蓝牙",
    "广播",
    "关闭",
)


class ContractTest(unittest.TestCase):
    def test_plan_example_frame_is_exact(self):
        event = json.loads((ROOT / "fixtures" / "plan_example_event.json").read_text(encoding="utf-8"))
        snapshots, results = fold_events([event], boot_id="host-demo-1")
        expected = (ROOT / "fixtures" / "plan_example_frame.json").read_text(encoding="utf-8").strip()
        self.assertEqual(results, ["applied"])
        self.assertEqual(encode_snapshot(snapshots[0]), expected)
        self.assertLessEqual(len(expected.encode("utf-8")), 1024)

    def test_header_matches_protocol_file(self):
        rules = json.loads((ROOT / "protocol" / "v1.json").read_text(encoding="utf-8"))
        header = (ROOT / "firmware" / "src" / "protocol.h").read_text(encoding="utf-8")
        mapping = {
            "kProtocolVersion": rules["version"],
            "kMaxFrameBytes": rules["max_frame_bytes"],
            "kMaxRows": rules["max_rows"],
            "kHeartbeatMs": rules["heartbeat_ms"],
            "kStaleMs": rules["stale_ms"],
            "kLongPressMs": rules["long_press_ms"],
            "kIdleDimMs": rules["idle_dim_ms"],
            "kIdleOffMs": rules["idle_off_ms"],
            "kMaxBootId": rules["max_boot_id"],
            "kMaxKey": rules["max_key"],
        }
        for name, value in mapping.items():
            self.assertRegex(header, r"constexpr uint32_t %s = %s;" % (name, value))

    def test_firmware_env_is_pinned(self):
        text = (ROOT / "firmware" / "platformio.ini").read_text(encoding="utf-8")
        self.assertIn("default_envs = T-Display-AMOLED-191-ArduinoGFX", text)
        self.assertIn("src_dir = src", text)
        self.assertNotIn("src_dir = examples/", text)
        self.assertIn("moononournation/GFX Library for Arduino @ 1.6.9", text)
        self.assertIn("55.03.311", text)
        self.assertIn("ARDUINO_USB_CDC_ON_BOOT=1", text)
        self.assertNotIn("upload_port", text)
        board = json.loads((ROOT / "firmware" / "boards" / "T-Display-AMOLED.json").read_text(encoding="utf-8"))
        self.assertEqual(board["upload"]["flash_size"], "16MB")
        self.assertEqual(board["build"]["arduino"]["memory_type"], "qio_opi")
        self.assertIn("-DARDUINO_USB_MODE=1", board["build"]["extra_flags"])
        pins = (ROOT / "firmware" / "src" / "board_config.h").read_text(encoding="utf-8")
        self.assertIn("kStatusButtonGpio = 21", pins)
        self.assertIn("GPIO0", pins)
        self.assertIn("kPanelRotation = 1", pins)

    def test_glyphs_cover_fixed_words(self):
        text = (ROOT / "firmware" / "src" / "glyphs.h").read_text(encoding="utf-8")
        for phrase in PHRASES:
            for char in phrase:
                self.assertIn("0x%04X" % ord(char), text)

    def test_sources_do_not_invent_delivery_state_or_wifi(self):
        blob = []
        for folder in (ROOT / "host", ROOT / "firmware" / "src"):
            for path in folder.rglob("*"):
                if path.suffix in {".py", ".h", ".cpp"}:
                    blob.append(path.read_text(encoding="utf-8"))
        text = "\n".join(blob)
        self.assertNotIn("已交付", text)
        self.assertNotIn("待验收", text)
        for path in (ROOT / "firmware" / "src").rglob("*"):
            if path.suffix not in {".h", ".cpp"} or path.name == "wifi_link.cpp":
                continue
            self.assertNotIn("WiFi.h", path.read_text(encoding="utf-8"))
        wifi = (ROOT / "firmware" / "src" / "wifi_link.cpp").read_text(encoding="utf-8")
        self.assertIn("WiFi.h", wifi)
        self.assertNotIn("setInsecure", wifi)
        serial = (ROOT / "host" / "desk_agent_display" / "serial_link.py").read_text(encoding="utf-8")
        self.assertNotIn("list_ports", serial)

    def test_limits_and_wire_state_name(self):
        snapshots, _ = fold_events(load_events(ROOT / "fixtures" / "two_sessions.jsonl"), boot_id="host-demo-1")
        self.assertEqual(snapshots[2]["rows"][1]["state"], "ended")
        long_session = "S" * 16
        long_turn = "T" * 16
        event = {
            "v": 1,
            "event_id": "e-long",
            "agent": "claude",
            "session_id": long_session,
            "turn_id": long_turn,
            "event": "started",
            "ts": "2026-12-18T01:00:00Z",
            "project_alias": "DEMO",
        }
        validate(whitelist(event))
        key = "claude:%s:%s" % (long_session, long_turn)
        self.assertEqual(len(key), 40)
        event["session_id"] = "S" * 17
        with self.assertRaises(Rejected):
            validate(whitelist(event))
        event["session_id"] = "s1"
        event["v"] = True
        with self.assertRaises(Rejected):
            validate(whitelist(event))
        event["v"] = 1
        event["project_alias"] = "/tmp/DEMO"
        with self.assertRaises(Rejected):
            validate(whitelist(event))
        event["project_alias"] = "DEMO"
        event["agent"] = "codex"
        with self.assertRaises(Rejected):
            validate(whitelist(event))


if __name__ == "__main__":
    unittest.main()

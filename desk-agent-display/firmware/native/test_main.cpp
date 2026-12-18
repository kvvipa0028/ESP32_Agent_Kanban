#include "line_split.h"
#include "link_engine.h"
#include "relay_decode.h"
#include "relay_session.h"
#include "wifi_setup.h"

#include <stdio.h>
#include <string.h>

static int g_checks = 0;
static int g_failed = 0;

#define CHECK(cond)                                                                 \
  do {                                                                              \
    ++g_checks;                                                                     \
    if (!(cond)) {                                                                  \
      fprintf(stderr, "FAIL %s:%d %s\n", __FILE__, __LINE__, #cond);              \
      ++g_failed;                                                                   \
    }                                                                               \
  } while (0)

static PushResult push_str(LinkEngine* engine, const char* text, uint32_t now) {
  PushResult last;
  last.accepted = false;
  last.seq = 0;
  for (const char* cursor = text; *cursor != '\0'; ++cursor) {
    PushResult item = engine->push(static_cast<unsigned char>(*cursor), now);
    if (item.accepted) last = item;
  }
  return last;
}

static int frame_one(char* dst, size_t cap, const char* boot, unsigned seq, const char* key,
                     const char* agent, const char* label, const char* state, int running,
                     int attention, int ended) {
  return snprintf(dst, cap,
                  "{\"v\":1,\"boot_id\":\"%s\",\"seq\":%u,\"counts\":{\"running\":%d,"
                  "\"attention\":%d,\"ended\":%d},\"rows\":[{\"key\":\"%s\",\"agent\":\"%s\","
                  "\"label\":\"%s\",\"state\":\"%s\"}]}\n",
                  boot, seq, running, attention, ended, key, agent, label, state);
}

static void test_initial_and_plan_file(const char* frame_path) {
  LinkEngine engine;
  View initial = engine.view(0);
  CHECK(strcmp(initial.sync_zh, "未连接") == 0);
  CHECK(initial.row_count == 0);
  CHECK(initial.connected == false);
  CHECK(strcmp(initial.codex_zh, "未接入") == 0);
  CHECK(strcmp(state_label(RowState::Ended), "本轮结束") == 0);
  CHECK(strcmp(state_label(RowState::Ended), "已交付") != 0);
  CHECK(strstr(state_label(RowState::Ended), "待验收") == nullptr);
  CHECK(strcmp(state_label(RowState::Failed), "失败") == 0);
  CHECK(strcmp(state_label(RowState::Cancelled), "已取消") == 0);
  CHECK(strcmp(state_label(RowState::Unknown), "状态未知") == 0);

  FILE* file = fopen(frame_path, "rb");
  CHECK(file != nullptr);
  if (file == nullptr) return;
  char data[2048];
  size_t n = fread(data, 1, sizeof data - 2, file);
  fclose(file);
  CHECK(n > 0);
  while (n > 0 && (data[n - 1] == '\n' || data[n - 1] == '\r')) --n;
  data[n++] = '\n';
  data[n] = '\0';
  PushResult accepted;
  accepted.accepted = false;
  accepted.seq = 0;
  for (size_t i = 0; i < n; ++i) {
    PushResult item = engine.push(static_cast<unsigned char>(data[i]), 1000);
    CHECK(i + 1 < n ? item.accepted == false : item.accepted == true);
    if (item.accepted) accepted = item;
  }
  CHECK(accepted.accepted);
  CHECK(accepted.seq == 1);
  char ack[24];
  CHECK(format_ack(ack, sizeof ack, accepted.seq) > 0);
  CHECK(strcmp(ack, "ACK 1\n") == 0);
  View live = engine.view(1000);
  CHECK(live.connected);
  CHECK(strcmp(live.sync_zh, "同步") == 0);
  CHECK(live.running == 1);
  CHECK(live.row_count == 1);
  CHECK(strcmp(live.rows[0].tag, "RUN") == 0);
  CHECK(strcmp(live.rows[0].label, "DEMO") == 0);
  CHECK(strcmp(live.rows[0].state_zh, "进行中") == 0);
  CHECK(live.brightness == kBrightnessNormal);
}

static void test_stop_is_round_end(void) {
  LinkEngine engine;
  char frame[512];
  CHECK(frame_one(frame, sizeof frame, "boot-a", 1, "claude:s1:t1", "claude", "DEMO", "ended",
                  0, 0, 1) > 0);
  PushResult result = push_str(&engine, frame, 50);
  CHECK(result.accepted);
  View live = engine.view(50);
  CHECK(strcmp(live.rows[0].state_zh, "本轮结束") == 0);
  CHECK(strcmp(live.rows[0].tag, "END") == 0);
  CHECK(live.ended == 1);
  CHECK(live.rows[0].alert == false);
  CHECK(strcmp(live.rows[0].state_zh, "已交付") != 0);
}

static void test_reject_keeps_previous_and_stale(void) {
  LinkEngine engine;
  char frame[512];
  CHECK(frame_one(frame, sizeof frame, "boot-a", 2, "grok:s1:t1", "grok", "DEMO", "failed", 0,
                  1, 0) > 0);
  CHECK(push_str(&engine, frame, 1000).accepted);
  CHECK(push_str(&engine, "{\"v\":1}\n", 2000).accepted == false);
  CHECK(push_str(&engine, "\n", 2000).accepted == false);
  CHECK(push_str(&engine, "{\"note\":1}\n", 3000).accepted == false);
  char old[512];
  CHECK(frame_one(old, sizeof old, "boot-a", 1, "grok:s1:t1", "grok", "OLD", "failed", 0, 1,
                  0) > 0);
  CHECK(push_str(&engine, old, 4000).accepted == false);
  View still = engine.view(6999);
  CHECK(still.connected);
  CHECK(strcmp(still.rows[0].label, "DEMO") == 0);
  CHECK(still.rows[0].alert);
  View expired = engine.view(7000);
  CHECK(expired.connected == false);
  CHECK(expired.stale);
  CHECK(expired.row_count == 0);
  CHECK(strcmp(expired.sync_zh, "数据过期") == 0);
  CHECK(strcmp(expired.sync_zh, "失败") != 0);
  CHECK(expired.brightness == kBrightnessNormal);
}

static void test_new_boot_replaces(void) {
  LinkEngine engine;
  char first[512];
  char second[512];
  CHECK(frame_one(first, sizeof first, "boot-a", 9, "claude:s1:t1", "claude", "AAA", "running",
                  1, 0, 0) > 0);
  CHECK(frame_one(second, sizeof second, "boot-b", 1, "grok:s1:t2", "grok", "BBB", "running",
                  1, 0, 0) > 0);
  CHECK(push_str(&engine, first, 10).seq == 9);
  CHECK(push_str(&engine, second, 20).accepted);
  View live = engine.view(20);
  CHECK(live.row_count == 1);
  CHECK(strcmp(live.rows[0].label, "BBB") == 0);
  CHECK(strcmp(live.rows[0].agent, "grok") == 0);
}

static void test_garbage_overflow_and_limits(void) {
  LinkEngine engine;
  CHECK(strcmp(engine.view(0).sync_zh, "未连接") == 0);
  const char* json =
      "{\"v\":1,\"boot_id\":\"pad\",\"seq\":1,\"counts\":{\"running\":0,\"attention\":0,"
      "\"ended\":0},\"rows\":[]}";
  size_t json_len = strlen(json);
  char padded[1300];
  CHECK(json_len < 1024);
  size_t pad = 1024 - json_len;
  memset(padded, ' ', pad);
  memcpy(padded + pad, json, json_len);
  padded[1024] = '\n';
  padded[1025] = '\0';
  CHECK(push_str(&engine, padded, 100).accepted);
  CHECK(engine.view(100).connected);
  CHECK(strcmp(engine.view(100).sync_zh, "同步") == 0);

  char too_long[1400];
  memset(too_long, 'x', 1025);
  too_long[1025] = '\n';
  too_long[1026] = '\0';
  CHECK(push_str(&engine, too_long, 200).accepted == false);
  CHECK(engine.view(200).connected);

  CHECK(push_str(&engine, "{{{\n", 300).accepted == false);
  char next[512];
  CHECK(frame_one(next, sizeof next, "pad", 2, "claude:s1:t1", "claude", "DEMO", "cancelled",
                  0, 1, 0) > 0);
  char with_cr[540];
  size_t next_len = strlen(next);
  CHECK(next[next_len - 1] == '\n');
  memcpy(with_cr, next, next_len - 1);
  with_cr[next_len - 1] = '\r';
  with_cr[next_len] = '\n';
  with_cr[next_len + 1] = '\0';
  PushResult result = push_str(&engine, with_cr, 400);
  CHECK(result.accepted);
  CHECK(result.seq == 2);
  View live = engine.view(400);
  CHECK(strcmp(live.rows[0].state_zh, "已取消") == 0);

  const char* four =
      "{\"v\":1,\"boot_id\":\"pad\",\"seq\":3,\"counts\":{\"running\":4,\"attention\":0,"
      "\"ended\":0},\"rows\":["
      "{\"key\":\"a\",\"agent\":\"claude\",\"label\":\"A\",\"state\":\"running\"},"
      "{\"key\":\"b\",\"agent\":\"claude\",\"label\":\"B\",\"state\":\"running\"},"
      "{\"key\":\"c\",\"agent\":\"claude\",\"label\":\"C\",\"state\":\"running\"},"
      "{\"key\":\"d\",\"agent\":\"claude\",\"label\":\"D\",\"state\":\"running\"},"
      "{\"key\":\"e\",\"agent\":\"claude\",\"label\":\"E\",\"state\":\"running\"},"
      "{\"key\":\"f\",\"agent\":\"claude\",\"label\":\"F\",\"state\":\"running\"},"
      "{\"key\":\"g\",\"agent\":\"claude\",\"label\":\"G\",\"state\":\"running\"},"
      "{\"key\":\"h\",\"agent\":\"claude\",\"label\":\"H\",\"state\":\"running\"}]}\n";
  CHECK(push_str(&engine, four, 500).accepted == false);
  CHECK(strcmp(engine.view(500).rows[0].label, "DEMO") == 0);

  char key[41];
  memset(key, 'a', 40);
  key[40] = '\0';
  char wide[700];
  CHECK(frame_one(wide, sizeof wide, "pad", 4, key, "claude", "DEMO", "unknown", 0, 1, 0) > 0);
  CHECK(push_str(&engine, wide, 600).accepted);
  CHECK(strcmp(engine.view(600).rows[0].state_zh, "状态未知") == 0);
  CHECK(engine.view(600).rows[0].alert);

  char too_key[80];
  memset(too_key, 'b', 41);
  too_key[41] = '\0';
  char wide_bad[700];
  CHECK(frame_one(wide_bad, sizeof wide_bad, "pad", 5, too_key, "claude", "DEMO", "unknown", 0,
                  1, 0) > 0);
  CHECK(push_str(&engine, wide_bad, 700).accepted == false);
  CHECK(engine.view(700).rows[0].state == RowState::Unknown);
}

static void test_button_dismiss_and_idle(void) {
  LinkEngine engine;
  const char* two =
      "{\"v\": 1, \"boot_id\": \"boot-a\", \"seq\": 1, \"counts\": {\"running\": 2, "
      "\"attention\": 0, \"ended\": 0}, \"rows\": ["
      "{\"key\": \"claude:s1:t1\", \"agent\": \"claude\", \"label\": \"ONE\", "
      "\"state\": \"running\"},"
      "{\"key\": \"grok:s1:t1\", \"agent\": \"grok\", \"label\": \"TWO\", "
      "\"state\": \"running\"}]}\n";
  CHECK(push_str(&engine, two, 0).accepted);
  CHECK(engine.view(0).rows[0].selected);
  CHECK(engine.view(0).rows[1].selected == false);
  engine.button(true, 0);
  engine.button(false, 200);
  CHECK(engine.view(200).rows[1].selected);
  engine.button(true, 300);
  engine.button(false, 400);
  CHECK(engine.view(400).rows[0].selected);

  char failed[512];
  CHECK(frame_one(failed, sizeof failed, "boot-a", 2, "grok:s1:t1", "grok", "DEMO", "failed",
                  0, 1, 0) > 0);
  CHECK(push_str(&engine, failed, 1000).accepted);
  CHECK(engine.view(1000).rows[0].alert);
  engine.button(true, 1000);
  engine.button(true, 1599);
  CHECK(engine.view(1599).rows[0].alert);
  engine.button(true, 1600);
  CHECK(engine.view(1600).rows[0].alert == false);
  engine.button(false, 1700);
  CHECK(engine.view(1700).rows[0].alert == false);

  char again[512];
  CHECK(frame_one(again, sizeof again, "boot-a", 3, "grok:s1:t1", "grok", "DEMO", "failed", 0,
                  1, 0) > 0);
  CHECK(push_str(&engine, again, 1800).accepted);
  CHECK(engine.view(1800).rows[0].alert == false);

  char changed[512];
  CHECK(frame_one(changed, sizeof changed, "boot-a", 4, "grok:s1:t1", "grok", "DEMO",
                  "cancelled", 0, 1, 0) > 0);
  CHECK(push_str(&engine, changed, 2000).accepted);
  CHECK(engine.view(2000).rows[0].alert);
  CHECK(strcmp(engine.view(2000).rows[0].state_zh, "已取消") == 0);

  LinkEngine idle;
  char running[512];
  char running_keep[512];
  char running_late[512];
  CHECK(frame_one(running, sizeof running, "boot-a", 1, "claude:s1:t1", "claude", "DEMO",
                  "running", 1, 0, 0) > 0);
  CHECK(frame_one(running_keep, sizeof running_keep, "boot-a", 2, "claude:s1:t1", "claude",
                  "DEMO", "running", 1, 0, 0) > 0);
  CHECK(frame_one(running_late, sizeof running_late, "boot-a", 3, "claude:s1:t1", "claude",
                  "DEMO", "running", 1, 0, 0) > 0);
  CHECK(push_str(&idle, running, 0).accepted);
  CHECK(push_str(&idle, running_keep, 59000).accepted);
  CHECK(idle.view(59999).connected);
  CHECK(idle.view(59999).brightness == kBrightnessNormal);
  CHECK(idle.view(60000).brightness == kBrightnessNormal);
  CHECK(idle.view(60000).connected);
  CHECK(push_str(&idle, running_late, 294500).accepted);
  CHECK(idle.view(300000).brightness == kBrightnessNormal);
  CHECK(idle.view(300000).connected);

  LinkEngine fault;
  char failed_keep[512];
  CHECK(frame_one(failed_keep, sizeof failed_keep, "boot-a", 3, "grok:s1:t1", "grok", "DEMO",
                  "failed", 0, 1, 0) > 0);
  CHECK(push_str(&fault, failed, 0).accepted);
  CHECK(push_str(&fault, failed_keep, 294500).accepted);
  CHECK(fault.view(300000).connected);
  CHECK(fault.view(300000).rows[0].alert);
  CHECK(fault.view(300000).brightness == kBrightnessNormal);
}

static void test_roster_pct_and_idle(void) {
  const char* frame =
      "{\"v\":1,\"boot_id\":\"host-look-1\",\"seq\":1,\"counts\":{\"running\":1,\"attention\":0,"
      "\"ended\":0},\"rows\":["
      "{\"key\":\"codex:local:board\",\"agent\":\"codex\",\"label\":\"Codex\",\"state\":\"idle\",\"pct\":5},"
      "{\"key\":\"agy:local:board\",\"agent\":\"agy\",\"label\":\"Antigravity\",\"state\":\"idle\",\"pct\":50},"
      "{\"key\":\"zcode:local:board\",\"agent\":\"zcode\",\"label\":\"Zcode\",\"state\":\"idle\",\"meter\":\"PLAN\"},"
      "{\"key\":\"cursor:local:board\",\"agent\":\"cursor\",\"label\":\"Cursor\",\"state\":\"absent\",\"meter\":\"ULTRA\"},"
      "{\"key\":\"grok:local:board\",\"agent\":\"grok\",\"label\":\"GrokBuild\",\"state\":\"running\",\"pct\":4},"
      "{\"key\":\"omp:local:board\",\"agent\":\"omp\",\"label\":\"OMP\",\"state\":\"idle\"},"
      "{\"key\":\"claude:local:board\",\"agent\":\"claude\",\"label\":\"ClaudeCode\",\"state\":\"idle\"}"
      "]}\n";
  LinkEngine engine;
  CHECK(push_str(&engine, frame, 10).accepted);
  View live = engine.view(10);
  CHECK(live.row_count == 7);
  CHECK(live.rows[0].pct == 5);
  CHECK(live.rows[0].week == 255);
  CHECK(strcmp(live.rows[0].state_zh, "空闲") == 0);
  CHECK(live.rows[2].pct == 255);
  CHECK(strcmp(live.rows[2].meter, "PLAN") == 0);
  CHECK(strcmp(live.rows[3].meter, "ULTRA") == 0);
  CHECK(live.rows[5].meter[0] == '\0');
  CHECK(live.rows[6].pct == 255);
  CHECK(live.page == 0);
  CHECK(live.page_count == 1);
  CHECK(engine.view(8010).page == 0);
  engine.button(true, 2000);
  engine.button(false, 2200);
  CHECK(engine.view(8010).page == 0);
  CHECK(strcmp(live.rows[3].state_zh, "未接入") == 0);
  CHECK(strcmp(live.rows[4].state_zh, "进行中") == 0);
  CHECK(live.rows[4].pct == 4);
  CHECK(live.rows[0].active == 0);
  CHECK(live.rows[0].done[0] == '\0');

  const char* counted =
      "{\"v\":1,\"boot_id\":\"host-look-1\",\"seq\":2,\"counts\":{\"running\":1,\"attention\":0,"
      "\"ended\":0},\"rows\":["
      "{\"key\":\"cursor:local:board\",\"agent\":\"cursor\",\"label\":\"Cursor\",\"state\":\"running\","
      "\"n\":2,\"done\":\"ESP32\"}"
      "]}\n";
  CHECK(push_str(&engine, counted, 20).accepted);
  View tasks = engine.view(20);
  CHECK(tasks.row_count == 1);
  CHECK(tasks.rows[0].active == 2);
  CHECK(strcmp(tasks.rows[0].done, "ESP32") == 0);
}

static void apply_relay(LinkEngine* engine, RelaySession* session, const RelayPoll& poll,
                        uint32_t now) {
  RelayAction action = session->on_poll(poll, now);
  if (action.cue == RelayCue::Feed && poll.snapshot != nullptr) {
    bool accepted = engine->accept_relay_frame(poll.snapshot, poll.snapshot_len, now);
    session->note_feed(accepted, now);
  } else if (action.cue == RelayCue::Hold && action.hold_zh != nullptr) {
    engine->hold_link(action.hold_zh, now);
  }
  RelayAction later = session->tick(now);
  if (later.cue == RelayCue::Hold && later.hold_zh != nullptr) {
    engine->hold_link(later.hold_zh, now);
  }
}

static void test_repeat_poll_does_not_replay_alert(void) {
  LinkEngine engine;
  const char* failed =
      "{\"v\":1,\"boot_id\":\"boot-a\",\"seq\":1,\"counts\":{\"running\":0,\"attention\":1,"
      "\"ended\":0},\"rows\":[{\"key\":\"grok:s1:t1\",\"agent\":\"grok\",\"label\":\"DEMO\","
      "\"state\":\"failed\"}]}";
  CHECK(engine.accept_relay_frame(failed, strlen(failed), 1000));
  CHECK(engine.view(1000).rows[0].alert);
  engine.button(true, 1000);
  engine.button(true, 1600);
  engine.button(false, 1700);
  CHECK(engine.view(1700).rows[0].alert == false);
  CHECK(engine.accept_relay_frame(failed, strlen(failed), 5000));
  View kept = engine.view(7000);
  CHECK(kept.connected);
  CHECK(kept.rows[0].alert == false);
  CHECK(strcmp(kept.sync_zh, "同步") == 0);
  CHECK(engine.view(11000).connected == false);
  CHECK(strcmp(engine.view(11000).sync_zh, "数据过期") == 0);

  const char* again =
      "{\"v\":1,\"boot_id\":\"boot-a\",\"seq\":2,\"counts\":{\"running\":0,\"attention\":1,"
      "\"ended\":0},\"rows\":[{\"key\":\"grok:s1:t1\",\"agent\":\"grok\",\"label\":\"DEMO\","
      "\"state\":\"failed\"}]}";
  CHECK(engine.accept_relay_frame(again, strlen(again), 12000));
  CHECK(engine.view(12000).rows[0].alert == false);
}

static void test_relay_offline_labels(void) {
  LinkEngine engine;
  RelaySession session;
  session.arm(0);
  RelayAction waiting = session.tick(0);
  CHECK(waiting.cue == RelayCue::Keep);
  CHECK(strcmp(engine.view(0).sync_zh, "未连接") == 0);
  RelayAction down = session.tick(6000);
  CHECK(down.cue == RelayCue::Hold);
  CHECK(strcmp(down.hold_zh, "中继不可达") == 0);

  const char* live =
      "{\"v\":1,\"boot_id\":\"boot-a\",\"seq\":1,\"counts\":{\"running\":1,\"attention\":0,"
      "\"ended\":0},\"rows\":[{\"key\":\"claude:s1:t1\",\"agent\":\"claude\",\"label\":\"DEMO\","
      "\"state\":\"running\"}]}";
  RelayPoll fresh;
  fresh.kind = RelayKind::Fresh;
  fresh.snapshot = live;
  fresh.snapshot_len = strlen(live);
  apply_relay(&engine, &session, fresh, 1000);
  CHECK(strcmp(engine.view(1000).rows[0].state_zh, "进行中") == 0);
  CHECK(strcmp(engine.view(1000).sync_zh, "同步") == 0);

  RelayPoll stale;
  stale.kind = RelayKind::Stale;
  stale.snapshot = nullptr;
  stale.snapshot_len = 0;
  apply_relay(&engine, &session, stale, 2000);
  CHECK(engine.view(2000).row_count == 0);
  CHECK(strcmp(engine.view(2000).sync_zh, "来源离线") == 0);
  CHECK(strcmp(session.tick(7000).hold_zh, "来源离线") == 0);
  CHECK(strcmp(session.tick(8000).hold_zh, "中继不可达") == 0);

  RelayPoll denied;
  denied.kind = RelayKind::Unauthorized;
  denied.snapshot = live;
  denied.snapshot_len = strlen(live);
  apply_relay(&engine, &session, denied, 9000);
  CHECK(engine.view(9000).row_count == 0);
  CHECK(strcmp(engine.view(9000).sync_zh, "鉴权失败") == 0);
  CHECK(strcmp(session.tick(20000).hold_zh, "鉴权失败") == 0);

  const char* ended =
      "{\"v\":1,\"boot_id\":\"boot-a\",\"seq\":2,\"counts\":{\"running\":0,\"attention\":0,"
      "\"ended\":1},\"rows\":[{\"key\":\"claude:s1:t1\",\"agent\":\"claude\",\"label\":\"DEMO\","
      "\"state\":\"ended\"}]}";
  RelayPoll restored;
  restored.kind = RelayKind::Fresh;
  restored.snapshot = ended;
  restored.snapshot_len = strlen(ended);
  apply_relay(&engine, &session, restored, 21000);
  CHECK(strcmp(engine.view(21000).rows[0].state_zh, "本轮结束") == 0);
  CHECK(engine.view(21000).row_count == 1);
}

static void test_decode_and_setup(void) {
  const char* body =
      "{\"state\":\"fresh\",\"age_ms\":0,\"snapshot\":{\"v\":1,\"boot_id\":\"host-demo-1\",\"seq\":1,"
      "\"counts\":{\"running\":1,\"attention\":0,\"ended\":0},\"rows\":[{\"key\":\"claude:s1:t1\","
      "\"agent\":\"claude\",\"label\":\"DEMO\",\"state\":\"running\"}]}}";
  char snap[1025];
  RelayPoll poll;
  CHECK(decode_relay_http(200, body, strlen(body), snap, sizeof snap, &poll));
  CHECK(poll.kind == RelayKind::Fresh);
  LinkEngine engine;
  CHECK(engine.accept_relay_frame(poll.snapshot, poll.snapshot_len, 10));
  CHECK(strcmp(engine.view(10).rows[0].label, "DEMO") == 0);

  CHECK(decode_relay_http(401, body, strlen(body), snap, sizeof snap, &poll));
  CHECK(poll.kind == RelayKind::Unauthorized);
  CHECK(poll.snapshot == nullptr);
  const char* waiting = "{\"state\":\"waiting\",\"age_ms\":null,\"snapshot\":null}";
  CHECK(decode_relay_http(200, waiting, strlen(waiting), snap, sizeof snap, &poll));
  CHECK(poll.kind == RelayKind::Waiting);
  const char* extra =
      "{\"state\":\"stale\",\"age_ms\":15,\"snapshot\":null,\"note\":1}";
  CHECK(decode_relay_http(200, extra, strlen(extra), snap, sizeof snap, &poll));
  CHECK(poll.kind == RelayKind::BadPayload);
  CHECK(decode_relay_http(200, waiting, 3000, snap, sizeof snap, &poll));
  CHECK(poll.kind == RelayKind::TooLarge);

  LineSplit lines;
  const char* cfg = "WCFG show\n";
  LineKind kind = LineKind::Pending;
  for (const char* p = cfg; *p != '\0'; ++p) kind = lines.feed(static_cast<unsigned char>(*p));
  CHECK(kind == LineKind::Config);
  CHECK(strcmp(lines.data(), "WCFG show") == 0);
  lines.reset();
  for (int i = 0; i < 1025; ++i) kind = lines.feed('x');
  kind = lines.feed('\n');
  CHECK(kind == LineKind::Overflow);

  WifiSetup setup;
  CHECK(setup.wifi_runtime() == false);
  CHECK(strcmp(setup.handle("WCFG ssid CafeWiFi").reply, "WOK ssid") == 0);
  CHECK(strcmp(setup.handle("WCFG pass SuperSecretPassw0rd").reply, "WOK pass") == 0);
  CHECK(strcmp(setup.handle("WCFG url http://desk-relay.example/v1/snapshot").reply, "WERR url") ==
        0);
  CHECK(strcmp(setup.handle("WCFG url https://user:pw@desk-relay.example/v1/snapshot").reply,
               "WERR url") == 0);
  CHECK(strcmp(setup.handle("WCFG url https://desk-relay.example/v1/snapshot").reply, "WOK url") ==
        0);
  CHECK(strcmp(setup.handle("WCFG token read-token-zzzz-0001").reply, "WOK token") == 0);
  CHECK(strcmp(setup.handle("WCFG mode wifi").reply, "WERR need") == 0);
  CHECK(strcmp(setup.handle("WCFG ca-begin").reply, "WOK ca-begin") == 0);
  CHECK(setup.capturing());
  setup.handle("-----BEGIN CERTIFICATE-----");
  setup.handle("MIIB");
  CHECK(strcmp(setup.handle("-----END CERTIFICATE-----").reply, "WOK ca-line") == 0);
  CHECK(strcmp(setup.handle("WCFG ca-end").reply, "WOK ca") == 0);
  CHECK(strcmp(setup.handle("WCFG mode wifi").reply, "WOK mode wifi") == 0);
  CHECK(setup.wifi_runtime());
  SetupResult shown = setup.handle("WCFG show");
  CHECK(strstr(shown.reply, "SuperSecretPassw0rd") == nullptr);
  CHECK(strstr(shown.reply, "read-token-zzzz-0001") == nullptr);
  CHECK(strstr(shown.reply, "mode=wifi") != nullptr);
  WifiSecrets stored = setup.secrets();
  WifiSetup booted;
  booted.load_stored(stored);
  CHECK(booted.wifi_runtime() == false);
  CHECK(strcmp(booted.handle("WCFG mode usb").reply, "WOK mode usb") == 0);
  CHECK(booted.wifi_runtime() == false);
}

int main(int argc, char** argv) {
  const char* frame_path = argc > 1 ? argv[1] : "fixtures/plan_example_frame.json";
  test_initial_and_plan_file(frame_path);
  test_stop_is_round_end();
  test_reject_keeps_previous_and_stale();
  test_new_boot_replaces();
  test_garbage_overflow_and_limits();
  test_button_dismiss_and_idle();
  test_roster_pct_and_idle();
  test_repeat_poll_does_not_replay_alert();
  test_relay_offline_labels();
  test_decode_and_setup();
  printf("native checks %d failed %d\n", g_checks, g_failed);
  return g_failed == 0 ? 0 : 1;
}

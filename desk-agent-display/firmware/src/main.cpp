#include <Arduino.h>
#include <Arduino_GFX_Library.h>

#include <string.h>

#include "board_config.h"
#include "line_split.h"
#include "link_engine.h"
#include "render.h"

static LinkEngine engine;
static WifiSetup wifi_setup;
static RelaySession session;
static LineSplit lines;
static bool display_ok = false;
static bool wifi_on = false;
static uint8_t applied_brightness = 0xFF;
static PanelLink shown_link{};
static bool shown_ready = false;

static PanelLink read_link() {
  PanelLink link{};
  link.wifi = wifi_link_face(link.ssid, sizeof link.ssid);
  link.ble = ble_link_face();
  return link;
}

static bool link_changed(const PanelLink& link) {
  bool changed = !shown_ready || shown_link.wifi != link.wifi || shown_link.ble != link.ble ||
                 strcmp(shown_link.ssid, link.ssid) != 0;
  shown_link = link;
  shown_ready = true;
  return changed;
}
static Arduino_DataBus* bus = nullptr;
static Arduino_RM67162* panel = nullptr;

static void push_frame(const char* data, size_t length, uint32_t now) {
  for (size_t i = 0; i < length; ++i) engine.push(static_cast<uint8_t>(data[i]), now);
  PushResult pushed = engine.push('\n', now);
#if DAD_LINK_ACK
  if (pushed.accepted) {
    char ack[24];
    if (format_ack(ack, sizeof ack, pushed.seq) > 0) Serial.print(ack);
  }
#else
  (void)pushed;
#endif
}

static void push_overflow(uint32_t now) {
  for (int i = 0; i < 1025; ++i) engine.push('x', now);
  engine.push('\n', now);
}

static void handle_config(const char* line) {
  static WifiSecrets saved;
  wifi_link_lock();
  SetupResult result = wifi_setup.handle(line);
  saved = wifi_setup.secrets();
  bool persist = result.persist;
  wifi_link_unlock();
  if (persist && !wifi_nvs_save(&saved)) {
    Serial.println("WERR save");
    return;
  }
  Serial.println(result.reply);
}

static void apply_wifi(uint32_t now) {
  wifi_link_lock();
  bool want = wifi_setup.wifi_runtime();
  wifi_link_unlock();
  if (want != wifi_on) {
    engine.blank_link();
    if (want) session.arm(now);
    else session.disarm();
    wifi_on = want;
  }
  if (!wifi_on) return;
  RelayPoll poll;
  char snap[1025];
  if (wifi_link_take(&poll, snap, sizeof snap)) {
    RelayAction action = session.on_poll(poll, now);
    if (action.cue == RelayCue::Feed && poll.snapshot != nullptr) {
      bool accepted = engine.accept_relay_frame(poll.snapshot, poll.snapshot_len, now);
      session.note_feed(accepted, now);
    } else if (action.cue == RelayCue::Hold && action.hold_zh != nullptr) {
      engine.hold_link(action.hold_zh, now);
    }
  }
  RelayAction later = session.tick(now);
  if (later.cue == RelayCue::Hold && later.hold_zh != nullptr) {
    engine.hold_link(later.hold_zh, now);
  }
}

void setup() {
  wifi_link_boot();
  pinMode(kPanelPowerPin, OUTPUT);
  digitalWrite(kPanelPowerPin, HIGH);
  delay(10);

  bus = new Arduino_ESP32QSPI(kPanelCs, kPanelSck, kPanelD0, kPanelD1, kPanelD2, kPanelD3);
  panel = new Arduino_RM67162(bus, kPanelRst, kPanelRotation);
  if (bus != nullptr && panel != nullptr && panel->begin()) {
    panel->setRotation(kPanelRotation);
    panel->setTextWrap(false);
    display_ok = true;
    panel->setBrightness(kBrightnessNormal);
    applied_brightness = kBrightnessNormal;
  }

  Serial.begin(115200);
  Serial.setTimeout(0);
  Serial.println("DAD/1 board=T-Display-AMOLED-191");

  static WifiSecrets stored;
  if (wifi_nvs_load(&stored)) wifi_setup.load_stored(stored);
  wifi_link_start(&wifi_setup);
  if (wifi_setup.configured()) handle_config("WCFG mode wifi");
  ble_prov_start(&wifi_setup);
  SetupResult shown = wifi_setup.handle("WCFG show");
  Serial.println(shown.reply);

  int button_pin = kStatusButtonGpio;
  if (button_pin >= 0) pinMode(static_cast<uint8_t>(button_pin), INPUT_PULLUP);

  uint32_t now = millis();
  engine.tick(now);
  if (display_ok) {
    PanelLink link = read_link();
    render_dashboard(panel, engine.view(now), link);
    panel->setBrightness(engine.view(now).brightness);
    link_changed(link);
    engine.take_dirty();
  }
}

void loop() {
  uint32_t now = millis();
  for (int i = 0; i < 64 && Serial.available() > 0; ++i) {
    int value = Serial.read();
    if (value < 0) break;
    LineKind kind = lines.feed(static_cast<uint8_t>(value));
    if (kind == LineKind::Pending) continue;
    bool capture = wifi_setup.capturing();
    if (capture || kind == LineKind::Config) {
      if (kind == LineKind::Overflow) handle_config("WCFG save");
      else handle_config(lines.data());
    } else if (kind == LineKind::Overflow) {
      push_overflow(now);
    } else {
      push_frame(lines.data(), lines.size(), now);
    }
    lines.reset();
  }

  int button_pin = kStatusButtonGpio;
  if (button_pin >= 0) {
    bool down = digitalRead(static_cast<uint8_t>(button_pin)) == LOW;
    engine.button(down, now);
  }

  apply_wifi(now);
  engine.tick(now);
  PanelLink link = read_link();
  bool face_dirty = link_changed(link);
  if (display_ok && (engine.take_dirty() || face_dirty)) {
    View current = engine.view(now);
    render_dashboard(panel, current, link);
    if (current.brightness != applied_brightness) {
      panel->setBrightness(current.brightness);
      applied_brightness = current.brightness;
    }
  }
}

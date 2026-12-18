#include <Arduino.h>
#include <Arduino_GFX_Library.h>

#include "board_config.h"
#include "link_engine.h"
#include "render.h"

static LinkEngine engine;
static Arduino_DataBus* bus = nullptr;
static Arduino_RM67162* panel = nullptr;
static bool display_ok = false;
static uint8_t applied_brightness = 0xFF;

void setup() {
  // 官方例程把 IO38 写成数字 1，用来打开 1.91 寸触摸版的屏电。这里直接拉高。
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

  int button_pin = kStatusButtonGpio;
  if (button_pin >= 0) {
    pinMode(static_cast<uint8_t>(button_pin), INPUT_PULLUP);
  }

  uint32_t now = millis();
  engine.tick(now);
  if (display_ok) {
    render_dashboard(panel, engine.view(now));
    panel->setBrightness(engine.view(now).brightness);
    engine.take_dirty();
  }
}

void loop() {
  uint32_t now = millis();
  for (int i = 0; i < 512 && Serial.available() > 0; ++i) {
    int value = Serial.read();
    if (value < 0) break;
    PushResult pushed = engine.push(static_cast<uint8_t>(value), now);
#if DAD_LINK_ACK
    if (pushed.accepted) {
      char ack[24];
      if (format_ack(ack, sizeof ack, pushed.seq) > 0) {
        Serial.print(ack);
      }
    }
#else
    (void)pushed;
#endif
  }

  int button_pin = kStatusButtonGpio;
  if (button_pin >= 0) {
    bool down = digitalRead(static_cast<uint8_t>(button_pin)) == LOW;
    engine.button(down, now);
  }

  engine.tick(now);
  if (display_ok && engine.take_dirty()) {
    View current = engine.view(now);
    render_dashboard(panel, current);
    if (current.brightness != applied_brightness) {
      panel->setBrightness(current.brightness);
      applied_brightness = current.brightness;
    }
  }
}

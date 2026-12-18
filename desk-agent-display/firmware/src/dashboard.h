#pragma once

#include "frame_parser.h"

constexpr uint8_t kBrightnessNormal = 255;
constexpr uint8_t kBrightnessDim = 24;
constexpr uint8_t kBrightnessOff = 0;
constexpr uint32_t kDismissSlots = 8;
constexpr uint32_t kPageMs = 8000;

struct ViewRow {
  RowState state;
  bool alert;
  bool selected;
  char tag[8];
  char label[kMaxLabel + 1];
  char agent[kMaxAgent + 1];
  char meter[9];
  char done[kMaxLabel + 1];
  const char* state_zh;
  uint8_t pct;
  uint8_t week;
  uint8_t active;
};

struct View {
  const char* sync_zh;
  const char* codex_zh;
  uint16_t running;
  uint16_t attention;
  uint16_t ended;
  uint8_t row_count;
  uint8_t brightness;
  uint8_t page;
  uint8_t page_count;
  bool connected;
  bool stale;
  ViewRow rows[kMaxRows];
};

const char* state_label(RowState state);

class Dashboard {
 public:
  Dashboard();
  void apply(const Snapshot& snapshot, uint32_t now_ms);
  bool reaffirm(const Snapshot& snapshot, uint32_t now_ms);
  void hold_link(const char* sync_zh, uint32_t now_ms);
  void blank_link();
  void tick(uint32_t now_ms);
  void button(bool down, uint32_t now_ms);
  View view(uint32_t now_ms) const;
  bool take_dirty();

 private:
  struct DismissSlot {
    char key[kMaxKey + 1];
    RowState state;
    bool used;
  };

  bool showing(uint32_t now_ms) const;
  bool stale_now(uint32_t now_ms) const;
  bool visible_alert(uint32_t now_ms) const;
  bool is_dismissed(const char* key, RowState state) const;
  uint8_t brightness_for(uint32_t now_ms) const;
  void remember(const char* key, RowState state);
  void dismiss_visible(uint32_t now_ms);
  void short_press();

  Snapshot snapshot_;
  DismissSlot dismiss_[kDismissSlots];
  uint32_t last_valid_ms_;
  uint32_t last_activity_ms_;
  uint32_t down_ms_;
  uint32_t dismiss_next_;
  uint8_t selected_;
  uint8_t painted_brightness_;
  bool has_frame_;
  bool dirty_;
  bool held_;
  bool long_fired_;
  bool have_painted_;
  bool painted_stale_;
  bool painted_connected_;
  uint8_t painted_page_;
  bool hold_;
  char hold_zh_[32];
};

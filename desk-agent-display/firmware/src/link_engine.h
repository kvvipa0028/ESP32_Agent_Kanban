#pragma once

#include "dashboard.h"

struct PushResult {
  bool accepted;
  uint32_t seq;
};

class LinkEngine {
 public:
  PushResult push(uint8_t byte, uint32_t now_ms);
  bool accept_relay_frame(const char* data, size_t length, uint32_t now_ms);
  void hold_link(const char* sync_zh, uint32_t now_ms);
  void blank_link();
  void tick(uint32_t now_ms);
  void button(bool down, uint32_t now_ms);
  View view(uint32_t now_ms) const;
  bool take_dirty();

 private:
  FrameParser parser_;
  Dashboard dashboard_;
};

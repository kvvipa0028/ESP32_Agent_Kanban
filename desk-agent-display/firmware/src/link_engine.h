#pragma once

#include "dashboard.h"

struct PushResult {
  bool accepted;
  uint32_t seq;
};

class LinkEngine {
 public:
  PushResult push(uint8_t byte, uint32_t now_ms);
  void tick(uint32_t now_ms);
  void button(bool down, uint32_t now_ms);
  View view(uint32_t now_ms) const;
  bool take_dirty();

 private:
  FrameParser parser_;
  Dashboard dashboard_;
};

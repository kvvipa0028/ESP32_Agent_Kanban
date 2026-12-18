#include "link_engine.h"

PushResult LinkEngine::push(uint8_t byte, uint32_t now_ms) {
  FeedResult fed = parser_.feed(byte);
  PushResult result;
  result.accepted = false;
  result.seq = 0;
  if (fed.status != FeedStatus::Accepted) return result;
  dashboard_.apply(fed.snapshot, now_ms);
  result.accepted = true;
  result.seq = fed.snapshot.seq;
  return result;
}

void LinkEngine::tick(uint32_t now_ms) { dashboard_.tick(now_ms); }

void LinkEngine::button(bool down, uint32_t now_ms) { dashboard_.button(down, now_ms); }

View LinkEngine::view(uint32_t now_ms) const { return dashboard_.view(now_ms); }

bool LinkEngine::take_dirty() { return dashboard_.take_dirty(); }

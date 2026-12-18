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

bool LinkEngine::accept_relay_frame(const char* data, size_t length, uint32_t now_ms) {
  // 同一条快照被 2 秒轮询重复拉到时，只续计时，不重放提醒。
  Snapshot snap;
  FramePreview preview = parser_.preview(data, length, &snap);
  if (preview == FramePreview::Newer) {
    PushResult last;
    last.accepted = false;
    last.seq = 0;
    for (size_t i = 0; i < length; ++i) last = push(static_cast<uint8_t>(data[i]), now_ms);
    last = push('\n', now_ms);
    return last.accepted;
  }
  if (preview == FramePreview::Repeat) return dashboard_.reaffirm(snap, now_ms);
  return false;
}

void LinkEngine::hold_link(const char* sync_zh, uint32_t now_ms) {
  dashboard_.hold_link(sync_zh, now_ms);
}

void LinkEngine::blank_link() { dashboard_.blank_link(); }

void LinkEngine::tick(uint32_t now_ms) { dashboard_.tick(now_ms); }

void LinkEngine::button(bool down, uint32_t now_ms) { dashboard_.button(down, now_ms); }

View LinkEngine::view(uint32_t now_ms) const { return dashboard_.view(now_ms); }

bool LinkEngine::take_dirty() { return dashboard_.take_dirty(); }

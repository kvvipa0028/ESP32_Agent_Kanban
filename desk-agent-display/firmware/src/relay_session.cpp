#include "relay_session.h"

#include "protocol.h"

namespace {

RelayAction keep_action() {
  RelayAction action;
  action.cue = RelayCue::Keep;
  action.hold_zh = nullptr;
  return action;
}

RelayAction hold_action(const char* text) {
  RelayAction action;
  action.cue = RelayCue::Hold;
  action.hold_zh = text;
  return action;
}

bool has_break(const char* data, size_t length) {
  for (size_t i = 0; i < length; ++i) {
    if (data[i] == '\n' || data[i] == '\r') return true;
  }
  return false;
}

}  // namespace

RelaySession::RelaySession()
    : armed_(false),
      ever_authed_(false),
      feed_pending_(false),
      phase_(Phase::Live),
      armed_ms_(0),
      last_authed_ms_(0) {}

void RelaySession::arm(uint32_t now_ms) {
  armed_ = true;
  armed_ms_ = now_ms;
  ever_authed_ = false;
  feed_pending_ = false;
  phase_ = Phase::Live;
  last_authed_ms_ = now_ms;
}

void RelaySession::disarm() {
  armed_ = false;
  feed_pending_ = false;
  phase_ = Phase::Live;
}

bool RelaySession::due(uint32_t now_ms) const {
  if (!armed_) return false;
  uint32_t origin = ever_authed_ ? last_authed_ms_ : armed_ms_;
  return (now_ms - origin) >= kStaleMs;
}

RelayAction RelaySession::tick(uint32_t now_ms) const {
  if (!armed_) return keep_action();
  if (phase_ == Phase::AuthFailed) return hold_action("鉴权失败");
  if (due(now_ms)) return hold_action("中继不可达");
  if (phase_ == Phase::SourceOffline) return hold_action("来源离线");
  return keep_action();
}

RelayAction RelaySession::on_poll(const RelayPoll& poll, uint32_t now_ms) {
  feed_pending_ = false;
  if (poll.kind == RelayKind::Fresh && poll.snapshot != nullptr && poll.snapshot_len > 0 &&
      poll.snapshot_len <= kMaxFrameBytes && !has_break(poll.snapshot, poll.snapshot_len)) {
    feed_pending_ = true;
    RelayAction action;
    action.cue = RelayCue::Feed;
    action.hold_zh = nullptr;
    return action;
  }
  if (poll.kind == RelayKind::Waiting || poll.kind == RelayKind::Stale) {
    phase_ = Phase::SourceOffline;
    ever_authed_ = true;
    last_authed_ms_ = now_ms;
    return hold_action("来源离线");
  }
  if (poll.kind == RelayKind::Unauthorized || poll.kind == RelayKind::Forbidden) {
    phase_ = Phase::AuthFailed;
    return hold_action("鉴权失败");
  }
  return tick(now_ms);
}

void RelaySession::note_feed(bool accepted, uint32_t now_ms) {
  if (!feed_pending_) return;
  feed_pending_ = false;
  if (!accepted) return;
  phase_ = Phase::Live;
  ever_authed_ = true;
  last_authed_ms_ = now_ms;
}

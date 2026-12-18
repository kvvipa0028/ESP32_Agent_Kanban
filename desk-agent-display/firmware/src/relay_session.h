#pragma once

#include <stddef.h>
#include <stdint.h>

enum class RelayKind : uint8_t {
  Fresh = 1,
  Waiting,
  Stale,
  Unauthorized,
  Forbidden,
  BadPayload,
  TooLarge,
  Timeout,
  Tls,
  Http
};

struct RelayPoll {
  RelayKind kind;
  const char* snapshot;
  size_t snapshot_len;
};

enum class RelayCue : uint8_t { Keep, Feed, Hold };

struct RelayAction {
  RelayCue cue;
  const char* hold_zh;
};

class RelaySession {
 public:
  RelaySession();
  void arm(uint32_t now_ms);
  void disarm();
  RelayAction on_poll(const RelayPoll& poll, uint32_t now_ms);
  void note_feed(bool accepted, uint32_t now_ms);
  RelayAction tick(uint32_t now_ms) const;

 private:
  enum class Phase : uint8_t { Live, SourceOffline, AuthFailed };

  bool due(uint32_t now_ms) const;

  bool armed_;
  bool ever_authed_;
  bool feed_pending_;
  Phase phase_;
  uint32_t armed_ms_;
  uint32_t last_authed_ms_;
};

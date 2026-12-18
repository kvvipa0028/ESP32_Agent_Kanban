#pragma once

#include "protocol.h"

#include <stddef.h>
#include <stdint.h>

enum class RowState : uint8_t {
  Running = 1,
  Ended = 2,
  Failed = 3,
  Cancelled = 4,
  Unknown = 5,
  Idle = 6,
  Absent = 7
};

constexpr uint8_t kPctAbsent = 255;
constexpr uint8_t kMaxMeter = 8;

struct Row {
  char key[kMaxKey + 1];
  char agent[kMaxAgent + 1];
  char label[kMaxLabel + 1];
  char meter[kMaxMeter + 1];
  char done[kMaxLabel + 1];
  RowState state;
  uint8_t pct;
  uint8_t week;
  uint8_t active;
};

struct Snapshot {
  uint32_t seq;
  uint16_t running;
  uint16_t attention;
  uint16_t ended;
  char boot_id[kMaxBootId + 1];
  uint8_t row_count;
  Row rows[kMaxRows];
};

enum class FeedStatus : uint8_t { NeedMore, Rejected, Accepted };

struct FeedResult {
  FeedStatus status;
  Snapshot snapshot;
};

enum class FramePreview : uint8_t { Bad, Older, Repeat, Newer };

class FrameParser {
 public:
  FrameParser();
  FeedResult feed(uint8_t byte);
  FramePreview preview(const char* data, size_t length, Snapshot* out) const;
  uint32_t accepted_count() const;
  uint32_t last_seq() const;

 private:
  bool accept_seq(const Snapshot& snapshot);

  char buf_[kMaxFrameBytes];
  size_t len_;
  bool overflow_;
  bool has_boot_;
  char boot_id_[kMaxBootId + 1];
  uint32_t last_seq_;
  uint32_t accepted_count_;
};

int format_ack(char* dst, size_t cap, uint32_t seq);

#pragma once

#include <stddef.h>
#include <stdint.h>

constexpr uint32_t kProtocolVersion = 1;
constexpr uint32_t kMaxFrameBytes = 1024;
constexpr uint32_t kMaxRows = 7;
constexpr uint32_t kHeartbeatMs = 2000;
constexpr uint32_t kStaleMs = 6000;
constexpr uint32_t kLongPressMs = 600;
constexpr uint32_t kIdleDimMs = 60000;
constexpr uint32_t kIdleOffMs = 300000;
constexpr uint32_t kMaxBootId = 31;
constexpr uint32_t kMaxKey = 40;
constexpr uint32_t kMaxAgent = 12;
constexpr uint32_t kMaxLabel = 16;

static_assert(kMaxFrameBytes == 1024, "frame limit");
static_assert(kMaxRows == 7, "row limit");
static_assert(kStaleMs == 6000, "stale window");

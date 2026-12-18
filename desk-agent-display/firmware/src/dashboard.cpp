#include "dashboard.h"

#include <string.h>

namespace {

void copy_str(char* dst, size_t cap, const char* src) {
  size_t i = 0;
  if (cap == 0) return;
  if (src != nullptr) {
    while (src[i] != '\0' && i + 1 < cap) {
      dst[i] = src[i];
      ++i;
    }
  }
  dst[i] = '\0';
}

bool attention_state(RowState state) {
  return state == RowState::Failed || state == RowState::Cancelled ||
         state == RowState::Unknown;
}

const char* state_tag(RowState state) {
  switch (state) {
    case RowState::Running:
      return "RUN";
    case RowState::Ended:
      return "END";
    case RowState::Failed:
      return "FAIL";
    case RowState::Cancelled:
      return "CANCEL";
    case RowState::Unknown:
      return "UNK";
    case RowState::Idle:
      return "IDLE";
    case RowState::Absent:
      return "N/A";
  }
  return "?";
}

bool same_content(const Snapshot& left, const Snapshot& right) {
  if (strcmp(left.boot_id, right.boot_id) != 0) return false;
  if (left.running != right.running || left.attention != right.attention ||
      left.ended != right.ended || left.row_count != right.row_count) {
    return false;
  }
  for (uint8_t i = 0; i < left.row_count; ++i) {
    if (left.rows[i].state != right.rows[i].state) return false;
    if (strcmp(left.rows[i].key, right.rows[i].key) != 0) return false;
    if (strcmp(left.rows[i].agent, right.rows[i].agent) != 0) return false;
    if (strcmp(left.rows[i].label, right.rows[i].label) != 0) return false;
    if (strcmp(left.rows[i].meter, right.rows[i].meter) != 0) return false;
    if (strcmp(left.rows[i].done, right.rows[i].done) != 0) return false;
    if (left.rows[i].pct != right.rows[i].pct) return false;
    if (left.rows[i].week != right.rows[i].week) return false;
    if (left.rows[i].active != right.rows[i].active) return false;
  }
  return true;
}

}  // namespace

const char* state_label(RowState state) {
  switch (state) {
    case RowState::Running:
      return "进行中";
    case RowState::Ended:
      return "本轮结束";
    case RowState::Failed:
      return "失败";
    case RowState::Cancelled:
      return "已取消";
    case RowState::Unknown:
      return "状态未知";
    case RowState::Idle:
      return "空闲";
    case RowState::Absent:
      return "未接入";
  }
  return "";
}

Dashboard::Dashboard()
    : last_valid_ms_(0),
      last_activity_ms_(0),
      down_ms_(0),
      dismiss_next_(0),
      selected_(0),
      painted_brightness_(kBrightnessNormal),
      has_frame_(false),
      dirty_(true),
      held_(false),
      long_fired_(false),
      have_painted_(false),
      painted_stale_(false),
      painted_connected_(false),
      painted_page_(0),
      hold_(false) {
  memset(&snapshot_, 0, sizeof snapshot_);
  memset(dismiss_, 0, sizeof dismiss_);
  hold_zh_[0] = '\0';
}

bool Dashboard::stale_now(uint32_t now_ms) const {
  if (!has_frame_) return false;
  return (now_ms - last_valid_ms_) >= kStaleMs;
}

bool Dashboard::showing(uint32_t now_ms) const {
  return has_frame_ && !stale_now(now_ms);
}

bool Dashboard::is_dismissed(const char* key, RowState state) const {
  for (uint32_t i = 0; i < kDismissSlots; ++i) {
    if (dismiss_[i].used && dismiss_[i].state == state &&
        strcmp(dismiss_[i].key, key) == 0) {
      return true;
    }
  }
  return false;
}

bool Dashboard::visible_alert(uint32_t now_ms) const {
  if (!showing(now_ms)) return false;
  for (uint8_t i = 0; i < snapshot_.row_count; ++i) {
    if (attention_state(snapshot_.rows[i].state) &&
        !is_dismissed(snapshot_.rows[i].key, snapshot_.rows[i].state)) {
      return true;
    }
  }
  return false;
}

uint8_t Dashboard::brightness_for(uint32_t now_ms) const {
  (void)now_ms;
  return kBrightnessNormal;
}

void Dashboard::remember(const char* key, RowState state) {
  for (uint32_t i = 0; i < kDismissSlots; ++i) {
    if (dismiss_[i].used && dismiss_[i].state == state &&
        strcmp(dismiss_[i].key, key) == 0) {
      return;
    }
  }
  DismissSlot& slot = dismiss_[dismiss_next_];
  copy_str(slot.key, sizeof slot.key, key);
  slot.state = state;
  slot.used = true;
  dismiss_next_ = (dismiss_next_ + 1) % kDismissSlots;
}

void Dashboard::dismiss_visible(uint32_t now_ms) {
  if (!showing(now_ms)) return;
  for (uint8_t i = 0; i < snapshot_.row_count; ++i) {
    if (attention_state(snapshot_.rows[i].state)) {
      remember(snapshot_.rows[i].key, snapshot_.rows[i].state);
    }
  }
}

void Dashboard::short_press() {
  if (snapshot_.row_count == 0 || snapshot_.row_count > 3) return;
  selected_ = static_cast<uint8_t>((selected_ + 1) % snapshot_.row_count);
}

bool Dashboard::reaffirm(const Snapshot& snapshot, uint32_t now_ms) {
  if (snapshot_.boot_id[0] == '\0') return false;
  if (strcmp(snapshot_.boot_id, snapshot.boot_id) != 0) return false;
  if (snapshot.seq != snapshot_.seq) return false;
  if (!same_content(snapshot_, snapshot)) return false;
  apply(snapshot, now_ms);
  return true;
}

void Dashboard::hold_link(const char* sync_zh, uint32_t now_ms) {
  (void)now_ms;
  if (sync_zh == nullptr || sync_zh[0] == '\0') sync_zh = "中继不可达";
  bool same = hold_ && strcmp(hold_zh_, sync_zh) == 0 && !has_frame_;
  copy_str(hold_zh_, sizeof hold_zh_, sync_zh);
  hold_ = true;
  has_frame_ = false;
  if (!same) dirty_ = true;
}

void Dashboard::blank_link() {
  hold_ = false;
  hold_zh_[0] = '\0';
  has_frame_ = false;
  dirty_ = true;
}

void Dashboard::apply(const Snapshot& snapshot, uint32_t now_ms) {
  hold_ = false;
  bool was_hidden = !showing(now_ms);
  bool changed = !has_frame_ || !same_content(snapshot_, snapshot);
  snapshot_ = snapshot;
  has_frame_ = true;
  last_valid_ms_ = now_ms;
  if (changed) last_activity_ms_ = now_ms;
  if (selected_ >= snapshot_.row_count) selected_ = 0;
  if (changed || was_hidden) dirty_ = true;
}

void Dashboard::tick(uint32_t now_ms) {
  View current = view(now_ms);
  if (!have_painted_ || current.brightness != painted_brightness_ ||
      current.stale != painted_stale_ || current.connected != painted_connected_ ||
      current.page != painted_page_) {
    dirty_ = true;
    painted_brightness_ = current.brightness;
    painted_stale_ = current.stale;
    painted_connected_ = current.connected;
    painted_page_ = current.page;
    have_painted_ = true;
  }
}

void Dashboard::button(bool down, uint32_t now_ms) {
  if (down && !held_) {
    held_ = true;
    down_ms_ = now_ms;
    long_fired_ = false;
    return;
  }
  if (down && held_ && !long_fired_ && (now_ms - down_ms_) >= kLongPressMs) {
    long_fired_ = true;
    dismiss_visible(now_ms);
    last_activity_ms_ = now_ms;
    dirty_ = true;
    return;
  }
  if (!down && held_) {
    bool was_long = long_fired_ || (now_ms - down_ms_) >= kLongPressMs;
    held_ = false;
    if (was_long) {
      if (!long_fired_) dismiss_visible(now_ms);
      long_fired_ = true;
    } else if (showing(now_ms)) {
      short_press();
    }
    last_activity_ms_ = now_ms;
    dirty_ = true;
  }
}

View Dashboard::view(uint32_t now_ms) const {
  View current;
  memset(&current, 0, sizeof current);
  current.codex_zh = "未接入";
  current.brightness = brightness_for(now_ms);
  if (hold_) {
    current.sync_zh = hold_zh_;
    current.connected = false;
    current.stale = true;
    current.row_count = 0;
    current.page = 0;
    current.page_count = 1;
    return current;
  }
  bool live = showing(now_ms);
  current.connected = live;
  current.stale = has_frame_ && stale_now(now_ms);
  if (!has_frame_) current.sync_zh = "未连接";
  else if (current.stale) current.sync_zh = "数据过期";
  else current.sync_zh = "同步";
  current.brightness = brightness_for(now_ms);
  current.page_count = 1;
  current.page = 0;
  if (!live) return current;
  current.running = snapshot_.running;
  current.attention = snapshot_.attention;
  current.ended = snapshot_.ended;
  current.row_count = snapshot_.row_count;
  for (uint8_t i = 0; i < snapshot_.row_count; ++i) {
    ViewRow& row = current.rows[i];
    row.state = snapshot_.rows[i].state;
    copy_str(row.tag, sizeof row.tag, state_tag(row.state));
    copy_str(row.label, sizeof row.label, snapshot_.rows[i].label);
    copy_str(row.agent, sizeof row.agent, snapshot_.rows[i].agent);
    copy_str(row.meter, sizeof row.meter, snapshot_.rows[i].meter);
    copy_str(row.done, sizeof row.done, snapshot_.rows[i].done);
    row.state_zh = state_label(row.state);
    row.pct = snapshot_.rows[i].pct;
    row.week = snapshot_.rows[i].week;
    row.active = snapshot_.rows[i].active;
    row.alert = attention_state(row.state) &&
                !is_dismissed(snapshot_.rows[i].key, row.state);
    row.selected = (i == selected_);
  }
  return current;
}

bool Dashboard::take_dirty() {
  bool value = dirty_;
  dirty_ = false;
  return value;
}

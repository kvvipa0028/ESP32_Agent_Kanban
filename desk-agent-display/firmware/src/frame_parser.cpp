#include "frame_parser.h"

#include <stdio.h>
#include <string.h>

namespace {

struct Cursor {
  const char* p;
  const char* end;
  bool ok;
};

void skip_ws(Cursor* cursor) {
  while (cursor->ok && cursor->p < cursor->end) {
    char ch = *cursor->p;
    if (ch != ' ' && ch != '\t') break;
    ++cursor->p;
  }
}

bool peek(Cursor* cursor, char expected) {
  skip_ws(cursor);
  return cursor->ok && cursor->p < cursor->end && *cursor->p == expected;
}

bool eat(Cursor* cursor, char expected) {
  skip_ws(cursor);
  if (!cursor->ok || cursor->p >= cursor->end || *cursor->p != expected) {
    cursor->ok = false;
    return false;
  }
  ++cursor->p;
  return true;
}

typedef bool (*CharOk)(unsigned char);

bool parse_string(Cursor* cursor, char* dst, size_t cap, CharOk allow) {
  skip_ws(cursor);
  if (!cursor->ok || cursor->p >= cursor->end || *cursor->p != '"') {
    cursor->ok = false;
    return false;
  }
  ++cursor->p;
  size_t n = 0;
  while (cursor->ok && cursor->p < cursor->end && *cursor->p != '"') {
    unsigned char ch = static_cast<unsigned char>(*cursor->p);
    if (ch < 0x20 || ch == '\\' || allow == nullptr || !allow(ch)) {
      cursor->ok = false;
      return false;
    }
    if (n + 1 >= cap) {
      cursor->ok = false;
      return false;
    }
    dst[n++] = static_cast<char>(ch);
    ++cursor->p;
  }
  if (!cursor->ok || cursor->p >= cursor->end || *cursor->p != '"') {
    cursor->ok = false;
    return false;
  }
  ++cursor->p;
  if (n == 0) {
    cursor->ok = false;
    return false;
  }
  dst[n] = '\0';
  return true;
}

bool key_char(unsigned char ch) {
  return (ch >= 'a' && ch <= 'z') || ch == '_';
}

bool id_char(unsigned char ch) {
  if (ch >= 'A' && ch <= 'Z') return true;
  if (ch >= 'a' && ch <= 'z') return true;
  if (ch >= '0' && ch <= '9') return true;
  return ch == '_' || ch == '-';
}

bool wire_key_char(unsigned char ch) { return id_char(ch) || ch == ':'; }

bool parse_key(Cursor* cursor, char* dst, size_t cap) {
  return parse_string(cursor, dst, cap, key_char);
}

bool parse_id(Cursor* cursor, char* dst, size_t cap) {
  return parse_string(cursor, dst, cap, id_char);
}

bool parse_u32(Cursor* cursor, uint32_t* out, uint32_t max_value) {
  skip_ws(cursor);
  if (!cursor->ok || cursor->p >= cursor->end || *cursor->p < '0' || *cursor->p > '9') {
    cursor->ok = false;
    return false;
  }
  if (*cursor->p == '0' && (cursor->p + 1) < cursor->end && cursor->p[1] >= '0' &&
      cursor->p[1] <= '9') {
    cursor->ok = false;
    return false;
  }
  uint32_t value = 0;
  while (cursor->p < cursor->end && *cursor->p >= '0' && *cursor->p <= '9') {
    uint32_t digit = static_cast<uint32_t>(*cursor->p - '0');
    if (value > max_value / 10 || (value == max_value / 10 && digit > max_value % 10)) {
      cursor->ok = false;
      return false;
    }
    value = value * 10 + digit;
    ++cursor->p;
  }
  *out = value;
  return true;
}

bool parse_counts(Cursor* cursor, Snapshot* snapshot) {
  if (!eat(cursor, '{')) return false;
  int seen = 0;
  if (peek(cursor, '}')) {
    cursor->ok = false;
    return false;
  }
  while (cursor->ok) {
    char key[16];
    if (!parse_key(cursor, key, sizeof key)) return false;
    if (!eat(cursor, ':')) return false;
    uint32_t number = 0;
    if (!parse_u32(cursor, &number, 65535)) return false;
    int bit = 0;
    if (strcmp(key, "running") == 0) bit = 1;
    else if (strcmp(key, "attention") == 0) bit = 2;
    else if (strcmp(key, "ended") == 0) bit = 4;
    else {
      cursor->ok = false;
      return false;
    }
    if (seen & bit) {
      cursor->ok = false;
      return false;
    }
    seen |= bit;
    if (bit == 1) snapshot->running = static_cast<uint16_t>(number);
    else if (bit == 2) snapshot->attention = static_cast<uint16_t>(number);
    else snapshot->ended = static_cast<uint16_t>(number);
    if (peek(cursor, '}')) {
      eat(cursor, '}');
      break;
    }
    if (!eat(cursor, ',')) return false;
  }
  if (seen != 7) {
    cursor->ok = false;
    return false;
  }
  return cursor->ok;
}

bool parse_state(Cursor* cursor, RowState* state) {
  char word[16];
  if (!parse_id(cursor, word, sizeof word)) return false;
  if (strcmp(word, "running") == 0) *state = RowState::Running;
  else if (strcmp(word, "ended") == 0) *state = RowState::Ended;
  else if (strcmp(word, "failed") == 0) *state = RowState::Failed;
  else if (strcmp(word, "cancelled") == 0) *state = RowState::Cancelled;
  else if (strcmp(word, "unknown") == 0) *state = RowState::Unknown;
  else if (strcmp(word, "idle") == 0) *state = RowState::Idle;
  else if (strcmp(word, "absent") == 0) *state = RowState::Absent;
  else {
    cursor->ok = false;
    return false;
  }
  return true;
}

bool parse_row(Cursor* cursor, Row* row) {
  memset(row, 0, sizeof(*row));
  row->pct = kPctAbsent;
  row->week = kPctAbsent;
  if (!eat(cursor, '{')) return false;
  int seen = 0;
  if (peek(cursor, '}')) {
    cursor->ok = false;
    return false;
  }
  while (cursor->ok) {
    char key[16];
    if (!parse_key(cursor, key, sizeof key)) return false;
    if (!eat(cursor, ':')) return false;
    int bit = 0;
    if (strcmp(key, "key") == 0) {
      bit = 1;
      if (seen & bit) {
        cursor->ok = false;
        return false;
      }
      if (!parse_string(cursor, row->key, sizeof row->key, wire_key_char)) return false;
    } else if (strcmp(key, "agent") == 0) {
      bit = 2;
      if (seen & bit) {
        cursor->ok = false;
        return false;
      }
      if (!parse_id(cursor, row->agent, sizeof row->agent)) return false;
    } else if (strcmp(key, "label") == 0) {
      bit = 4;
      if (seen & bit) {
        cursor->ok = false;
        return false;
      }
      if (!parse_id(cursor, row->label, sizeof row->label)) return false;
    } else if (strcmp(key, "meter") == 0) {
      bit = 32;
      if (seen & bit) {
        cursor->ok = false;
        return false;
      }
      if (!parse_id(cursor, row->meter, kMaxMeter + 1)) return false;
    } else if (strcmp(key, "state") == 0) {
      bit = 8;
      if (seen & bit) {
        cursor->ok = false;
        return false;
      }
      if (!parse_state(cursor, &row->state)) return false;
    } else if (strcmp(key, "pct") == 0) {
      bit = 16;
      if (seen & bit) {
        cursor->ok = false;
        return false;
      }
      uint32_t number = 0;
      if (!parse_u32(cursor, &number, 100)) return false;
      row->pct = static_cast<uint8_t>(number);
    } else if (strcmp(key, "w") == 0) {
      bit = 256;
      if (seen & bit) {
        cursor->ok = false;
        return false;
      }
      uint32_t number = 0;
      if (!parse_u32(cursor, &number, 100)) return false;
      row->week = static_cast<uint8_t>(number);
    } else if (strcmp(key, "n") == 0) {
      bit = 64;
      if (seen & bit) {
        cursor->ok = false;
        return false;
      }
      uint32_t number = 0;
      if (!parse_u32(cursor, &number, 99)) return false;
      row->active = static_cast<uint8_t>(number);
    } else if (strcmp(key, "done") == 0) {
      bit = 128;
      if (seen & bit) {
        cursor->ok = false;
        return false;
      }
      if (!parse_id(cursor, row->done, sizeof row->done)) return false;
    } else {
      cursor->ok = false;
      return false;
    }
    seen |= bit;
    if (peek(cursor, '}')) {
      eat(cursor, '}');
      break;
    }
    if (!eat(cursor, ',')) return false;
  }
  if ((seen & 15) != 15) {
    cursor->ok = false;
    return false;
  }
  return cursor->ok;
}

bool parse_rows(Cursor* cursor, Snapshot* snapshot) {
  if (!eat(cursor, '[')) return false;
  snapshot->row_count = 0;
  if (peek(cursor, ']')) {
    return eat(cursor, ']');
  }
  while (cursor->ok) {
    if (snapshot->row_count >= kMaxRows) {
      cursor->ok = false;
      return false;
    }
    if (!parse_row(cursor, &snapshot->rows[snapshot->row_count])) return false;
    ++snapshot->row_count;
    if (peek(cursor, ']')) return eat(cursor, ']');
    if (!eat(cursor, ',')) return false;
  }
  return false;
}

bool parse_snapshot(const char* data, size_t length, Snapshot* snapshot) {
  memset(snapshot, 0, sizeof(*snapshot));
  Cursor cursor;
  cursor.p = data;
  cursor.end = data + length;
  cursor.ok = true;
  if (!eat(&cursor, '{')) return false;
  int seen = 0;
  if (peek(&cursor, '}')) return false;
  while (cursor.ok) {
    char key[16];
    if (!parse_key(&cursor, key, sizeof key)) return false;
    if (!eat(&cursor, ':')) return false;
    int bit = 0;
    if (strcmp(key, "v") == 0) {
      bit = 1;
      uint32_t version = 0;
      if (!parse_u32(&cursor, &version, 255)) return false;
      if (version != kProtocolVersion) {
        cursor.ok = false;
        return false;
      }
    } else if (strcmp(key, "boot_id") == 0) {
      bit = 2;
      if (!parse_id(&cursor, snapshot->boot_id, sizeof snapshot->boot_id)) return false;
    } else if (strcmp(key, "seq") == 0) {
      bit = 4;
      if (!parse_u32(&cursor, &snapshot->seq, 4294967295u)) return false;
    } else if (strcmp(key, "counts") == 0) {
      bit = 8;
      if (!parse_counts(&cursor, snapshot)) return false;
    } else if (strcmp(key, "rows") == 0) {
      bit = 16;
      if (!parse_rows(&cursor, snapshot)) return false;
    } else {
      cursor.ok = false;
      return false;
    }
    if (seen & bit) {
      cursor.ok = false;
      return false;
    }
    seen |= bit;
    if (peek(&cursor, '}')) {
      eat(&cursor, '}');
      break;
    }
    if (!eat(&cursor, ',')) return false;
  }
  if (seen != 31) return false;
  skip_ws(&cursor);
  if (!cursor.ok || cursor.p != cursor.end) return false;
  if (snapshot->seq == 0 || snapshot->boot_id[0] == '\0') return false;
  return true;
}

void copy_boot(char* dst, const char* src) {
  size_t i = 0;
  while (src[i] != '\0' && i < kMaxBootId) {
    dst[i] = src[i];
    ++i;
  }
  dst[i] = '\0';
}

}  // namespace

FrameParser::FrameParser()
    : len_(0),
      overflow_(false),
      has_boot_(false),
      last_seq_(0),
      accepted_count_(0) {
  memset(buf_, 0, sizeof buf_);
  boot_id_[0] = '\0';
}

bool FrameParser::accept_seq(const Snapshot& snapshot) {
  if (!has_boot_ || strcmp(boot_id_, snapshot.boot_id) != 0) {
    copy_boot(boot_id_, snapshot.boot_id);
    has_boot_ = true;
    last_seq_ = snapshot.seq;
    return true;
  }
  if (snapshot.seq <= last_seq_) return false;
  last_seq_ = snapshot.seq;
  return true;
}

FeedResult FrameParser::feed(uint8_t byte) {
  FeedResult result;
  result.status = FeedStatus::NeedMore;
  memset(&result.snapshot, 0, sizeof result.snapshot);
  if (byte == '\r') return result;
  if (byte != '\n') {
    if (overflow_ || len_ >= kMaxFrameBytes) {
      overflow_ = true;
      return result;
    }
    buf_[len_++] = static_cast<char>(byte);
    return result;
  }

  bool reject = overflow_ || len_ == 0;
  size_t length = len_;
  overflow_ = false;
  len_ = 0;
  if (reject) {
    result.status = FeedStatus::Rejected;
    return result;
  }

  Snapshot snapshot;
  if (!parse_snapshot(buf_, length, &snapshot) || !accept_seq(snapshot)) {
    result.status = FeedStatus::Rejected;
    return result;
  }
  result.status = FeedStatus::Accepted;
  result.snapshot = snapshot;
  ++accepted_count_;
  return result;
}

uint32_t FrameParser::accepted_count() const { return accepted_count_; }

uint32_t FrameParser::last_seq() const { return last_seq_; }

FramePreview FrameParser::preview(const char* data, size_t length, Snapshot* out) const {
  Snapshot snap;
  if (data == nullptr || !parse_snapshot(data, length, &snap)) return FramePreview::Bad;
  if (out != nullptr) *out = snap;
  if (!has_boot_ || strcmp(boot_id_, snap.boot_id) != 0) return FramePreview::Newer;
  if (snap.seq == last_seq_) return FramePreview::Repeat;
  if (snap.seq < last_seq_) return FramePreview::Older;
  return FramePreview::Newer;
}

int format_ack(char* dst, size_t cap, uint32_t seq) {
  if (dst == nullptr || cap == 0) return -1;
  int wrote = snprintf(dst, cap, "ACK %lu\n", static_cast<unsigned long>(seq));
  if (wrote < 0 || static_cast<size_t>(wrote) >= cap) return -1;
  return wrote;
}

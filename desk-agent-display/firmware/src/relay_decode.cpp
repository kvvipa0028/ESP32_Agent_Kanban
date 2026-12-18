#include "relay_decode.h"

#include <string.h>

namespace {

struct Cur {
  const char* p;
  const char* end;
  bool ok;
};

enum class CopyStatus : uint8_t { Ok, Bad, Big };

void skip(Cur* cursor) {
  while (cursor->ok && cursor->p < cursor->end) {
    char ch = *cursor->p;
    if (ch != ' ' && ch != '\t' && ch != '\r' && ch != '\n') break;
    ++cursor->p;
  }
}

bool eat(Cur* cursor, char expected) {
  skip(cursor);
  if (!cursor->ok || cursor->p >= cursor->end || *cursor->p != expected) {
    cursor->ok = false;
    return false;
  }
  ++cursor->p;
  return true;
}

bool consume_null(Cur* cursor) {
  skip(cursor);
  if (cursor->p + 4 > cursor->end || memcmp(cursor->p, "null", 4) != 0) return false;
  if (cursor->p + 4 < cursor->end) {
    unsigned char next = static_cast<unsigned char>(cursor->p[4]);
    if ((next >= 'a' && next <= 'z') || (next >= 'A' && next <= 'Z') ||
        (next >= '0' && next <= '9') || next == '_') {
      return false;
    }
  }
  cursor->p += 4;
  return true;
}

bool parse_string(Cur* cursor, char* dst, size_t cap) {
  skip(cursor);
  if (!cursor->ok || cursor->p >= cursor->end || *cursor->p != '"') {
    cursor->ok = false;
    return false;
  }
  ++cursor->p;
  size_t n = 0;
  while (cursor->ok && cursor->p < cursor->end && *cursor->p != '"') {
    unsigned char ch = static_cast<unsigned char>(*cursor->p);
    if (ch < 0x20 || ch == '\\') {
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
  dst[n] = '\0';
  if (n == 0) cursor->ok = false;
  return n > 0;
}

bool parse_u32(Cur* cursor, uint32_t* out) {
  skip(cursor);
  if (!cursor->ok || cursor->p >= cursor->end || *cursor->p < '0' || *cursor->p > '9') {
    cursor->ok = false;
    return false;
  }
  if (*cursor->p == '0' && cursor->p + 1 < cursor->end && cursor->p[1] >= '0' &&
      cursor->p[1] <= '9') {
    cursor->ok = false;
    return false;
  }
  uint32_t value = 0;
  while (cursor->p < cursor->end && *cursor->p >= '0' && *cursor->p <= '9') {
    uint32_t digit = static_cast<uint32_t>(*cursor->p - '0');
    if (value > 4294967295u / 10 || (value == 4294967295u / 10 && digit > 4294967295u % 10)) {
      cursor->ok = false;
      return false;
    }
    value = value * 10 + digit;
    ++cursor->p;
  }
  *out = value;
  return true;
}

CopyStatus copy_object(Cur* cursor, char* dst, size_t cap, size_t* out_len) {
  skip(cursor);
  if (!cursor->ok || cursor->p >= cursor->end || *cursor->p != '{') {
    cursor->ok = false;
    return CopyStatus::Bad;
  }
  const char* start = cursor->p;
  int depth = 0;
  bool in_string = false;
  bool escape = false;
  for (; cursor->p < cursor->end; ++cursor->p) {
    unsigned char ch = static_cast<unsigned char>(*cursor->p);
    if (in_string) {
      if (escape) {
        escape = false;
        continue;
      }
      if (ch == '\\') {
        escape = true;
        continue;
      }
      if (ch == '"') {
        in_string = false;
        continue;
      }
      if (ch < 0x20) {
        cursor->ok = false;
        return CopyStatus::Bad;
      }
      continue;
    }
    if (ch == '"') {
      in_string = true;
      continue;
    }
    if (ch == '{') {
      ++depth;
      continue;
    }
    if (ch == '}') {
      --depth;
      if (depth == 0) {
        ++cursor->p;
        size_t n = static_cast<size_t>(cursor->p - start);
        if (n > 1024 || n + 1 > cap) return CopyStatus::Big;
        memcpy(dst, start, n);
        dst[n] = '\0';
        *out_len = n;
        return CopyStatus::Ok;
      }
      continue;
    }
    if (ch == '\n' || ch == '\r') {
      cursor->ok = false;
      return CopyStatus::Bad;
    }
  }
  cursor->ok = false;
  return CopyStatus::Bad;
}

void blank(RelayPoll* out, RelayKind kind) {
  out->kind = kind;
  out->snapshot = nullptr;
  out->snapshot_len = 0;
}

}  // namespace

bool decode_relay_http(int http_status, const char* body, size_t body_len, char* snap, size_t snap_cap,
                       RelayPoll* out) {
  if (out == nullptr) return false;
  blank(out, RelayKind::BadPayload);
  if (http_status == 401) {
    blank(out, RelayKind::Unauthorized);
    return true;
  }
  if (http_status == 403) {
    blank(out, RelayKind::Forbidden);
    return true;
  }
  if (http_status == 413 || body_len > 2048) {
    blank(out, RelayKind::TooLarge);
    return true;
  }
  if (http_status != 200) {
    blank(out, RelayKind::Http);
    return true;
  }
  if (body == nullptr) body = "";
  Cur cursor;
  cursor.p = body;
  cursor.end = body + body_len;
  cursor.ok = true;
  if (!eat(&cursor, '{')) return true;
  skip(&cursor);
  if (cursor.p < cursor.end && *cursor.p == '}') return true;

  int seen = 0;
  char state[16];
  state[0] = '\0';
  bool snapshot_null = false;
  bool have_snap = false;
  size_t snap_len = 0;
  bool too_big = false;
  while (cursor.ok) {
    char key[16];
    if (!parse_string(&cursor, key, sizeof key) || !eat(&cursor, ':')) break;
    int bit = 0;
    if (strcmp(key, "state") == 0) {
      bit = 1;
      if (!parse_string(&cursor, state, sizeof state)) break;
    } else if (strcmp(key, "age_ms") == 0) {
      bit = 2;
      uint32_t age_ms = 0;
      if (consume_null(&cursor)) {
      } else if (!parse_u32(&cursor, &age_ms)) {
        break;
      }
      (void)age_ms;
    } else if (strcmp(key, "snapshot") == 0) {
      bit = 4;
      if (consume_null(&cursor)) {
        snapshot_null = true;
      } else if (snap == nullptr) {
        cursor.ok = false;
        break;
      } else {
        CopyStatus copied = copy_object(&cursor, snap, snap_cap, &snap_len);
        if (copied == CopyStatus::Big) {
          too_big = true;
          break;
        }
        if (copied != CopyStatus::Ok) break;
        have_snap = true;
      }
    } else {
      cursor.ok = false;
      break;
    }
    if (seen & bit) {
      cursor.ok = false;
      break;
    }
    seen |= bit;
    skip(&cursor);
    if (cursor.p < cursor.end && *cursor.p == '}') {
      ++cursor.p;
      break;
    }
    if (!eat(&cursor, ',')) break;
  }
  if (too_big) {
    blank(out, RelayKind::TooLarge);
    return true;
  }
  skip(&cursor);
  if (!cursor.ok || seen != 7 || cursor.p != cursor.end) return true;
  if (strcmp(state, "fresh") == 0 && have_snap && !snapshot_null) {
    out->kind = RelayKind::Fresh;
    out->snapshot = snap;
    out->snapshot_len = snap_len;
    return true;
  }
  if (snapshot_null && !have_snap && strcmp(state, "waiting") == 0) {
    blank(out, RelayKind::Waiting);
    return true;
  }
  if (snapshot_null && !have_snap && strcmp(state, "stale") == 0) {
    blank(out, RelayKind::Stale);
    return true;
  }
  return true;
}

#include "line_split.h"

#include <string.h>

LineSplit::LineSplit() : len_(0), overflow_(false) { buf_[0] = '\0'; }

LineKind LineSplit::feed(uint8_t byte) {
  if (byte == '\r') return LineKind::Pending;
  if (byte != '\n') {
    if (len_ >= 1024) {
      overflow_ = true;
      return LineKind::Pending;
    }
    buf_[len_++] = static_cast<char>(byte);
    return LineKind::Pending;
  }
  buf_[len_] = '\0';
  if (overflow_) return LineKind::Overflow;
  if (len_ >= 5 && memcmp(buf_, "WCFG ", 5) == 0) return LineKind::Config;
  return LineKind::Frame;
}

const char* LineSplit::data() const { return buf_; }

size_t LineSplit::size() const { return len_; }

void LineSplit::reset() {
  len_ = 0;
  overflow_ = false;
  buf_[0] = '\0';
}

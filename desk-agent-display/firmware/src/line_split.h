#pragma once

#include <stddef.h>
#include <stdint.h>

enum class LineKind : uint8_t { Pending, Config, Frame, Overflow };

class LineSplit {
 public:
  LineSplit();
  LineKind feed(uint8_t byte);
  const char* data() const;
  size_t size() const;
  void reset();

 private:
  char buf_[1025];
  size_t len_;
  bool overflow_;
};

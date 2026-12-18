#include "render.h"

#include <Arduino_GFX_Library.h>

#include <string.h>

#include "glyphs.h"

namespace {

bool decode_utf8(const char*& text, uint32_t* codepoint) {
  const unsigned char* p = reinterpret_cast<const unsigned char*>(text);
  if (*p == 0) return false;
  if (*p < 0x80) {
    *codepoint = *p;
    text += 1;
    return true;
  }
  if ((*p & 0xE0) == 0xC0 && (p[1] & 0xC0) == 0x80) {
    *codepoint = (static_cast<uint32_t>(*p & 0x1F) << 6) | (p[1] & 0x3F);
    text += 2;
    return true;
  }
  if ((*p & 0xF0) == 0xE0 && (p[1] & 0xC0) == 0x80 && (p[2] & 0xC0) == 0x80) {
    *codepoint = (static_cast<uint32_t>(*p & 0x0F) << 12) |
                 (static_cast<uint32_t>(p[1] & 0x3F) << 6) | (p[2] & 0x3F);
    text += 3;
    return true;
  }
  return false;
}

void draw_glyphs(Arduino_GFX* gfx, int16_t x, int16_t y, const char* text, uint16_t color) {
  const char* cursor = text;
  uint32_t codepoint = 0;
  while (decode_utf8(cursor, &codepoint)) {
    const uint16_t* rows = glyph_rows(codepoint);
    if (rows != nullptr) {
      for (int row = 0; row < 16; ++row) {
        uint16_t bits = rows[row];
        for (int col = 0; col < 16; ++col) {
          if ((bits & static_cast<uint16_t>(1u << (15 - col))) != 0) {
            gfx->drawPixel(x + col, y + row, color);
          }
        }
      }
    }
    x = static_cast<int16_t>(x + 17);
  }
}

uint16_t color_for(RowState state) {
  switch (state) {
    case RowState::Running:
      return RGB565(0, 180, 70);
    case RowState::Ended:
      return RGB565(150, 170, 190);
    case RowState::Failed:
      return RGB565(220, 40, 40);
    case RowState::Cancelled:
      return RGB565(230, 140, 20);
    case RowState::Unknown:
      return RGB565(220, 190, 40);
    case RowState::Idle:
      return RGB565(140, 160, 180);
    case RowState::Absent:
      return RGB565(90, 90, 90);
  }
  return RGB565(255, 255, 255);
}

void draw_count(Arduino_GFX* gfx, int16_t x, const char* word, uint16_t value) {
  draw_glyphs(gfx, x, 8, word, RGB565(255, 255, 255));
  gfx->setTextSize(2);
  gfx->setTextColor(RGB565(255, 255, 255));
  gfx->setCursor(x + 56, 10);
  gfx->print(static_cast<unsigned>(value));
}

struct RowCache {
  bool valid;
  uint8_t page;
  RowState state;
  uint8_t pct;
  uint8_t active;
  char label[kMaxLabel + 1];
  char meter[9];
  char done[kMaxLabel + 1];
  const char* state_zh;
};

bool painted = false;
uint8_t painted_mode = 0;
uint8_t painted_page = 0xFF;
uint8_t painted_count = 0;
RowCache cache[kMaxRows];

void remember_row(RowCache* saved, const ViewRow& row, uint8_t page) {
  saved->valid = true;
  saved->page = page;
  saved->state = row.state;
  saved->pct = row.pct;
  saved->active = row.active;
  saved->state_zh = row.state_zh;
  strncpy(saved->label, row.label, sizeof saved->label - 1);
  saved->label[sizeof saved->label - 1] = '\0';
  strncpy(saved->meter, row.meter, sizeof saved->meter - 1);
  saved->meter[sizeof saved->meter - 1] = '\0';
  strncpy(saved->done, row.done, sizeof saved->done - 1);
  saved->done[sizeof saved->done - 1] = '\0';
}

bool same_label(const RowCache& saved, const ViewRow& row) {
  return saved.valid && saved.state == row.state && strcmp(saved.label, row.label) == 0;
}

bool same_value(const RowCache& saved, const ViewRow& row, uint8_t page) {
  return saved.valid && saved.page == page && saved.pct == row.pct &&
         saved.active == row.active && saved.state_zh == row.state_zh &&
         strcmp(saved.meter, row.meter) == 0 && strcmp(saved.done, row.done) == 0 &&
         saved.state == row.state;
}

constexpr int16_t kRosterValueX = 280;

void draw_usage(Arduino_GFX* gfx, const ViewRow& row, int16_t y) {
  gfx->setTextSize(2);
  gfx->setTextColor(color_for(row.state));
  gfx->setCursor(kRosterValueX, y + 6);
  if (row.pct != kPctAbsent) {
    gfx->print(static_cast<unsigned>(row.pct));
    gfx->print("%");
    uint16_t bar = static_cast<uint16_t>((row.pct * 80) / 100);
    uint16_t bar_color = RGB565(0, 180, 70);
    if (row.pct >= 90) bar_color = RGB565(220, 40, 40);
    else if (row.pct >= 70) bar_color = RGB565(220, 190, 40);
    gfx->fillRect(kRosterValueX, y + 24, bar, 3, bar_color);
  } else if (row.meter[0] != '\0') {
    gfx->print(row.meter);
  }
}

void draw_roster_header(Arduino_GFX* gfx, uint8_t page) {
  gfx->fillRect(0, 0, 536, 20, RGB565(0, 0, 0));
  draw_glyphs(gfx, 4, 2, page == 1 ? "用量" : "任务", RGB565(255, 255, 255));
  gfx->setTextSize(2);
  gfx->setTextColor(RGB565(180, 180, 180));
  gfx->setCursor(470, 2);
  gfx->print(page == 1 ? "2/2" : "1/2");
}

void draw_roster_label(Arduino_GFX* gfx, const ViewRow& row, int16_t y) {
  gfx->fillRect(0, y, 270, 30, RGB565(0, 0, 0));
  gfx->fillRect(4, y + 6, 8, 16, color_for(row.state));
  gfx->setTextSize(2);
  gfx->setTextColor(RGB565(255, 255, 255));
  gfx->setCursor(16, y + 6);
  gfx->print(row.label);
}

void draw_task_count(Arduino_GFX* gfx, const ViewRow& row, int16_t y) {
  if (row.done[0] != '\0') {
    gfx->setTextSize(2);
    gfx->setTextColor(color_for(RowState::Ended));
    gfx->setCursor(kRosterValueX, y + 6);
    gfx->print(row.done);
    int16_t used = static_cast<int16_t>(strlen(row.done) * 12);
    if (used + 76 <= 250) {
      draw_glyphs(gfx, static_cast<int16_t>(kRosterValueX + used + 8), y + 6, "本轮结束",
                  color_for(RowState::Ended));
    }
    return;
  }
  if (row.active > 0) {
    gfx->setTextSize(2);
    gfx->setTextColor(color_for(row.state));
    gfx->setCursor(kRosterValueX, y + 6);
    gfx->print(static_cast<unsigned>(row.active));
    return;
  }
  if (row.state_zh != nullptr) {
    draw_glyphs(gfx, kRosterValueX, y + 6, row.state_zh, color_for(row.state));
  }
}

void draw_roster_value(Arduino_GFX* gfx, const ViewRow& row, int16_t y, bool usage_page) {
  gfx->fillRect(270, y, 266, 30, RGB565(0, 0, 0));
  if (!usage_page) {
    draw_task_count(gfx, row, y);
    return;
  }
  draw_usage(gfx, row, y);
}

void render_roster(Arduino_GFX* gfx, const View& view) {
  const bool usage_page = view.page == 1;
  if (!painted || painted_mode != 1) {
    gfx->fillScreen(RGB565(0, 0, 0));
    for (uint8_t i = 0; i < kMaxRows; ++i) cache[i].valid = false;
    painted = true;
    painted_mode = 1;
    painted_page = 0xFF;
  }
  if (painted_page != view.page) {
    draw_roster_header(gfx, view.page);
    painted_page = view.page;
  }
  uint8_t count = view.row_count;
  if (count > kMaxRows) count = kMaxRows;
  for (uint8_t i = count; i < painted_count && i < kMaxRows; ++i) {
    gfx->fillRect(0, static_cast<int16_t>(22 + i * 30), 536, 30, RGB565(0, 0, 0));
    cache[i].valid = false;
  }
  painted_count = count;
  for (uint8_t i = 0; i < count; ++i) {
    const ViewRow& row = view.rows[i];
    int16_t y = static_cast<int16_t>(22 + i * 30);
    if (!same_label(cache[i], row)) draw_roster_label(gfx, row, y);
    if (!same_value(cache[i], row, view.page)) draw_roster_value(gfx, row, y, usage_page);
    remember_row(&cache[i], row, view.page);
  }
}

}  // namespace

void render_dashboard(Arduino_GFX* gfx, const View& view) {
  if (view.row_count > 3) {
    render_roster(gfx, view);
    return;
  }
  gfx->fillScreen(RGB565(0, 0, 0));
  painted = true;
  painted_mode = 2;
  painted_page = view.page;
  painted_count = view.row_count;
  for (uint8_t i = 0; i < kMaxRows; ++i) cache[i].valid = false;
  draw_count(gfx, 8, "进行中", view.running);
  draw_count(gfx, 188, "需关注", view.attention);
  draw_count(gfx, 368, "已结束", view.ended);

  for (uint8_t i = 0; i < view.row_count && i < kMaxRows; ++i) {
    const ViewRow& row = view.rows[i];
    int16_t y = static_cast<int16_t>(44 + i * 56);
    uint16_t color = color_for(row.state);
    gfx->fillRect(8, y + 4, 12, 40, color);
    if (row.selected) {
      gfx->drawRect(2, y, 532, 52, RGB565(255, 255, 255));
    }
    gfx->setTextSize(2);
    gfx->setTextColor(color);
    gfx->setCursor(28, y + 4);
    gfx->print(row.tag);
    if (row.state_zh != nullptr) {
      draw_glyphs(gfx, 140, y + 4, row.state_zh, color);
    }
    gfx->setTextColor(RGB565(255, 255, 255));
    gfx->setCursor(28, y + 28);
    gfx->print(row.label);
    gfx->setCursor(360, y + 28);
    gfx->print(row.agent);
    if (row.alert) {
      gfx->fillRect(508, y + 8, 14, 14, color);
    }
  }

  uint16_t sync_color = view.connected ? RGB565(180, 220, 180) : RGB565(230, 180, 60);
  if (view.sync_zh != nullptr) {
    draw_glyphs(gfx, 8, 216, view.sync_zh, sync_color);
  }
  gfx->setTextSize(2);
  gfx->setTextColor(RGB565(160, 160, 160));
  gfx->setCursor(250, 216);
  gfx->print("CODEX");
  if (view.codex_zh != nullptr) {
    draw_glyphs(gfx, 320, 216, view.codex_zh, RGB565(160, 160, 160));
  }
}

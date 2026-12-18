#include "render.h"

#include <Arduino_GFX_Library.h>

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

}  // namespace

void render_roster(Arduino_GFX* gfx, const View& view) {
  const bool usage_page = view.page == 1;
  draw_glyphs(gfx, 4, 2, usage_page ? "用量" : "任务", RGB565(255, 255, 255));
  gfx->setTextSize(2);
  gfx->setTextColor(RGB565(180, 180, 180));
  gfx->setCursor(470, 2);
  gfx->print(usage_page ? "2/2" : "1/2");
  for (uint8_t i = 0; i < view.row_count && i < kMaxRows; ++i) {
    const ViewRow& row = view.rows[i];
    int16_t y = static_cast<int16_t>(22 + i * 30);
    uint16_t color = color_for(row.state);
    gfx->fillRect(4, y + 6, 8, 16, color);
    gfx->setTextSize(2);
    gfx->setTextColor(RGB565(255, 255, 255));
    gfx->setCursor(16, y + 6);
    gfx->print(row.label);
    gfx->setTextColor(color);
    if (!usage_page) {
      if (row.state_zh != nullptr) {
        draw_glyphs(gfx, 280, y + 6, row.state_zh, color);
      }
      continue;
    }
    gfx->setCursor(360, y + 6);
    if (row.pct != kPctAbsent) {
      gfx->print(static_cast<unsigned>(row.pct));
      gfx->print("%");
      uint16_t bar = static_cast<uint16_t>((row.pct * 80) / 100);
      uint16_t bar_color = RGB565(0, 180, 70);
      if (row.pct >= 90) bar_color = RGB565(220, 40, 40);
      else if (row.pct >= 70) bar_color = RGB565(220, 190, 40);
      gfx->fillRect(360, y + 24, bar, 3, bar_color);
    } else if (row.meter[0] != '\0') {
      gfx->print(row.meter);
    }
  }
}

void render_dashboard(Arduino_GFX* gfx, const View& view) {
  gfx->fillScreen(RGB565(0, 0, 0));
  if (view.row_count > 3) {
    render_roster(gfx, view);
    return;
  }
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

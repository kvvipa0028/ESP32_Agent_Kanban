#include "render.h"

#include <Arduino_GFX_Library.h>

#include <stdio.h>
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
  uint8_t week;
  uint8_t active;
  char label[kMaxLabel + 1];
  char meter[9];
  char done[kMaxLabel + 1];
  const char* state_zh;
};

bool painted = false;
uint8_t painted_mode = 0;
uint8_t painted_count = 0;
RowCache cache[kMaxRows];

void remember_row(RowCache* saved, const ViewRow& row, uint8_t page) {
  saved->valid = true;
  saved->page = page;
  saved->state = row.state;
  saved->pct = row.pct;
  saved->week = row.week;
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
         saved.week == row.week && saved.active == row.active && saved.state_zh == row.state_zh &&
         strcmp(saved.meter, row.meter) == 0 && strcmp(saved.done, row.done) == 0 &&
         saved.state == row.state;
}

constexpr int16_t kTaskX = 188;
constexpr int16_t kQuotaX = 360;
constexpr int16_t kCharW = 12;
constexpr int16_t kRowY = 4;
constexpr int16_t kRowPitch = 28;
constexpr int16_t kRowH = 28;
constexpr int16_t kStatusY = 214;
constexpr int16_t kBleX = 280;
constexpr uint16_t kLinkOn = RGB565(0, 180, 70);
constexpr uint16_t kLinkIdle = RGB565(140, 160, 180);

int16_t glyph_span(const char* text) {
  int count = 0;
  const char* cursor = text;
  uint32_t codepoint = 0;
  while (decode_utf8(cursor, &codepoint)) ++count;
  return static_cast<int16_t>(count * 17);
}

int16_t paint_ascii(Arduino_GFX* gfx, int16_t x, int16_t y, const char* text, uint16_t color) {
  gfx->setTextSize(2);
  gfx->setTextColor(color);
  gfx->setCursor(x, y);
  gfx->print(text);
  return static_cast<int16_t>(x + static_cast<int>(strlen(text)) * kCharW);
}

void paint_mark(Arduino_GFX* gfx, int16_t x, int16_t y, uint16_t color) {
  gfx->fillRect(x, y, 8, 16, color);
}

void copy_ssid(char* dst, const char* src) {
  size_t n = 0;
  if (src != nullptr) {
    for (; src[n] != '\0' && n < 10; ++n) {
      unsigned char ch = static_cast<unsigned char>(src[n]);
      if (ch < 0x20 || ch > 0x7e) break;
      dst[n] = static_cast<char>(ch);
    }
  }
  dst[n] = '\0';
}

void draw_usage(Arduino_GFX* gfx, const ViewRow& row, int16_t y) {
  gfx->setTextSize(2);
  uint16_t color = color_for(row.state);
  gfx->setTextColor(color);
  bool five = row.pct != kPctAbsent;
  bool week = row.week != kPctAbsent;
  if (five && week) {
    char text[16];
    snprintf(text, sizeof text, "5h %3u%% W %3u%%", static_cast<unsigned>(row.pct),
             static_cast<unsigned>(row.week));
    gfx->setCursor(kQuotaX, y + 6);
    gfx->print(text);
    return;
  }
  if (five) {
    char text[8];
    snprintf(text, sizeof text, "%3u%%", static_cast<unsigned>(row.pct));
    gfx->setCursor(static_cast<int16_t>(kQuotaX + 3 * kCharW), y + 6);
    gfx->print(text);
    return;
  }
  if (week) {
    char text[8];
    snprintf(text, sizeof text, "W %3u%%", static_cast<unsigned>(row.week));
    gfx->setCursor(static_cast<int16_t>(kQuotaX + 8 * kCharW), y + 6);
    gfx->print(text);
    return;
  }
  if (row.meter[0] != '\0') {
    gfx->setCursor(kQuotaX, y + 6);
    gfx->print(row.meter);
  }
}

void draw_roster_label(Arduino_GFX* gfx, const ViewRow& row, int16_t y) {
  gfx->fillRect(0, y, kTaskX - 4, kRowH, RGB565(0, 0, 0));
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
    gfx->setCursor(kTaskX, y + 6);
    gfx->print(row.done);
    int16_t used = static_cast<int16_t>(strlen(row.done) * 12);
    if (kTaskX + used + 76 <= kQuotaX) {
      draw_glyphs(gfx, static_cast<int16_t>(kTaskX + used + 8), y + 6, "本轮结束",
                  color_for(RowState::Ended));
    }
    return;
  }
  if (row.active > 0) {
    gfx->setTextSize(2);
    gfx->setTextColor(color_for(row.state));
    gfx->setCursor(kTaskX, y + 6);
    gfx->print(static_cast<unsigned>(row.active));
    return;
  }
  if (row.state_zh != nullptr) {
    draw_glyphs(gfx, kTaskX, y + 6, row.state_zh, color_for(row.state));
  }
}

void draw_roster_value(Arduino_GFX* gfx, const ViewRow& row, int16_t y) {
  gfx->fillRect(kTaskX - 4, y, static_cast<int16_t>(536 - (kTaskX - 4)), kRowH, RGB565(0, 0, 0));
  draw_task_count(gfx, row, y);
  draw_usage(gfx, row, y);
}

PanelLink painted_link{};
bool painted_link_ok = false;

bool same_link(const PanelLink& link) {
  return painted_link_ok && painted_link.wifi == link.wifi && painted_link.ble == link.ble &&
         strcmp(painted_link.ssid, link.ssid) == 0;
}

void draw_link(Arduino_GFX* gfx, const PanelLink& link) {
  gfx->fillRect(0, 204, 536, 36, RGB565(0, 0, 0));
  uint16_t wifi_color = link.wifi == WifiFace::Up ? kLinkOn : kLinkIdle;
  paint_mark(gfx, 4, kStatusY, wifi_color);
  int16_t x = paint_ascii(gfx, 16, kStatusY, "Wi-Fi ", wifi_color);
  const char* wifi_zh = "未连";
  if (link.wifi == WifiFace::Joining) wifi_zh = "连接中";
  else if (link.wifi == WifiFace::Up) wifi_zh = "已连";
  draw_glyphs(gfx, x, kStatusY, wifi_zh, wifi_color);
  x = static_cast<int16_t>(x + glyph_span(wifi_zh));
  if (link.wifi == WifiFace::Up) {
    char ssid[11];
    copy_ssid(ssid, link.ssid);
    if (ssid[0] != '\0') paint_ascii(gfx, static_cast<int16_t>(x + 6), kStatusY, ssid, wifi_color);
  }

  uint16_t ble_color = link.ble == BleFace::Connected ? kLinkOn : kLinkIdle;
  const char* ble_zh = "关闭";
  if (link.ble == BleFace::Advertising) ble_zh = "广播";
  else if (link.ble == BleFace::Connected) ble_zh = "已连";
  paint_mark(gfx, kBleX, kStatusY, ble_color);
  draw_glyphs(gfx, static_cast<int16_t>(kBleX + 12), kStatusY, "蓝牙", ble_color);
  draw_glyphs(gfx, static_cast<int16_t>(kBleX + 52), kStatusY, ble_zh, ble_color);
  painted_link = link;
  painted_link_ok = true;
}

void render_roster(Arduino_GFX* gfx, const View& view, const PanelLink& link) {
  bool fresh = !painted || painted_mode != 1;
  if (fresh) {
    gfx->fillScreen(RGB565(0, 0, 0));
    for (uint8_t i = 0; i < kMaxRows; ++i) cache[i].valid = false;
    painted = true;
    painted_mode = 1;
    painted_link_ok = false;
  }
  uint8_t count = view.row_count;
  if (count > kMaxRows) count = kMaxRows;
  for (uint8_t i = count; i < painted_count && i < kMaxRows; ++i) {
    gfx->fillRect(0, static_cast<int16_t>(kRowY + i * kRowPitch), 536, kRowH, RGB565(0, 0, 0));
    cache[i].valid = false;
  }
  painted_count = count;
  for (uint8_t i = 0; i < count; ++i) {
    const ViewRow& row = view.rows[i];
    int16_t y = static_cast<int16_t>(kRowY + i * kRowPitch);
    if (!same_label(cache[i], row)) draw_roster_label(gfx, row, y);
    if (!same_value(cache[i], row, 0)) draw_roster_value(gfx, row, y);
    remember_row(&cache[i], row, 0);
  }
  if (fresh || !same_link(link)) draw_link(gfx, link);
}

}  // namespace

void render_dashboard(Arduino_GFX* gfx, const View& view, const PanelLink& link) {
  if (view.row_count > 3) {
    render_roster(gfx, view, link);
    return;
  }
  gfx->fillScreen(RGB565(0, 0, 0));
  painted = true;
  painted_mode = 2;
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

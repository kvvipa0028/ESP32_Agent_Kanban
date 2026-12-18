#pragma once

#include "dashboard.h"
#include "wifi_ble.h"
#include "wifi_link.h"

class Arduino_GFX;

struct PanelLink {
  WifiFace wifi;
  BleFace ble;
  char ssid[33];
};

void render_dashboard(Arduino_GFX* gfx, const View& view, const PanelLink& link);

#pragma once

#include "wifi_setup.h"

enum class BleFace : uint8_t { Off = 0, Advertising = 1, Connected = 2 };

void ble_prov_start(WifiSetup* setup);
BleFace ble_link_face();

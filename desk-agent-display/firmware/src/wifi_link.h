#pragma once

#include "relay_session.h"
#include "wifi_setup.h"

enum class WifiFace : uint8_t { Down = 0, Joining = 1, Up = 2 };

void wifi_link_boot();
void wifi_link_start(WifiSetup* setup);
void wifi_link_lock();
void wifi_link_unlock();
bool wifi_nvs_load(WifiSecrets* out);
bool wifi_nvs_save(const WifiSecrets* incoming);
bool wifi_link_take(RelayPoll* out, char* snap, size_t cap);
WifiFace wifi_link_face(char* ssid, size_t cap);

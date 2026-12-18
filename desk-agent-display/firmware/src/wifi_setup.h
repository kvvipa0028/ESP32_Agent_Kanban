#pragma once

#include <stddef.h>
#include <stdint.h>

struct WifiSecrets {
  char ssid[33];
  char pass[65];
  char url[161];
  char token[97];
  char ca[3072];
  bool has_ssid;
  bool has_pass;
  bool has_url;
  bool has_token;
  bool has_ca;
};

struct SetupResult {
  bool persist;
  char reply[96];
};

class WifiSetup {
 public:
  WifiSetup();
  SetupResult handle(const char* line);
  void load_stored(const WifiSecrets& incoming);
  bool wifi_runtime() const;
  bool configured() const;
  bool capturing() const;
  const WifiSecrets& secrets() const;

 private:
  bool set_ssid(const char* value);
  bool set_pass(const char* value);
  bool set_url(const char* value);
  bool set_token(const char* value);
  SetupResult append_ca(const char* line);
  SetupResult finish_ca();
  bool ready() const;

  WifiSecrets sec_;
  size_t ca_len_;
  bool capturing_;
  bool runtime_wifi_;
};

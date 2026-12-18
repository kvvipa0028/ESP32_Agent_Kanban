#include "wifi_setup.h"

#include <stdio.h>
#include <string.h>

namespace {

SetupResult done(const char* text, bool persist) {
  SetupResult result;
  result.persist = persist;
  result.reply[0] = '\0';
  if (text != nullptr) snprintf(result.reply, sizeof result.reply, "%s", text);
  return result;
}

bool take_prefix(const char* line, const char* prefix, const char** rest) {
  size_t n = strlen(prefix);
  if (strncmp(line, prefix, n) != 0) return false;
  *rest = line + n;
  return true;
}

bool printable(const char* value, size_t low, size_t high, bool allow_space) {
  size_t n = strlen(value);
  if (n < low || n > high) return false;
  for (size_t i = 0; i < n; ++i) {
    unsigned char ch = static_cast<unsigned char>(value[i]);
    if (ch < 0x20 || ch >= 0x7f) return false;
    if (!allow_space && ch == ' ') return false;
  }
  return true;
}

bool copy_text(char* dst, size_t cap, const char* value) {
  size_t n = strlen(value);
  if (n + 1 > cap) return false;
  memcpy(dst, value, n + 1);
  return true;
}

bool url_ok(const char* url) {
  const char* prefix = "https://";
  size_t n = strlen(url);
  if (n < 20 || n > 160 || strncmp(url, prefix, 8) != 0) return false;
  if (strchr(url, '@') != nullptr || strchr(url, '?') != nullptr || strchr(url, ' ') != nullptr) {
    return false;
  }
  for (size_t i = 0; i < n; ++i) {
    unsigned char ch = static_cast<unsigned char>(url[i]);
    if (ch <= 0x20 || ch >= 0x7f) return false;
  }
  const char* host = url + 8;
  const char* slash = strchr(host, '/');
  if (slash == nullptr || strcmp(slash, "/v1/snapshot") != 0 || slash == host) return false;
  bool dotted = false;
  for (const char* p = host; p < slash; ++p) {
    if (*p == '.') dotted = true;
  }
  if (!dotted && !(slash - host == 9 && strncmp(host, "localhost", 9) == 0)) return false;
  return true;
}

bool pem_line(const char* line) {
  size_t n = strlen(line);
  if (n == 0 || n > 80) return false;
  for (size_t i = 0; i < n; ++i) {
    unsigned char ch = static_cast<unsigned char>(line[i]);
    bool ok = (ch >= 'A' && ch <= 'Z') || (ch >= 'a' && ch <= 'z') || (ch >= '0' && ch <= '9') ||
              ch == '+' || ch == '/' || ch == '=' || ch == '-' || ch == ' ';
    if (!ok) return false;
  }
  return true;
}

}  // namespace

WifiSetup::WifiSetup() : ca_len_(0), capturing_(false), runtime_wifi_(false) {
  memset(&sec_, 0, sizeof sec_);
}

bool WifiSetup::set_ssid(const char* value) {
  size_t n = strlen(value);
  if (n == 0 || n > 32) return false;
  for (size_t i = 0; i < n; ++i) {
    unsigned char ch = static_cast<unsigned char>(value[i]);
    if (ch < 0x20 || ch == 0x7f) return false;
  }
  if (!copy_text(sec_.ssid, sizeof sec_.ssid, value)) return false;
  sec_.has_ssid = true;
  return true;
}

bool WifiSetup::set_pass(const char* value) {
  if (!printable(value, 0, 64, true)) return false;
  if (!copy_text(sec_.pass, sizeof sec_.pass, value)) return false;
  sec_.has_pass = true;
  return true;
}

bool WifiSetup::set_url(const char* value) {
  if (!url_ok(value) || !copy_text(sec_.url, sizeof sec_.url, value)) return false;
  sec_.has_url = true;
  return true;
}

bool WifiSetup::set_token(const char* value) {
  if (!printable(value, 16, 96, false) || !copy_text(sec_.token, sizeof sec_.token, value)) {
    return false;
  }
  sec_.has_token = true;
  return true;
}

bool WifiSetup::ready() const {
  return sec_.has_ssid && sec_.has_url && sec_.has_token && sec_.has_ca;
}

SetupResult WifiSetup::append_ca(const char* line) {
  if (!pem_line(line)) {
    capturing_ = false;
    ca_len_ = 0;
    return done("WERR ca", false);
  }
  size_t n = strlen(line);
  if (ca_len_ + n + 1 >= sizeof sec_.ca) {
    capturing_ = false;
    ca_len_ = 0;
    sec_.has_ca = false;
    return done("WERR ca", false);
  }
  memcpy(sec_.ca + ca_len_, line, n);
  ca_len_ += n;
  sec_.ca[ca_len_++] = '\n';
  sec_.ca[ca_len_] = '\0';
  return done("WOK ca-line", false);
}

SetupResult WifiSetup::finish_ca() {
  capturing_ = false;
  if (strstr(sec_.ca, "BEGIN CERTIFICATE") == nullptr ||
      strstr(sec_.ca, "END CERTIFICATE") == nullptr) {
    ca_len_ = 0;
    sec_.ca[0] = '\0';
    sec_.has_ca = false;
    return done("WERR ca", false);
  }
  sec_.has_ca = true;
  return done("WOK ca", false);
}

void WifiSetup::load_stored(const WifiSecrets& incoming) {
  if (incoming.has_ssid) set_ssid(incoming.ssid);
  if (incoming.has_pass) set_pass(incoming.pass);
  if (incoming.has_url) set_url(incoming.url);
  if (incoming.has_token) set_token(incoming.token);
  if (incoming.has_ca && strstr(incoming.ca, "BEGIN CERTIFICATE") != nullptr &&
      strstr(incoming.ca, "END CERTIFICATE") != nullptr) {
    if (copy_text(sec_.ca, sizeof sec_.ca, incoming.ca)) {
      ca_len_ = strlen(sec_.ca);
      sec_.has_ca = true;
    }
  }
  capturing_ = false;
  runtime_wifi_ = false;
}

SetupResult WifiSetup::handle(const char* line) {
  if (line == nullptr) return done("WERR line", false);
  if (capturing_) {
    if (strcmp(line, "WCFG ca-end") == 0) return finish_ca();
    if (strncmp(line, "WCFG ", 5) == 0) {
      capturing_ = false;
      ca_len_ = 0;
      sec_.ca[0] = '\0';
      sec_.has_ca = false;
      return done("WERR ca", false);
    }
    return append_ca(line);
  }
  if (strcmp(line, "WCFG mode usb") == 0) {
    runtime_wifi_ = false;
    return done("WOK mode usb", false);
  }
  if (strcmp(line, "WCFG mode wifi") == 0) {
    if (!ready()) return done("WERR need", false);
    runtime_wifi_ = true;
    return done("WOK mode wifi", false);
  }
  if (strcmp(line, "WCFG join") == 0) {
    if (!sec_.has_ssid) return done("WERR need", false);
    runtime_wifi_ = true;
    return done("WOK join", false);
  }
  if (strcmp(line, "WCFG ca-begin") == 0) {
    capturing_ = true;
    ca_len_ = 0;
    sec_.ca[0] = '\0';
    sec_.has_ca = false;
    return done("WOK ca-begin", false);
  }
  if (strcmp(line, "WCFG save") == 0) return done("WOK saved", true);
  if (strcmp(line, "WCFG show") == 0) {
    char text[96];
    snprintf(text, sizeof text, "WSTAT mode=%s ssid=%d url=%d token=%d ca=%d",
             runtime_wifi_ ? "wifi" : "usb", sec_.has_ssid ? 1 : 0, sec_.has_url ? 1 : 0,
             sec_.has_token ? 1 : 0, sec_.has_ca ? 1 : 0);
    return done(text, false);
  }
  const char* rest = nullptr;
  if (take_prefix(line, "WCFG ssid ", &rest)) {
    return set_ssid(rest) ? done("WOK ssid", false) : done("WERR line", false);
  }
  if (take_prefix(line, "WCFG pass ", &rest)) {
    return set_pass(rest) ? done("WOK pass", false) : done("WERR line", false);
  }
  if (strcmp(line, "WCFG pass") == 0) {
    return set_pass("") ? done("WOK pass", false) : done("WERR line", false);
  }
  if (take_prefix(line, "WCFG url ", &rest)) {
    return set_url(rest) ? done("WOK url", false) : done("WERR url", false);
  }
  if (take_prefix(line, "WCFG token ", &rest)) {
    return set_token(rest) ? done("WOK token", false) : done("WERR token", false);
  }
  return done("WERR line", false);
}

bool WifiSetup::wifi_runtime() const { return runtime_wifi_; }

bool WifiSetup::configured() const { return ready(); }

bool WifiSetup::capturing() const { return capturing_; }

const WifiSecrets& WifiSetup::secrets() const { return sec_; }

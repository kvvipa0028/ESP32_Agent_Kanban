#include "wifi_link.h"

#include <WiFi.h>
#include <WiFiClientSecure.h>
#include <HTTPClient.h>
#include <Preferences.h>

#include <stdio.h>
#include <string.h>
#include <time.h>

#include "relay_decode.h"

namespace {

WifiSetup* g_setup = nullptr;
SemaphoreHandle_t g_cfg = nullptr;
SemaphoreHandle_t g_mail = nullptr;
RelayKind g_kind = RelayKind::Timeout;
uint16_t g_snap_len = 0;
char g_snap[1025];
bool g_ready = false;
WifiSecrets g_sec;
WifiFace g_face = WifiFace::Down;
char g_face_ssid[33];

void publish_face(WifiFace face, const char* ssid) {
  if (g_cfg == nullptr || xSemaphoreTake(g_cfg, portMAX_DELAY) != pdTRUE) return;
  g_face = face;
  g_face_ssid[0] = '\0';
  if (face == WifiFace::Up && ssid != nullptr && ssid[0] != '\0') {
    strncpy(g_face_ssid, ssid, sizeof g_face_ssid - 1);
    g_face_ssid[sizeof g_face_ssid - 1] = '\0';
  }
  xSemaphoreGive(g_cfg);
}

void post_mail(RelayKind kind, const char* snap, size_t snap_len) {
  if (g_mail == nullptr) return;
  if (xSemaphoreTake(g_mail, portMAX_DELAY) != pdTRUE) return;
  g_kind = kind;
  g_snap_len = 0;
  g_snap[0] = '\0';
  if (snap != nullptr && snap_len > 0 && snap_len < sizeof g_snap) {
    memcpy(g_snap, snap, snap_len);
    g_snap[snap_len] = '\0';
    g_snap_len = static_cast<uint16_t>(snap_len);
  }
  g_ready = true;
  xSemaphoreGive(g_mail);
}

bool clock_ready() {
  time_t wall = 0;
  time(&wall);
  return wall >= 1700000000;
}

void copy_string(char* dst, size_t cap, const String& value, bool* present) {
  size_t n = value.length();
  if (n == 0 || n + 1 > cap) {
    dst[0] = '\0';
    *present = false;
    return;
  }
  memcpy(dst, value.c_str(), n + 1);
  *present = true;
}

void poll_once(WiFiClientSecure* client, HTTPClient* http, bool* begun, char* begun_url) {
  if (!clock_ready()) {
    // 没有可信时间就不能校验证书，也不能改走明文。
    post_mail(RelayKind::Tls, nullptr, 0);
    return;
  }
  if (!*begun || strcmp(begun_url, g_sec.url) != 0) {
    http->end();
    client->setCACert(g_sec.ca);
    client->setHandshakeTimeout(4);
    if (!http->begin(*client, g_sec.url)) {
      post_mail(RelayKind::Tls, nullptr, 0);
      *begun = false;
      return;
    }
    http->setReuse(true);
    http->setTimeout(4000);
    http->setConnectTimeout(4000);
    http->setFollowRedirects(HTTPC_DISABLE_FOLLOW_REDIRECTS);
    strncpy(begun_url, g_sec.url, 160);
    begun_url[160] = '\0';
    *begun = true;
  }
  char auth[120];
  snprintf(auth, sizeof auth, "Bearer %s", g_sec.token);
  http->addHeader("Authorization", auth);
  http->addHeader("Cache-Control", "no-store");
  http->addHeader("Accept", "application/json");
  memset(auth, 0, sizeof auth);
  int code = http->GET();
  if (code < 0) {
    char err[8];
    int ssl = client->lastError(err, sizeof err);
    http->end();
    *begun = false;
    post_mail(ssl != 0 ? RelayKind::Tls : RelayKind::Timeout, nullptr, 0);
    return;
  }
  int size = http->getSize();
  if (size > 2048) {
    http->end();
    *begun = false;
    post_mail(RelayKind::TooLarge, nullptr, 0);
    return;
  }
  if (size < 0) {
    http->end();
    *begun = false;
    post_mail(RelayKind::BadPayload, nullptr, 0);
    return;
  }
  String text = http->getString();
  if (text.length() > 2048) {
    http->end();
    *begun = false;
    post_mail(RelayKind::TooLarge, nullptr, 0);
    return;
  }
  char snap[1025];
  RelayPoll poll;
  decode_relay_http(code, text.c_str(), text.length(), snap, sizeof snap, &poll);
  post_mail(poll.kind, poll.snapshot, poll.snapshot_len);
}

void wait_wifi() {
  WiFi.mode(WIFI_STA);
  WiFi.persistent(false);
  WiFi.setAutoReconnect(false);
  if (WiFi.status() == WL_CONNECTED) return;
  WiFi.disconnect(false, false);
  vTaskDelay(pdMS_TO_TICKS(200));
  if (g_sec.pass[0] == '\0') WiFi.begin(g_sec.ssid);
  else WiFi.begin(g_sec.ssid, g_sec.pass);
  uint32_t started = millis();
  while (WiFi.status() != WL_CONNECTED && millis() - started < 12000) {
    vTaskDelay(pdMS_TO_TICKS(100));
  }
  if (WiFi.status() == WL_CONNECTED) {
    configTime(0, 0, "ntp.aliyun.com", "time.cloudflare.com", "pool.ntp.org");
    return;
  }
  WiFi.disconnect(false, false);
  vTaskDelay(pdMS_TO_TICKS(100));
  int found = WiFi.scanNetworks();
  bool seen = false;
  for (int i = 0; i < found; ++i) {
    if (WiFi.SSID(i) == g_sec.ssid) seen = true;
  }
  WiFi.scanDelete();
  Serial.print("WIFI status=");
  Serial.print(static_cast<int>(WiFi.status()));
  Serial.print(" ap=");
  Serial.println(seen ? "yes" : "no");
}

void task(void* unused) {
  (void)unused;
  WiFiClientSecure client;
  HTTPClient http;
  bool begun = false;
  char begun_url[161];
  begun_url[0] = '\0';
  bool ntp_ready = false;
  bool announced = false;
  for (;;) {
    bool enabled = false;
    if (g_cfg != nullptr && xSemaphoreTake(g_cfg, portMAX_DELAY) == pdTRUE) {
      enabled = g_setup != nullptr && g_setup->wifi_runtime();
      if (enabled) g_sec = g_setup->secrets();
      xSemaphoreGive(g_cfg);
    }
    bool relay_ready = g_sec.has_url && g_sec.has_token && g_sec.has_ca;
    if (!enabled || !g_sec.has_ssid) {
      publish_face(WifiFace::Down, nullptr);
      if (begun) {
        http.end();
        begun = false;
      }
      if (WiFi.status() == WL_CONNECTED) WiFi.disconnect(false);
      ntp_ready = false;
      vTaskDelay(pdMS_TO_TICKS(200));
      continue;
    }
    uint32_t started = millis();
    if (WiFi.status() == WL_CONNECTED) publish_face(WifiFace::Up, g_sec.ssid);
    else publish_face(WifiFace::Joining, nullptr);
    wait_wifi();
    if (WiFi.status() != WL_CONNECTED) {
      publish_face(WifiFace::Down, nullptr);
      if (announced || !relay_ready) Serial.println("WIFI down");
      announced = false;
      if (relay_ready) post_mail(RelayKind::Timeout, nullptr, 0);
    } else if (!relay_ready) {
      publish_face(WifiFace::Up, g_sec.ssid);
      if (!announced) {
        announced = true;
        Serial.print("WIFI ip=");
        Serial.println(WiFi.localIP());
      }
    } else {
      publish_face(WifiFace::Up, g_sec.ssid);
      if (!ntp_ready) {
        configTime(0, 0, "ntp.aliyun.com", "time.cloudflare.com", "pool.ntp.org");
        ntp_ready = true;
      }
      poll_once(&client, &http, &begun, begun_url);
    }
    uint32_t spent = millis() - started;
    if (spent < 2000) vTaskDelay(pdMS_TO_TICKS(2000 - spent));
  }
}

}  // namespace

void wifi_link_boot() {
  WiFi.persistent(false);
  WiFi.setAutoReconnect(false);
  WiFi.mode(WIFI_OFF);
}

void wifi_link_start(WifiSetup* setup) {
  g_setup = setup;
  if (g_cfg == nullptr) g_cfg = xSemaphoreCreateMutex();
  if (g_mail == nullptr) g_mail = xSemaphoreCreateMutex();
  xTaskCreatePinnedToCore(task, "dad-wifi", 20480, nullptr, 1, nullptr, 0);
}

void wifi_link_lock() {
  if (g_cfg != nullptr) xSemaphoreTake(g_cfg, portMAX_DELAY);
}

void wifi_link_unlock() {
  if (g_cfg != nullptr) xSemaphoreGive(g_cfg);
}

WifiFace wifi_link_face(char* ssid, size_t cap) {
  if (ssid != nullptr && cap > 0) ssid[0] = '\0';
  if (g_cfg == nullptr || xSemaphoreTake(g_cfg, portMAX_DELAY) != pdTRUE) return WifiFace::Down;
  WifiFace face = g_face;
  if (face == WifiFace::Up && ssid != nullptr && cap > 0) {
    strncpy(ssid, g_face_ssid, cap - 1);
    ssid[cap - 1] = '\0';
  }
  xSemaphoreGive(g_cfg);
  return face;
}

bool wifi_link_take(RelayPoll* out, char* snap, size_t cap) {
  if (out == nullptr || snap == nullptr || cap == 0 || g_mail == nullptr) return false;
  if (xSemaphoreTake(g_mail, 0) != pdTRUE) return false;
  bool ready = g_ready;
  if (ready) {
    out->kind = g_kind;
    out->snapshot = nullptr;
    out->snapshot_len = 0;
    if (g_snap_len > 0 && g_snap_len < cap) {
      memcpy(snap, g_snap, g_snap_len);
      snap[g_snap_len] = '\0';
      out->snapshot = snap;
      out->snapshot_len = g_snap_len;
    }
    g_ready = false;
  }
  xSemaphoreGive(g_mail);
  return ready;
}

bool wifi_nvs_load(WifiSecrets* out) {
  if (out == nullptr) return false;
  memset(out, 0, sizeof(*out));
  Preferences prefs;
  if (!prefs.begin("dadwifi", true)) return false;
  copy_string(out->ssid, sizeof out->ssid, prefs.getString("ssid", ""), &out->has_ssid);
  copy_string(out->pass, sizeof out->pass, prefs.getString("pass", ""), &out->has_pass);
  copy_string(out->url, sizeof out->url, prefs.getString("url", ""), &out->has_url);
  copy_string(out->token, sizeof out->token, prefs.getString("token", ""), &out->has_token);
  copy_string(out->ca, sizeof out->ca, prefs.getString("ca", ""), &out->has_ca);
  prefs.end();
  return true;
}

bool wifi_nvs_save(const WifiSecrets* incoming) {
  if (incoming == nullptr || incoming->ssid[0] == '\0') return false;
  Preferences prefs;
  if (!prefs.begin("dadwifi", false)) return false;
  prefs.remove("mode");
  bool ok = prefs.putString("ssid", incoming->ssid) == strlen(incoming->ssid);
  if (incoming->pass[0] == '\0') prefs.remove("pass");
  else ok = prefs.putString("pass", incoming->pass) == strlen(incoming->pass) && ok;
  ok = prefs.putString("url", incoming->url) == strlen(incoming->url) && ok;
  ok = prefs.putString("token", incoming->token) == strlen(incoming->token) && ok;
  ok = prefs.putString("ca", incoming->ca) == strlen(incoming->ca) && ok;
  prefs.end();
  return ok;
}

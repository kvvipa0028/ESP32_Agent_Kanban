#include "wifi_ble.h"

#include <BLEDevice.h>
#include <BLEServer.h>
#include <BLEUtils.h>

#include <atomic>
#include <stdio.h>
#include <string.h>

#include "wifi_link.h"

namespace {

constexpr char kBleName[] = "ESP_Codex_KANBan";
constexpr char kServiceUuid[] = "6b616e62-0001-4b4e-8a01-657370333273";
constexpr char kWriteUuid[] = "6b616e62-0002-4b4e-8a01-657370333273";
constexpr char kStatusUuid[] = "6b616e62-0003-4b4e-8a01-657370333273";

WifiSetup* g_setup = nullptr;
BLECharacteristic* g_status = nullptr;
char g_line[700];
size_t g_line_len = 0;
std::atomic<uint8_t> g_ble_face{static_cast<uint8_t>(BleFace::Off)};

class ServerCallbacks : public BLEServerCallbacks {
 public:
  void onConnect(BLEServer* server) override {
    (void)server;
    g_ble_face.store(static_cast<uint8_t>(BleFace::Connected));
  }

  void onDisconnect(BLEServer* server) override {
    (void)server;
    g_ble_face.store(static_cast<uint8_t>(BleFace::Advertising));
  }
};

ServerCallbacks g_server_callbacks;

void reply(const char* text) {
  if (g_status == nullptr || text == nullptr) return;
  g_status->setValue(text);
  g_status->notify();
}

void apply_line(const char* line) {
  static WifiSecrets saved;
  if (g_setup == nullptr || line == nullptr || line[0] == '\0') return;
  wifi_link_lock();
  SetupResult result = g_setup->handle(line);
  saved = g_setup->secrets();
  bool persist = result.persist;
  wifi_link_unlock();
  if (persist && !wifi_nvs_save(&saved)) {
    reply("WERR save");
    return;
  }
  reply(result.reply);
}

void consume(const uint8_t* data, size_t length) {
  for (size_t i = 0; i < length; ++i) {
    char ch = static_cast<char>(data[i]);
    if (ch == '\r') continue;
    if (ch != '\n') {
      if (g_line_len + 1 >= sizeof g_line) {
        g_line_len = 0;
        reply("WERR line");
        continue;
      }
      g_line[g_line_len++] = ch;
      continue;
    }
    g_line[g_line_len] = '\0';
    bool capture = g_setup != nullptr && g_setup->capturing();
    bool config = g_line_len >= 5 && memcmp(g_line, "WCFG ", 5) == 0;
    if (capture || config) apply_line(g_line);
    g_line_len = 0;
  }
}

class ProvCallbacks : public BLECharacteristicCallbacks {
 public:
  void onWrite(BLECharacteristic* characteristic) override {
    if (characteristic == nullptr || characteristic->getData() == nullptr) return;
    consume(characteristic->getData(), characteristic->getLength());
  }
};

ProvCallbacks g_callbacks;

}  // namespace

void ble_prov_start(WifiSetup* setup) {
  g_setup = setup;
  if (!BLEDevice::init(kBleName)) {
    Serial.println("WERR ble");
    return;
  }
  BLEDevice::setMTU(517);
  BLEServer* server = BLEDevice::createServer();
  if (server == nullptr) {
    Serial.println("WERR ble");
    return;
  }
  server->setCallbacks(&g_server_callbacks);
  server->advertiseOnDisconnect(true);
  BLEService* service = server->createService(kServiceUuid);
  if (service == nullptr) {
    Serial.println("WERR ble");
    return;
  }
  BLECharacteristic* incoming = service->createCharacteristic(
      kWriteUuid, BLECharacteristic::PROPERTY_WRITE | BLECharacteristic::PROPERTY_WRITE_NR);
  g_status = service->createCharacteristic(
      kStatusUuid, BLECharacteristic::PROPERTY_READ | BLECharacteristic::PROPERTY_NOTIFY);
  if (incoming == nullptr || g_status == nullptr) {
    Serial.println("WERR ble");
    return;
  }
  incoming->setCallbacks(&g_callbacks);
  g_status->setValue("WSTAT ble=1");
  service->start();
  BLEAdvertising* advertising = BLEDevice::getAdvertising();
  if (advertising == nullptr) {
    Serial.println("WERR ble");
    return;
  }
  advertising->addServiceUUID(kServiceUuid);
  advertising->setScanResponse(true);
  advertising->setName(kBleName);
  BLEDevice::startAdvertising();
  g_ble_face.store(static_cast<uint8_t>(BleFace::Advertising));
  Serial.println("BLE name=ESP_Codex_KANBan");
}

BleFace ble_link_face() {
  return static_cast<BleFace>(g_ble_face.load());
}

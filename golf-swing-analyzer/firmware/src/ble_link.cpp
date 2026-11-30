#include "ble_link.h"

#include <Arduino.h>
#include <NimBLEDevice.h>

#include <cstring>

#include "app_config.h"

namespace ble {
namespace {

NimBLEServer* g_server = nullptr;
NimBLECharacteristic* g_tx = nullptr;
volatile bool g_connected = false;
volatile bool g_just_connected = false;
volatile uint16_t g_mtu = 23;
uint8_t g_msg_id = 0;
QueueHandle_t g_cmds = nullptr;
constexpr size_t kCmdLen = 256;

class ServerCb : public NimBLEServerCallbacks {
  void onConnect(NimBLEServer*, ble_gap_conn_desc*) override {
    g_connected = true;
    g_just_connected = true;
  }
  void onDisconnect(NimBLEServer*) override {
    g_connected = false;
    g_mtu = 23;
    NimBLEDevice::startAdvertising();
  }
  void onMTUChange(uint16_t m, ble_gap_conn_desc*) override { g_mtu = m; }
};

class RxCb : public NimBLECharacteristicCallbacks {
  void onWrite(NimBLECharacteristic* c) override {
    NimBLEAttValue v = c->getValue();
    char cmd[kCmdLen];
    const size_t n = v.length() < kCmdLen - 1 ? v.length() : kCmdLen - 1;
    memcpy(cmd, v.data(), n);
    cmd[n] = 0;
    xQueueSend(g_cmds, cmd, 0);  // dropped if the queue is full
  }
};

}  // namespace

void begin(const char* name) {
  g_cmds = xQueueCreate(8, kCmdLen);
  NimBLEDevice::init(name);
  NimBLEDevice::setPower(ESP_PWR_LVL_P9);
  NimBLEDevice::setMTU(247);
  g_server = NimBLEDevice::createServer();
  g_server->setCallbacks(new ServerCb());
  NimBLEService* svc = g_server->createService(app::kSvcUuid);
  g_tx = svc->createCharacteristic(app::kTxUuid, NIMBLE_PROPERTY::NOTIFY);
  NimBLECharacteristic* rx = svc->createCharacteristic(app::kRxUuid, NIMBLE_PROPERTY::WRITE);
  rx->setCallbacks(new RxCb());
  svc->start();
  NimBLEAdvertising* adv = NimBLEDevice::getAdvertising();
  adv->addServiceUUID(app::kSvcUuid);
  adv->setScanResponse(true);
  adv->start();
}

bool connected() { return g_connected; }
uint16_t mtu() { return g_mtu; }

bool takeJustConnected() {
  if (!g_just_connected) return false;
  g_just_connected = false;
  return true;
}

bool send(const uint8_t* data, size_t len, uint8_t type) {
  if (!g_connected || !g_tx || g_tx->getSubscribedCount() == 0) return false;
  // messages come from the analysis task and the main loop: never interleave chunks
  static SemaphoreHandle_t mtx = xSemaphoreCreateMutex();
  if (xSemaphoreTake(mtx, pdMS_TO_TICKS(2000)) != pdTRUE) return false;
  struct Unlock {
    SemaphoreHandle_t m;
    ~Unlock() { xSemaphoreGive(m); }
  } unlock{mtx};
  // ATT payload = MTU - 3; our header takes 4 bytes. Android may negotiate up to
  // 517, so also cap at the frame buffer.
  uint8_t frame[256];
  size_t payload = (g_mtu > 3 + 4 + 16 ? g_mtu - 3 - 4 : 16);
  if (payload > sizeof(frame) - 4) payload = sizeof(frame) - 4;
  const uint8_t id = g_msg_id++;
  size_t off = 0;
  uint16_t chunk = 0;
  do {
    const size_t n = len - off < payload ? len - off : payload;
    const bool last = off + n >= len;
    const uint16_t c = chunk | (last ? 0x8000 : 0);
    frame[0] = id;
    frame[1] = type;
    frame[2] = c & 0xFF;
    frame[3] = c >> 8;
    memcpy(frame + 4, data + off, n);
    g_tx->setValue(frame, n + 4);
    g_tx->notify();
    off += n;
    ++chunk;
    if ((chunk & 3) == 0) delay(3);  // pace: let the BLE stack drain its buffers
    if (!g_connected) return false;
  } while (off < len);
  return true;
}

bool popCommand(char* buf, size_t len) {
  char cmd[kCmdLen];
  if (!g_cmds || xQueueReceive(g_cmds, cmd, 0) != pdTRUE) return false;
  strncpy(buf, cmd, len - 1);
  buf[len - 1] = 0;
  return true;
}

}  // namespace ble

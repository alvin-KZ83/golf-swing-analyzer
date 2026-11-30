// BLE GATT link to the web app (docs/03_interfaces.md, protocol v1).
// TX notifications carry framed messages; RX writes carry JSON commands, which
// are queued and handled from the main loop (never inside the BLE callback).
#pragma once

#include <cstddef>
#include <cstdint>

namespace ble {

void begin(const char* device_name);
bool connected();
uint16_t mtu();
// Sends one message (type 1 = JSON text, 2 = binary), split into chunks.
bool send(const uint8_t* data, size_t len, uint8_t type);
inline bool sendJson(const char* json, size_t len) {
  return send(reinterpret_cast<const uint8_t*>(json), len, 1);
}
// Pops the next received command (NUL-terminated) into buf. Returns false if none.
bool popCommand(char* buf, size_t len);
// True once after each new connection (to send hello + status).
bool takeJustConnected();

}  // namespace ble

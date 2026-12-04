// Board layer for the M5Stack StickS3 (M5Unified does power, display, keys and the PMIC).
#if !defined(GS_BOARD_P3)
#include <M5Unified.h>

#include "board.h"
#include "double_click.h"

namespace board {

void begin() {
  auto cfg = M5.config();
  M5.begin(cfg);  // also uploads the BMI270 configuration blob
  M5.BtnA.setHoldThresh(1000);
  M5.BtnB.setHoldThresh(1000);
  if (M5.getBoard() != m5::board_t::board_M5StickS3) Serial.println("warning: not a StickS3");
}

Keys pollKeys() {
  static keys::DoubleClick b2;  // KEY2: a double press switches the mode (docs/03 §6)
  M5.update();
  Keys k;
  k.a_click = M5.BtnA.wasClicked();
  k.a_hold = M5.BtnA.wasHold();
  const int b = b2.feed(millis(), M5.BtnB.wasClicked());
  k.b_click = b == keys::DoubleClick::Single;  // 0.5 s after the press, if no second press came
  k.b_double = b == keys::DoubleClick::Double;
  k.b_hold = M5.BtnB.wasHold();
  return k;
}

int batteryPercent() { return M5.Power.getBatteryLevel(); }
float batteryVolts() { return M5.Power.getBatteryVoltage() / 1000.0f; }
bool usbPower() { return M5.Power.isCharging(); }
bool charging() { return M5.Power.isCharging(); }
void setBrightness(uint8_t level) { M5.Display.setBrightness(level); }

void powerOff(bool) {
  M5.Power.powerOff();
  for (;;) delay(1000);
}

}  // namespace board
#endif

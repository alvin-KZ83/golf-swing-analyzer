// Board layer: what differs between the M5Stack StickS3 (development platform) and the
// GolfSense product board (docs/05_product_design.md). Build the product with -DGS_BOARD_P3
// (PlatformIO env "p3"); everything else in src/ is shared.
#pragma once

#include <cstdint>

#if defined(GS_BOARD_P3)
#include "imu_lsm6dsv320x.h"
using ImuDriver = Lsm6dsv320xFifo;
#else
#include "imu_bmi270.h"
using ImuDriver = Bmi270Fifo;
#endif

namespace board {

struct Keys {
  bool a_click = false, a_hold = false, b_click = false, b_hold = false;
#if !defined(GS_BOARD_P3)
  bool b_double = false;  // StickS3: KEY2 pressed twice (b_click then waits for the second press)
#endif
};

void begin();                 // power, display, keys; call before ui::begin()
Keys pollKeys();              // ~60 Hz, from the IMU task (the StickS3 shares I2C with the PMIC)
int batteryPercent();         // -1 unknown
float batteryVolts();         // 0 unknown
bool usbPower();
bool charging();
void setBrightness(uint8_t level);
// Off = deep sleep. Wakes on KEY1; on the product board also on motion (IMU INT2, which the
// IMU driver arms first). The StickS3 powers off through its PMIC.
[[noreturn]] void powerOff(bool wake_on_motion);

}  // namespace board

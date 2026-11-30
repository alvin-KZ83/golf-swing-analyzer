// Product-board pin map (docs/05_product_design.md §3.2; netlist hw/design.py).
#pragma once

namespace pins {
constexpr int kKey1 = 1, kKey2 = 2;            // to GND, internal pull-ups; RTC GPIOs (wake)
constexpr int kVbatAdc = 4;                     // 1 M / 1 M divider, ADC1
constexpr int kChgStat = 5;                     // low = charging (through D2), else pulled high
constexpr int kVbusDet = 6;                     // 100 k / 100 k from VBUS
constexpr int kLcdCs = 8, kLcdDc = 9, kLcdRst = 15, kLcdBl = 16, kLcdSck = 17, kLcdMosi = 18;
constexpr int kImuCs = 10, kImuMosi = 11, kImuSck = 12, kImuMiso = 13, kImuInt1 = 14, kImuInt2 = 21;
}  // namespace pins

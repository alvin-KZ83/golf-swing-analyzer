// Board layer for the GolfSense product board (docs/05_product_design.md v0.3).
#if defined(GS_BOARD_P3)
#include <Arduino.h>
#include <driver/rtc_io.h>
#include <esp_sleep.h>

#include "app_config.h"
#include "board.h"
#include "display.h"
#include "pins_p3.h"
// M5GFX ships every LovyanGFX panel driver but only includes the ones M5 boards use
#include <lgfx/v1/panel/Panel_ST7789.hpp>

namespace {

// ER-TFT1.14-2: 135 x 240 ST7789 on SPI2. 135x240 panels sit in the controller's 240x320 RAM
// at offset (52, 40) and need inversion, as on other 1.14" ST7789 modules [V: check on the panel].
class DisplayP3 : public lgfx::LGFX_Device {
 public:
  DisplayP3() {
    {
      auto c = bus_.config();
      c.spi_host = SPI2_HOST;
      c.spi_mode = 0;
      c.freq_write = 40000000;
      c.pin_sclk = pins::kLcdSck;
      c.pin_mosi = pins::kLcdMosi;
      c.pin_miso = -1;
      c.pin_dc = pins::kLcdDc;
      bus_.config(c);
      panel_.setBus(&bus_);
    }
    {
      auto c = panel_.config();
      c.pin_cs = pins::kLcdCs;
      c.pin_rst = pins::kLcdRst;
      c.panel_width = 135;
      c.panel_height = 240;
      c.offset_x = 52;
      c.offset_y = 40;
      c.invert = true;
      c.readable = false;
      panel_.config(c);
    }
    {
      // high-side P-MOSFET (Q2): gate low = backlight on -> inverted PWM
      auto c = light_.config();
      c.pin_bl = pins::kLcdBl;
      c.invert = true;
      c.freq = 12000;
      c.pwm_channel = 7;
      light_.config(c);
      panel_.setLight(&light_);
    }
    setPanel(&panel_);
  }

 private:
  lgfx::Panel_ST7789 panel_;
  lgfx::Bus_SPI bus_;
  lgfx::Light_PWM light_;
};
DisplayP3 g_display;

// debounced key with click / hold (1 s), sampled at ~60 Hz
struct Key {
  int pin;
  uint8_t stable = 0, count = 0;
  uint32_t down_ms = 0;
  bool held = false;
  void sample(bool& click, bool& hold) {
    const uint8_t raw = digitalRead(pin) == LOW;
    if (raw != stable) {
      if (++count >= 2) {  // 2 consecutive samples (~33 ms)
        stable = raw;
        count = 0;
        if (stable) {
          down_ms = millis();
          held = false;
        } else if (!held) {
          click = true;
        }
      }
    } else {
      count = 0;
    }
    if (stable && !held && millis() - down_ms >= 1000) {
      held = true;
      hold = true;
    }
  }
};
Key g_k1{pins::kKey1}, g_k2{pins::kKey2};

// LiPo open-circuit curve (V -> %), 3.40 V = empty (firmware cut-off)
const float kCurveV[] = {3.40f, 3.50f, 3.60f, 3.65f, 3.70f, 3.75f, 3.80f, 3.90f, 4.00f, 4.10f, 4.20f};
const int kCurveP[] = {0, 5, 12, 20, 30, 40, 50, 65, 80, 90, 100};

}  // namespace

lgfx::LGFX_Device& gsDisplay() { return g_display; }

namespace board {

void begin() {
  pinMode(pins::kKey1, INPUT_PULLUP);
  pinMode(pins::kKey2, INPUT_PULLUP);
  pinMode(pins::kChgStat, INPUT);   // external pull-up R10
  pinMode(pins::kVbusDet, INPUT);
  analogReadResolution(12);
  analogSetPinAttenuation(pins::kVbatAdc, ADC_11db);
  g_display.init();
  g_display.setBrightness(160);
}

Keys pollKeys() {
  Keys k;
  g_k1.sample(k.a_click, k.a_hold);
  g_k2.sample(k.b_click, k.b_hold);
  return k;
}

float batteryVolts() {
  uint32_t mv = 0;
  for (int i = 0; i < 8; ++i) mv += analogReadMilliVolts(pins::kVbatAdc);
  return mv / 8.0f * 2.0f / 1000.0f;   // 1 M / 1 M divider
}

int batteryPercent() {
  const float v = batteryVolts();
  if (v < 2.5f) return -1;             // no reading
  if (v <= kCurveV[0]) return 0;
  for (size_t i = 1; i < sizeof(kCurveV) / sizeof(kCurveV[0]); ++i)
    if (v <= kCurveV[i])
      return kCurveP[i - 1] + static_cast<int>((v - kCurveV[i - 1]) / (kCurveV[i] - kCurveV[i - 1]) *
                                               (kCurveP[i] - kCurveP[i - 1]));
  return 100;
}

bool usbPower() { return digitalRead(pins::kVbusDet) == HIGH; }
bool charging() { return digitalRead(pins::kChgStat) == LOW; }
void setBrightness(uint8_t level) { g_display.setBrightness(level); }

void powerOff(bool wake_on_motion) {
  g_display.setBrightness(0);
  g_display.sleep();
  // KEY1 (active low) on ext0; the IMU's INT2 (active high) on ext1
  rtc_gpio_pullup_en(static_cast<gpio_num_t>(pins::kKey1));
  esp_sleep_enable_ext0_wakeup(static_cast<gpio_num_t>(pins::kKey1), 0);
  if (wake_on_motion) esp_sleep_enable_ext1_wakeup(1ULL << pins::kImuInt2, ESP_EXT1_WAKEUP_ANY_HIGH);
  esp_deep_sleep_start();
}

}  // namespace board
#endif

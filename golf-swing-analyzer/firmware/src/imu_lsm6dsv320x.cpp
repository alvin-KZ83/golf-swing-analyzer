// LSM6DSV320X driver (product board). Register facts: lsm6dsv320x_regs.h (ST's driver header).
#if defined(GS_BOARD_P3)
#include "imu_lsm6dsv320x.h"

#include <Arduino.h>
#include <SPI.h>
#include <esp_timer.h>

#include "app_config.h"
#include "lsm6dsv320x_regs.h"
#include "pins_p3.h"

namespace R = lsm6dsv320x;

namespace {
SPIClass g_spi(HSPI);                                  // SPI3; the display has SPI2
const SPISettings kSpi(8000000, MSBFIRST, SPI_MODE3);  // 8 MHz, mode 3: fc(SPC) max 10 MHz [DS14623 Table 6]
}  // namespace

bool Lsm6dsv320xFifo::wr(uint8_t reg, uint8_t v) {
  g_spi.beginTransaction(kSpi);
  digitalWrite(pins::kImuCs, LOW);
  g_spi.transfer(reg & 0x7F);
  g_spi.transfer(v);
  digitalWrite(pins::kImuCs, HIGH);
  g_spi.endTransaction();
  return true;
}

bool Lsm6dsv320xFifo::rd(uint8_t reg, uint8_t* buf, size_t n) {
  g_spi.beginTransaction(kSpi);
  digitalWrite(pins::kImuCs, LOW);
  g_spi.transfer(reg | 0x80);  // bit 7 = read; CTRL3.if_inc auto-increments the address
  for (size_t i = 0; i < n; ++i) buf[i] = g_spi.transfer(0);
  digitalWrite(pins::kImuCs, HIGH);
  g_spi.endTransaction();
  return true;
}

bool Lsm6dsv320xFifo::begin() {
  pinMode(pins::kImuCs, OUTPUT);
  digitalWrite(pins::kImuCs, HIGH);
  pinMode(pins::kImuInt1, INPUT);
  pinMode(pins::kImuInt2, INPUT);
  g_spi.begin(pins::kImuSck, pins::kImuMiso, pins::kImuMosi, pins::kImuCs);
  uint8_t id = 0;
  rd(R::WHO_AM_I, &id, 1);
  if (id != R::ID) {
    err_ = "LSM6DSV320X not found (WHO_AM_I)";
    return false;
  }
  wr(R::CTRL3, 0x01);                         // sw_reset
  for (int i = 0; i < 50; ++i) {
    uint8_t c3 = 1;
    delay(1);
    rd(R::CTRL3, &c3, 1);
    if (!(c3 & 0x01)) break;
  }
  wr(R::CTRL3, (1 << 6) | (1 << 2));          // bdu, if_inc
  wr(R::CTRL6, static_cast<uint8_t>(R::GyroFs::Dps4000));             // fs_g, lpf1 default
  wr(R::CTRL8, static_cast<uint8_t>(R::AccFs::G16));                  // fs_xl
  wr(R::CTRL1, R::ODR_1920HZ | (R::MODE_HIGH_PERFORMANCE << 4));      // low-g accelerometer
  wr(R::CTRL2, R::ODR_1920HZ | (R::MODE_HIGH_PERFORMANCE << 4));      // gyroscope
  wr(R::CTRL1_XL_HG, static_cast<uint8_t>(R::HgFs::G320) |
                         (static_cast<uint8_t>(R::HgOdr::Hz1920) << 3) | (1 << 7));  // high-g + regout
  wr(R::FIFO_CTRL3, R::BDR_1920HZ | (R::BDR_1920HZ << 4));            // batch low-g + gyro
  wr(R::COUNTER_BDR_REG1, 1 << 3);                                     // xl_hg_batch_en
  wr(R::FIFO_CTRL4, R::FIFO_STREAM);                                   // continuous
  uint8_t chk = 0;
  rd(R::CTRL1_XL_HG, &chk, 1);
  if (chk != 0xAC) {
    err_ = "LSM6DSV320X configuration rejected";
    return false;
  }
  fifo_.reset();
  t0_us_ = last_poll_us_ = esp_timer_get_time();
  k_at_t0_ = k_ = 0;
  odr_ = app::kOdrNominal;
  return true;
}

void Lsm6dsv320xFifo::onSlot(const int16_t s[6], void* self) {
  auto* me = static_cast<Lsm6dsv320xFifo*>(self);
  me->sink_(me->k_++, s, me->ctx_);
  ++me->emitted_;
}

int Lsm6dsv320xFifo::poll(Sink sink, void* ctx) {
  uint8_t st[2];
  rd(R::FIFO_STATUS1, st, 2);
  const int rows = st[0] | ((st[1] & 0x01) << 8);
  const bool overrun = st[1] & (1 << 6);
  const int64_t now = esp_timer_get_time();
  if (overrun) {
    // rows were lost: estimate how many slots from the time since the last poll (SR-2 gap)
    const double expected = (now - last_poll_us_) * 1e-6 * odr_;
    const int lost = static_cast<int>(expected) - rows / 3;
    if (lost > 0) {
      k_ += lost;
      skipped_ += lost;
    }
    fifo_.reset();
  }
  last_poll_us_ = now;
  sink_ = sink;
  ctx_ = ctx;
  emitted_ = 0;
  uint8_t row[7];
  for (int i = 0; i < rows; ++i) {
    rd(R::FIFO_DATA_OUT_TAG, row, 7);   // one row per transaction (burst wrap not confirmed)
    fifo_.push(row[0], row + 1, onSlot, this);
  }
  // sample rate against the ESP32 crystal (SR-4), after 2 s
  if (now - t0_us_ > 2000000) {
    odr_ = (k_ - k_at_t0_) / ((now - t0_us_) * 1e-6);
  }
  return emitted_;
}

bool Lsm6dsv320xFifo::armWakeOnMotion() {
  wr(R::FIFO_CTRL4, 0x00);                    // FIFO bypass
  wr(R::CTRL2, 0x00);                         // gyroscope off
  wr(R::CTRL1_XL_HG, 0x00);                   // high-g off
  wr(R::CTRL8, static_cast<uint8_t>(R::AccFs::G2));
  // Low-power mode 1 at 15 Hz: ~7.5 uA, interpolated from DS14623 Table 4 (4.5 uA at 1.875 Hz, 18 uA
  // at 60 Hz). v0.4 used high-performance mode here (~200 uA, ~40 days standby instead of ~8 months).
  wr(R::CTRL1, R::ODR_15HZ | (R::MODE_LOW_POWER_1 << 4));
  wr(R::WAKE_UP_DUR, 0x00);
  // Threshold = WK_THS x weight; the weight is set in INACTIVITY_DUR, not by the full scale
  // (DS14623 Table 161). v0.4 assumed FS/64, so its 4 LSB was 31 mg, not the intended 125 mg.
  uint8_t inact = 0;
  rd(R::INACTIVITY_DUR, &inact, 1);
  wr(R::INACTIVITY_DUR, static_cast<uint8_t>((inact & ~0x70) | (R::WU_THS_W_31MG << 4)));
  wr(R::WAKE_UP_THS, 0x04);                   // 4 x 31.25 mg = 125 mg
  wr(R::TAP_CFG0, 0x00);                      // slope filter (SLOPE_FDS = 0)
  wr(R::FUNCTIONS_ENABLE, 1 << 7);            // interrupts_enable
  wr(R::MD2_CFG, 1 << 5);                     // int2_wu
  return true;
}
#endif

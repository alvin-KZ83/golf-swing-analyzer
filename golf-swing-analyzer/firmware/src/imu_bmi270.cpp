// StickS3 only (the product board uses imu_lsm6dsv320x.cpp)
#if !defined(GS_BOARD_P3)
#include "imu_bmi270.h"

#include <M5Unified.h>
#include <esp_timer.h>

#include "app_config.h"

namespace {
// BMI270 registers (datasheet section 5.2)
constexpr uint8_t REG_CHIP_ID = 0x00;      // = 0x24
constexpr uint8_t REG_ERR = 0x02;
constexpr uint8_t REG_FIFO_LENGTH_0 = 0x24;
constexpr uint8_t REG_FIFO_DATA = 0x26;
constexpr uint8_t REG_ACC_CONF = 0x40;
constexpr uint8_t REG_ACC_RANGE = 0x41;
constexpr uint8_t REG_GYR_CONF = 0x42;
constexpr uint8_t REG_GYR_RANGE = 0x43;
constexpr uint8_t REG_FIFO_CONFIG_0 = 0x48;
constexpr uint8_t REG_FIFO_CONFIG_1 = 0x49;
constexpr uint8_t REG_PWR_CONF = 0x7C;
constexpr uint8_t REG_PWR_CTRL = 0x7D;
constexpr uint8_t REG_CMD = 0x7E;

// ACC_CONF: odr 1600 Hz (0x0C) | bwp normal (0x2 << 4) | filter_perf (0x80)
constexpr uint8_t ACC_CONF_1600 = 0x80 | (0x2 << 4) | 0x0C;   // 0xAC
constexpr uint8_t ACC_RANGE_16G = 0x03;
// GYR_CONF: odr 1600 Hz (0x0C) | bwp normal (0x2 << 4) | noise_perf (0x40) | filter_perf (0x80)
constexpr uint8_t GYR_CONF_1600 = 0x80 | 0x40 | (0x2 << 4) | 0x0C;  // 0xEC
constexpr uint8_t GYR_RANGE_2000 = 0x00;
// FIFO_CONFIG_1: gyr_en (bit7) | acc_en (bit6) | header_en (bit4)
constexpr uint8_t FIFO_CFG1 = 0x80 | 0x40 | 0x10;  // 0xD0
// PWR_CTRL: temp_en (bit3) | acc_en (bit2) | gyr_en (bit1)
constexpr uint8_t PWR_CTRL_ON = 0x08 | 0x04 | 0x02;  // 0x0E
constexpr uint8_t CMD_FIFO_FLUSH = 0xB0;

// FIFO header bytes (datasheet 4.7.1)
constexpr uint8_t H_ACC_GYR = 0x8C;   // regular frame, gyro + accel (low 2 bits = INT tags)
constexpr uint8_t H_GYR = 0x88;
constexpr uint8_t H_ACC = 0x84;
constexpr uint8_t H_SKIP = 0x40;      // control: skipped frames (1 byte)
constexpr uint8_t H_TIME = 0x44;      // control: sensortime (3 bytes)
constexpr uint8_t H_CFG = 0x48;       // control: config change (4 bytes)
constexpr uint8_t H_EMPTY = 0x80;     // over-read / uninitialised

inline int16_t le16(const uint8_t* p) { return static_cast<int16_t>(p[0] | (p[1] << 8)); }
}  // namespace

bool Bmi270Fifo::wr(uint8_t reg, uint8_t v) {
  return M5.In_I2C.writeRegister8(app::kImuAddr, reg, v, app::kI2cHz);
}

bool Bmi270Fifo::rd(uint8_t reg, uint8_t* buf, size_t n) {
  return M5.In_I2C.readRegister(app::kImuAddr, reg, buf, n, app::kI2cHz);
}

bool Bmi270Fifo::begin() {
  uint8_t id = 0;
  if (!rd(REG_CHIP_ID, &id, 1) || id != 0x24) {
    err_ = "BMI270 not found (chip id)";
    return false;
  }
  bool ok = true;
  ok &= wr(REG_PWR_CONF, 0x00);  // advanced power save off (full-rate FIFO reads)
  delay(2);
  ok &= wr(REG_ACC_CONF, ACC_CONF_1600);
  ok &= wr(REG_ACC_RANGE, ACC_RANGE_16G);
  ok &= wr(REG_GYR_CONF, GYR_CONF_1600);
  ok &= wr(REG_GYR_RANGE, GYR_RANGE_2000);
  ok &= wr(REG_FIFO_CONFIG_0, 0x00);  // keep writing when full, no sensortime frame
  ok &= wr(REG_FIFO_CONFIG_1, FIFO_CFG1);
  ok &= wr(REG_PWR_CTRL, PWR_CTRL_ON);
  delay(50);                          // gyro start-up 45 ms (datasheet Table 3)
  ok &= wr(REG_CMD, CMD_FIFO_FLUSH);
  if (!ok) {
    err_ = "BMI270 register write failed";
    return false;
  }
  uint8_t chk[4] = {0};
  rd(REG_ACC_CONF, chk, 4);
  uint8_t e = 0;
  rd(REG_ERR, &e, 1);
  // ERR_REG: bit0 fatal_err, bits4..1 internal_err (datasheet 5.2.2); the
  // configuration itself is verified by reading the registers back
  if (chk[0] != ACC_CONF_1600 || chk[1] != ACC_RANGE_16G || chk[2] != GYR_CONF_1600 ||
      chk[3] != GYR_RANGE_2000 || (e & 0x1F)) {
    err_ = "BMI270 configuration rejected";
    return false;
  }
  carry_ = 0;
  k_ = 0;
  skipped_ = 0;
  t0_us_ = esp_timer_get_time();
  k_at_t0_ = 0;
  odr_ = app::kOdrNominal;
  return true;
}

int Bmi270Fifo::poll(Sink sink, void* ctx) {
  uint8_t lb[2];
  if (!rd(REG_FIFO_LENGTH_0, lb, 2)) return 0;
  const size_t len = static_cast<size_t>(lb[0] | ((lb[1] & 0x3F) << 8));
  if (len == 0) return 0;
  const size_t room = sizeof(buf_) - carry_;
  const size_t n = len < room ? len : room;
  if (!rd(REG_FIFO_DATA, buf_ + carry_, n)) return 0;
  const size_t total = carry_ + n;

  int frames = 0;
  size_t i = 0;
  while (i < total) {
    const uint8_t h = buf_[i];
    const uint8_t hm = h & 0xFC;  // drop the INT tag bits
    size_t need;
    if (hm == H_ACC_GYR) need = 13;
    else if (hm == H_GYR || hm == H_ACC) need = 7;
    else if (h == H_SKIP) need = 2;
    else if (h == H_TIME) need = 4;
    else if (h == H_CFG) need = 5;
    else if (h == H_EMPTY) { i = total; break; }  // nothing more this read
    else { ++i; continue; }                       // resync on an unknown byte
    if (i + need > total) break;                  // incomplete frame: keep for next read
    const uint8_t* p = buf_ + i + 1;
    if (hm == H_ACC_GYR) {
      // payload order: gyro x,y,z then accel x,y,z (datasheet 4.7.1)
      const int16_t s[6] = {le16(p), le16(p + 2), le16(p + 4), le16(p + 6), le16(p + 8), le16(p + 10)};
      sink(k_, s, ctx);
      ++k_;
      ++frames;
    } else if (h == H_SKIP) {
      k_ += p[0];  // lost frames: the index jumps so the analysis sees a gap
      skipped_ += p[0];
    }
    i += need;
  }
  carry_ = total - (i < total ? i : total);
  if (carry_) memmove(buf_, buf_ + (total - carry_), carry_);

  // sample-rate calibration against the ESP32 clock (SR-4)
  const int64_t now = esp_timer_get_time();
  const double el = (now - t0_us_) * 1e-6;
  if (el > 2.0) odr_ = (k_ - k_at_t0_) / el;
  return frames;
}
#endif

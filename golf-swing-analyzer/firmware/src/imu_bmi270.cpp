// StickS3 only (the product board uses imu_lsm6dsv320x.cpp)
#if !defined(GS_BOARD_P3)
#include "imu_bmi270.h"

#include <M5Unified.h>
#include <esp_timer.h>

#include "app_config.h"

using namespace bmi270;

bool Bmi270Fifo::wr(uint8_t reg, uint8_t v) {
  return M5.In_I2C.writeRegister8(app::kImuAddr, reg, v, app::kI2cHz);
}

bool Bmi270Fifo::rd(uint8_t reg, uint8_t* buf, size_t n) {
  return M5.In_I2C.readRegister(app::kImuAddr, reg, buf, n, app::kI2cHz);
}

bool Bmi270Fifo::readTemperature(float* deg_c) {
  uint8_t b[2] = {0, 0};
  if (!rd(0x22, b, 2)) return false;
  const int16_t raw = static_cast<int16_t>(b[0] | (b[1] << 8));
  if (raw == INT16_MIN) return false;
  *deg_c = 23.0f + raw / 512.0f;
  return true;
}

void Bmi270Fifo::restartTiming() {
  carry_ = 0;
  k_ = 0;
  t0_us_ = esp_timer_get_time();
  k_at_t0_ = 0;
  odr_ = odr_hz_;
  last_poll_us_ = 0;
}

bool Bmi270Fifo::begin() {
  uint8_t id = 0;
  if (!rd(REG_CHIP_ID, &id, 1) || id != CHIP_ID) {
    err_ = "BMI270 not found (chip id)";
    return false;
  }
  bool ok = true;
  ok &= wr(REG_PWR_CONF, PWR_CONF_OFF);  // advanced power save off (full-rate FIFO reads)
  delay(2);
  ok &= wr(REG_ACC_CONF, ACC_CONF_1600);
  ok &= wr(REG_ACC_RANGE, ACC_RANGE_16G);
  ok &= wr(REG_GYR_CONF, GYR_CONF_1600);
  ok &= wr(REG_GYR_RANGE, GYR_RANGE_2000);
  ok &= wr(REG_FIFO_CONFIG_0, FIFO_CFG0);  // keep writing when full, no sensortime frame
  ok &= wr(REG_FIFO_CONFIG_1, FIFO_CFG1);
  ok &= wr(REG_PWR_CTRL, PWR_CTRL_ON);
  delay(50);                               // gyro start-up 45 ms (datasheet Table 3)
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
  odr_hz_ = static_cast<int>(app::kOdrNominal);
  acc_conf_ = ACC_CONF_1600;
  gyr_conf_ = GYR_CONF_1600;
  skipped_ = 0;
  readConfig();  // full readback for the logs and the bench header (not fatal)
  resetStats();
  restartTiming();
  odr_ = app::kOdrNominal;
  return true;
}

bool Bmi270Fifo::setOdr(int hz) {
  const uint8_t code = odrCode(hz);
  if (!code) return false;
  acc_conf_ = accConf(code);
  gyr_conf_ = gyrConf(code);
  odr_hz_ = hz;
  bool ok = wr(REG_ACC_CONF, acc_conf_);
  ok &= wr(REG_GYR_CONF, gyr_conf_);
  delay(5);
  ok &= wr(REG_CMD, CMD_FIFO_FLUSH);
  if (!ok) ++i2c_fail_;
  restartTiming();
  return ok;
}

bool Bmi270Fifo::readConfig() {
  bool ok = true;
  for (size_t i = 0; i < kNumReadback; ++i) {
    uint8_t v = 0;
    if (!rd(kReadback[i], &v, 1)) {
      ++i2c_fail_;
      ok = false;
    }
    cfg_[i] = v;
  }
  cfg_ok_ = ok && configMatches(cfg_, acc_conf_, gyr_conf_);
  return cfg_ok_;
}

uint8_t Bmi270Fifo::initStatus() const {
  for (size_t i = 0; i < kNumReadback; ++i)
    if (kReadback[i] == REG_INTERNAL_STATUS) return cfg_[i] & 0x0F;
  return 0;
}

void Bmi270Fifo::resetStats() {
  fifo_hwm_ = 0;
  poll_gap_max_us_ = 0;
  last_poll_us_ = 0;
}

int Bmi270Fifo::poll(Sink sink, void* ctx) {
  const int64_t t = esp_timer_get_time();
  if (last_poll_us_ && t - last_poll_us_ > poll_gap_max_us_)
    poll_gap_max_us_ = static_cast<uint32_t>(t - last_poll_us_);
  last_poll_us_ = t;
  last_ = PollInfo{};
  last_.t_us = t;
  last_.k_end = k_;

  uint8_t lb[2];
  if (!rd(REG_FIFO_LENGTH_0, lb, 2)) {
    ++i2c_fail_;
    last_.flags = 1;
    return 0;
  }
  const size_t len = static_cast<size_t>(lb[0] | ((lb[1] & 0x3F) << 8));
  last_.fifo_bytes = static_cast<uint16_t>(len);
  if (len > fifo_hwm_) fifo_hwm_ = static_cast<uint16_t>(len);
  if (len == 0) return 0;
  const size_t room = sizeof(buf_) - carry_;
  const size_t n = len < room ? len : room;
  if (!rd(REG_FIFO_DATA, buf_ + carry_, n)) {
    ++i2c_fail_;  // these bytes are lost and k does not advance (docs/06 §2.3)
    last_.flags = 1;
    return 0;
  }
  const size_t total = carry_ + n;

  const ParseResult r =
      parseFifo(buf_, total, k_, [&](int32_t k, const int16_t s[6]) { sink(k, s, ctx); });
  skipped_ += r.skipped;
  junk_ += r.junk;
  carry_ = total - r.used;
  if (carry_) memmove(buf_, buf_ + r.used, carry_);
  last_.frames = static_cast<uint16_t>(r.frames);
  last_.k_end = k_;

  // sample-rate calibration against the ESP32 clock (SR-4)
  const int64_t now = esp_timer_get_time();
  const double el = (now - t0_us_) * 1e-6;
  if (el > 2.0) odr_ = (k_ - k_at_t0_) / el;
  return r.frames;
}
#endif

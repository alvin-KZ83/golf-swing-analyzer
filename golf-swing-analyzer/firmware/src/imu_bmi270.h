// BMI270 FIFO driver at 1600 Hz (register-level, on top of M5Unified's I2C).
//
// M5.begin() already uploads the BMI270 configuration blob (M5Unified
// BMI270_Class). This driver then sets the rate, range and FIFO registers from
// datasheet BST-BMI270-DS000-07 (docs/sources.md S3) and streams header-mode frames.
// Registers, the FIFO parser and the readback check live in bmi270_fifo.h (host-tested).
#pragma once

#include <cstddef>
#include <cstdint>

#include "bmi270_fifo.h"

class Bmi270Fifo {
 public:
  using Sink = void (*)(int32_t k, const int16_t s[6], void* ctx);

  // Configure: +-2000 dps / +-16 g, 1600 Hz, performance filters, FIFO header mode.
  bool begin();
  // Read whatever the FIFO holds, call sink(k, sample) per frame. Returns frames read.
  int poll(Sink sink, void* ctx);
  // Sample rate measured against the ESP32 crystal (SR-4); nominal until 2 s of data.
  double measuredOdr() const { return odr_; }
  uint32_t skippedFrames() const { return skipped_; }
  int32_t sampleIndex() const { return k_; }
  const char* lastError() const { return err_; }

  // ---- P0 diagnostics and bench support (docs/06_benchmark.md §6, brief §3 and §6.1)
  // Bench rates 200 / 400 / 800 / 1600 Hz (both sensors). Flushes the FIFO and restarts k and
  // the rate measurement. Swings always run at 1600 Hz (SR-1).
  bool setOdr(int hz);
  int odrHz() const { return odr_hz_; }
  // Read back every configuration register (bmi270::kReadback). Not fatal: begin() keeps its
  // own check of ACC/GYR_CONF, the ranges and ERR_REG. True if all compared registers match.
  bool readConfig();
  bool configOk() const { return cfg_ok_; }
  const uint8_t* config() const { return cfg_; }   // kNumReadback bytes, from readConfig()
  void configString(char* buf, size_t len) const { bmi270::configString(cfg_, buf, len); }
  uint8_t initStatus() const;                      // INTERNAL_STATUS bits 3..0
  // Maxima since begin() or the last resetStats(); the counters below run since begin().
  void resetStats();
  uint16_t fifoHighWater() const { return fifo_hwm_; }
  uint32_t maxPollGapUs() const { return poll_gap_max_us_; }
  uint32_t i2cFailures() const { return i2c_fail_; }
  uint32_t junkBytes() const { return junk_; }     // bytes stepped over to resync (lost)
  const bmi270::PollInfo& lastPoll() const { return last_; }
  // Temperature sensor next to the gyro (TEMPERATURE_0/1, 0x22-0x23): 23 degC + raw / 512.
  // False if the read failed or the sensor has no value yet (raw 0x8000).
  bool readTemperature(float* deg_c);

 private:
  bool wr(uint8_t reg, uint8_t v);
  bool rd(uint8_t reg, uint8_t* buf, size_t n);
  void restartTiming();

  uint8_t buf_[2048 + 32];
  size_t carry_ = 0;      // bytes of an incomplete frame kept from the last read
  int32_t k_ = 0;         // sample index, including skipped frames
  uint32_t skipped_ = 0;
  int64_t t0_us_ = 0;
  int32_t k_at_t0_ = 0;
  double odr_ = 1600.0;
  const char* err_ = "";

  int odr_hz_ = 1600;
  uint8_t acc_conf_ = bmi270::ACC_CONF_1600, gyr_conf_ = bmi270::GYR_CONF_1600;
  uint8_t cfg_[bmi270::kNumReadback] = {0};
  bool cfg_ok_ = false;
  uint32_t i2c_fail_ = 0, junk_ = 0, poll_gap_max_us_ = 0;
  uint16_t fifo_hwm_ = 0;
  int64_t last_poll_us_ = 0;
  bmi270::PollInfo last_;
};

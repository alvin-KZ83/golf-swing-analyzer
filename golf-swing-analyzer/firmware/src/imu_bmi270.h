// BMI270 FIFO driver at 1600 Hz (register-level, on top of M5Unified's I2C).
//
// M5.begin() already uploads the BMI270 configuration blob (M5Unified
// BMI270_Class). This driver then sets the rate, range and FIFO registers from
// datasheet BST-BMI270-DS000-07 (docs/sources.md S3) and streams header-mode frames.
#pragma once

#include <cstddef>
#include <cstdint>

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

 private:
  bool wr(uint8_t reg, uint8_t v);
  bool rd(uint8_t reg, uint8_t* buf, size_t n);

  uint8_t buf_[2048 + 32];
  size_t carry_ = 0;      // bytes of an incomplete frame kept from the last read
  int32_t k_ = 0;         // sample index, including skipped frames
  uint32_t skipped_ = 0;
  int64_t t0_us_ = 0;
  int32_t k_at_t0_ = 0;
  double odr_ = 1600.0;
  const char* err_ = "";
};

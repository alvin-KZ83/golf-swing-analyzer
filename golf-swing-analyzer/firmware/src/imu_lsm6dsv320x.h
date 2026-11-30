// LSM6DSV320X FIFO driver for the product board (SPI, 1.92 kHz, gyro +-4000 dps,
// accelerometers +-16 g and +-320 g merged by Lsm6FifoAssembler). Same interface as
// Bmi270Fifo, so main.cpp uses either through board.h's ImuDriver.
#pragma once

#include <cstddef>
#include <cstdint>

#include "lsm6_fifo.h"

class Lsm6dsv320xFifo {
 public:
  using Sink = void (*)(int32_t k, const int16_t s[6], void* ctx);

  bool begin();
  int poll(Sink sink, void* ctx);
  // Low-power wake-on-motion on INT2 for deep sleep (accelerometer only, 30 Hz, +-2 g).
  bool armWakeOnMotion();
  double measuredOdr() const { return odr_; }
  uint32_t skippedFrames() const { return skipped_; }
  int32_t sampleIndex() const { return k_; }
  const char* lastError() const { return err_; }

 private:
  bool wr(uint8_t reg, uint8_t v);
  bool rd(uint8_t reg, uint8_t* buf, size_t n);
  static void onSlot(const int16_t s[6], void* self);

  Lsm6FifoAssembler fifo_;
  Sink sink_ = nullptr;
  void* ctx_ = nullptr;
  int emitted_ = 0;
  int32_t k_ = 0;
  uint32_t skipped_ = 0;
  int64_t t0_us_ = 0, last_poll_us_ = 0;
  int32_t k_at_t0_ = 0;
  double odr_ = 1920.0;
  const char* err_ = "";
};

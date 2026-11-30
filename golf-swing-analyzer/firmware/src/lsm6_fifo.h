// LSM6DSV320X FIFO rows -> the 6-axis samples the capture and analysis use.
// Pure C++17 (no Arduino), so it is unit-tested on the PC (test_host/lsm6_fifo_test.cpp).
//
// The IMU batches three channels at the same rate (1.92 kHz): gyroscope, low-g accelerometer
// (+-16 g) and high-g accelerometer (+-320 g). Each FIFO row is a tag byte (tag_sensor b3-7,
// tag_cnt b1-2) and 6 data bytes (x, y, z little-endian). Rows with the same tag_cnt belong
// to the same time slot (lsm6dsv320x_regs.h).
//
// Output per slot: gyro raw (140 mdps/LSB) and one merged accelerometer at kOutLsbPerG:
// per axis the low-g value unless it is near its +-16 g limit, then the high-g value. So the
// analysis sees +-320 g with low-g precision in normal motion (as the simulator models it).
#pragma once

#include <cstdint>

class Lsm6FifoAssembler {
 public:
  static constexpr double kOutLsbPerG = 100.0;           // +-327 g fits in int16
  static constexpr int16_t kLowGLimit = 31744;           // 15.5 g of the 16 g range (raw)
  static constexpr double kLowGPerLsb = 0.488e-3;        // g/LSB at +-16 g
  static constexpr double kHighGPerLsb = 10.417e-3;      // g/LSB at +-320 g
  using Sink = void (*)(const int16_t s[6], void* ctx);

  // Feed one row (tag byte as read from FIFO_DATA_OUT_TAG, then its 6 data bytes).
  void push(uint8_t tag_byte, const uint8_t data[6], Sink sink, void* ctx);
  // Emit a slot that is still open (e.g. at the end of a read burst it is NOT called:
  // a slot may continue in the next burst). Use when the stream stops.
  void flush(Sink sink, void* ctx);
  void reset();

  uint32_t slots() const { return slots_; }
  uint32_t partialSlots() const { return partial_; }      // a channel was missing: last value reused
  uint32_t unknownTags() const { return unknown_; }

  static int16_t mergeAxis(int16_t low_g, int16_t high_g);

 private:
  void emit(Sink sink, void* ctx);

  int cnt_ = -1;                    // tag_cnt of the open slot, -1 = none
  bool emitted_ = false;            // the open slot was already emitted (all channels arrived)
  bool have_g_ = false, have_xl_ = false, have_hg_ = false;
  int16_t g_[3] = {0, 0, 0}, xl_[3] = {0, 0, 0}, hg_[3] = {0, 0, 0};
  bool ever_g_ = false, ever_xl_ = false, ever_hg_ = false;
  uint32_t slots_ = 0, partial_ = 0, unknown_ = 0;
};

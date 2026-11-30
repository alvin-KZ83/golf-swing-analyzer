// Pure parts of the BMI270 driver (no Arduino): registers, bench ODR codes, the FIFO
// header-mode parser and the configuration readback check. Header-only, so that
// imu_bmi270.cpp (StickS3 build) and the host test test_host/bmi270_test.cpp share it
// and the p3 build compiles nothing new.
// Register values: BMI270 datasheet BST-BMI270-DS000-07 (docs/sources.md S3), section 5.2.
#pragma once

#include <cstddef>
#include <cstdint>
#include <cstdio>

namespace bmi270 {

constexpr uint8_t REG_CHIP_ID = 0x00;          // = 0x24
constexpr uint8_t REG_ERR = 0x02;
constexpr uint8_t REG_INTERNAL_STATUS = 0x21;  // bits 3..0 "message": config blob status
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

constexpr uint8_t CHIP_ID = 0x24;
// ACC_CONF: odr (bits 3..0) | bwp normal (0x2 << 4) | filter_perf (0x80)
constexpr uint8_t ACC_CONF_1600 = 0x80 | (0x2 << 4) | 0x0C;   // 0xAC
constexpr uint8_t ACC_RANGE_16G = 0x03;
// GYR_CONF: odr (bits 3..0) | bwp normal (0x2 << 4) | noise_perf (0x40) | filter_perf (0x80)
constexpr uint8_t GYR_CONF_1600 = 0x80 | 0x40 | (0x2 << 4) | 0x0C;  // 0xEC
constexpr uint8_t GYR_RANGE_2000 = 0x00;
constexpr uint8_t FIFO_CFG0 = 0x00;  // keep writing when full, no sensortime frame
// FIFO_CONFIG_1: gyr_en (bit7) | acc_en (bit6) | header_en (bit4)
constexpr uint8_t FIFO_CFG1 = 0x80 | 0x40 | 0x10;  // 0xD0
constexpr uint8_t PWR_CONF_OFF = 0x00;             // advanced power save off
// PWR_CTRL: temp_en (bit3) | acc_en (bit2) | gyr_en (bit1)
constexpr uint8_t PWR_CTRL_ON = 0x08 | 0x04 | 0x02;  // 0x0E
constexpr uint8_t CMD_FIFO_FLUSH = 0xB0;

// ODR code (ACC_CONF / GYR_CONF bits 3..0) for the bench rates. Datasheet 5.2: 0x08 = 100 Hz
// and each step doubles the rate, so 0x0C = 1600 Hz (the value used since v0.1). The
// register readback is the guard. 0 = not a bench rate.
constexpr uint8_t odrCode(int hz) {
  return hz == 200 ? 0x09 : hz == 400 ? 0x0A : hz == 800 ? 0x0B : hz == 1600 ? 0x0C : 0;
}
constexpr uint8_t accConf(uint8_t odr_code) { return (ACC_CONF_1600 & 0xF0) | odr_code; }
constexpr uint8_t gyrConf(uint8_t odr_code) { return (GYR_CONF_1600 & 0xF0) | odr_code; }

// FIFO header bytes (datasheet 4.7.1)
constexpr uint8_t H_ACC_GYR = 0x8C;   // regular frame, gyro + accel (low 2 bits = INT tags)
constexpr uint8_t H_GYR = 0x88;
constexpr uint8_t H_ACC = 0x84;
constexpr uint8_t H_SKIP = 0x40;      // control: skipped frames (1 byte)
constexpr uint8_t H_TIME = 0x44;      // control: sensortime (3 bytes)
constexpr uint8_t H_CFG = 0x48;       // control: config change (4 bytes)
constexpr uint8_t H_EMPTY = 0x80;     // over-read / uninitialised

inline int16_t le16(const uint8_t* p) { return static_cast<int16_t>(p[0] | (p[1] << 8)); }

struct ParseResult {
  int frames = 0;         // regular gyro + accel frames passed to the sink
  size_t used = 0;        // bytes consumed; the rest is an incomplete frame to carry over
  uint32_t skipped = 0;   // frames the sensor reported lost (skip frames); k advanced by these
  uint32_t junk = 0;      // unknown bytes stepped over to resync (lost data; k NOT advanced)
  uint32_t partial = 0;   // gyro-only or accel-only frames (no sample delivered)
};

// Parse header-mode FIFO bytes. Each regular frame gets the next sample index k; a skip
// frame advances k by the number of frames lost, so the analysis sees a gap.
// sink(k, s) gets s = {gx, gy, gz, ax, ay, az} in raw counts (payload order, datasheet 4.7.1).
template <typename Sink>
ParseResult parseFifo(const uint8_t* buf, size_t total, int32_t& k, Sink&& sink) {
  ParseResult r;
  size_t i = 0;
  while (i < total) {
    const uint8_t h = buf[i];
    const uint8_t hm = h & 0xFC;  // drop the INT tag bits
    size_t need;
    if (hm == H_ACC_GYR) need = 13;
    else if (hm == H_GYR || hm == H_ACC) need = 7;
    else if (h == H_SKIP) need = 2;
    else if (h == H_TIME) need = 4;
    else if (h == H_CFG) need = 5;
    else if (h == H_EMPTY) { i = total; break; }    // nothing more this read
    else { ++i; ++r.junk; continue; }               // resync on an unknown byte
    if (i + need > total) break;                    // incomplete frame: keep for next read
    const uint8_t* p = buf + i + 1;
    if (hm == H_ACC_GYR) {
      const int16_t s[6] = {le16(p), le16(p + 2), le16(p + 4), le16(p + 6), le16(p + 8), le16(p + 10)};
      sink(k, s);
      ++k;
      ++r.frames;
    } else if (hm == H_GYR || hm == H_ACC) {
      ++r.partial;
    } else if (h == H_SKIP) {
      k += p[0];
      r.skipped += p[0];
    }
    i += need;
  }
  r.used = i < total ? i : total;
  return r;
}

// ---- configuration readback (P0, docs/06_benchmark.md §2.2)
// Every register the driver writes, plus CHIP_ID, ERR_REG and INTERNAL_STATUS.
constexpr uint8_t kReadback[] = {REG_CHIP_ID,   REG_ERR,          REG_INTERNAL_STATUS, REG_ACC_CONF,
                                 REG_ACC_RANGE, REG_GYR_CONF,     REG_GYR_RANGE,       REG_FIFO_CONFIG_0,
                                 REG_FIFO_CONFIG_1, REG_PWR_CONF, REG_PWR_CTRL};
constexpr size_t kNumReadback = sizeof(kReadback) / sizeof(kReadback[0]);

// Expected value and the bits compared, per kReadback entry. INTERNAL_STATUS is reported, not
// compared: its "init_ok" code (0x01 in bits 3..0) is still to be checked against the
// datasheet (firmware/README.md, "to check first" #1).
struct Expect {
  uint8_t value, mask;
};
inline Expect expected(uint8_t reg, uint8_t acc_conf, uint8_t gyr_conf) {
  switch (reg) {
    case REG_CHIP_ID: return {CHIP_ID, 0xFF};
    case REG_ERR: return {0x00, 0x1F};             // fatal_err (bit0), internal_err (bits 4..1)
    case REG_ACC_CONF: return {acc_conf, 0xFF};
    case REG_ACC_RANGE: return {ACC_RANGE_16G, 0xFF};
    case REG_GYR_CONF: return {gyr_conf, 0xFF};
    case REG_GYR_RANGE: return {GYR_RANGE_2000, 0xFF};
    case REG_FIFO_CONFIG_0: return {FIFO_CFG0, 0x03};   // bits 7..2 reserved
    case REG_FIFO_CONFIG_1: return {FIFO_CFG1, 0xFF};
    case REG_PWR_CONF: return {PWR_CONF_OFF, 0x07};
    case REG_PWR_CTRL: return {PWR_CTRL_ON, 0x0F};
    default: return {0x00, 0x00};
  }
}

// vals[i] = value read from kReadback[i]. True if every compared register matches.
inline bool configMatches(const uint8_t vals[kNumReadback], uint8_t acc_conf, uint8_t gyr_conf) {
  for (size_t i = 0; i < kNumReadback; ++i) {
    const Expect e = expected(kReadback[i], acc_conf, gyr_conf);
    if ((vals[i] & e.mask) != (e.value & e.mask)) return false;
  }
  return true;
}

// "00=24 02=00 21=01 40=ac ..." (lower-case hex), for logs, status and the bench header.
inline void configString(const uint8_t vals[kNumReadback], char* buf, size_t len) {
  size_t o = 0;
  if (len) buf[0] = 0;
  for (size_t i = 0; i < kNumReadback && o + 6 < len; ++i)
    o += static_cast<size_t>(std::snprintf(buf + o, len - o, "%s%02x=%02x", i ? " " : "", kReadback[i], vals[i]));
}

// One FIFO poll, for bench runs (P0 step b): when it started (esp_timer µs), the FIFO fill
// level read, the frames delivered, k after the poll, flags bit0 = an I2C read failed.
struct PollInfo {
  int64_t t_us = 0;
  int32_t k_end = 0;
  uint16_t fifo_bytes = 0;
  uint16_t frames = 0;
  uint8_t flags = 0;
};

}  // namespace bmi270

// Bench dump format (P0 step b, docs/03_interfaces.md §7): framed text over USB serial.
// Pure C++ (no Arduino), header-only: main.cpp (StickS3 build) writes it, the host test
// test_host/bmi270_test.cpp checks it, and sim/raw_report.py parses it.
//
//   bench_begin {json header}
//   p,<t_us>,<fifo_bytes>,<frames>,<k_end>,<flags>      one line per FIFO poll
//   s,<k>,<gx>,<gy>,<gz>,<ax>,<ay>,<az>                one line per sample, raw counts
//   bench_end {"crc32":"xxxxxxxx","lines":N}
//
// The CRC32 (IEEE 802.3, as zlib.crc32) covers every line from bench_begin to the last
// sample line, each with its '\n'; "lines" counts them. Lines end in '\n' only.
#pragma once

#include <cstddef>
#include <cstdint>
#include <cstdio>

#include "bmi270_fifo.h"

namespace bench {

constexpr int kFormatVersion = 1;
constexpr double kMaxSeconds = 60.0;

struct Crc32 {
  uint32_t c = 0xFFFFFFFFu;
  void add(const char* p, size_t n) {
    for (size_t i = 0; i < n; ++i) {
      c ^= static_cast<uint8_t>(p[i]);
      for (int b = 0; b < 8; ++b) c = (c >> 1) ^ (0xEDB88320u & (0u - (c & 1u)));
    }
  }
  uint32_t value() const { return ~c; }
};

// What the header line reports. Counters are for the bench run only.
struct Summary {
  int hz_req = 0;
  double seconds = 0;
  bool set_ok = true;          // the ODR writes succeeded
  bool cfg_ok = false;         // readback at the bench rate matched (bmi270::configMatches)
  uint8_t init_status = 0;     // INTERNAL_STATUS bits 3..0 at the start
  char regs[96] = {0};         // bmi270::configString at the bench rate
  double odr_meas = 0;         // driver's measured rate at the end (nominal if < 2 s)
  uint32_t skipped = 0, i2c_fail = 0, junk = 0, poll_gap_max_us = 0;
  uint16_t fifo_hwm = 0;
  uint32_t n_frames = 0, n_polls = 0;
  bool full = false;           // a buffer filled before the time was up
};

struct Board {
  const char* fw;
  const char* board;
  const char* imu;
  double lsb_g, lsb_a, range_dps, range_g;
};

inline int headerLine(char* b, size_t n, const Summary& s, const Board& d) {
  return std::snprintf(
      b, n,
      "bench_begin {\"v\":%d,\"fw\":\"%s\",\"board\":\"%s\",\"imu\":\"%s\",\"hz_req\":%d,"
      "\"seconds\":%.3f,\"lsb_g\":%.3f,\"lsb_a\":%.1f,\"range_dps\":%.0f,\"range_g\":%.0f,"
      "\"order\":\"gx,gy,gz,ax,ay,az\",\"set_ok\":%s,\"cfg_ok\":%s,\"init_status\":%u,\"regs\":\"%s\","
      "\"odr_meas\":%.3f,\"skipped\":%lu,\"i2c_fail\":%lu,\"junk\":%lu,\"fifo_hwm\":%u,"
      "\"poll_gap_max_us\":%lu,\"n_frames\":%lu,\"n_polls\":%lu,\"full\":%s}",
      kFormatVersion, d.fw, d.board, d.imu, s.hz_req, s.seconds, d.lsb_g, d.lsb_a, d.range_dps,
      d.range_g, s.set_ok ? "true" : "false", s.cfg_ok ? "true" : "false",
      static_cast<unsigned>(s.init_status), s.regs, s.odr_meas, static_cast<unsigned long>(s.skipped),
      static_cast<unsigned long>(s.i2c_fail), static_cast<unsigned long>(s.junk),
      static_cast<unsigned>(s.fifo_hwm), static_cast<unsigned long>(s.poll_gap_max_us),
      static_cast<unsigned long>(s.n_frames), static_cast<unsigned long>(s.n_polls),
      s.full ? "true" : "false");
}

inline int pollLine(char* b, size_t n, const bmi270::PollInfo& p) {
  return std::snprintf(b, n, "p,%lld,%u,%u,%ld,%u", static_cast<long long>(p.t_us),
                       static_cast<unsigned>(p.fifo_bytes), static_cast<unsigned>(p.frames),
                       static_cast<long>(p.k_end), static_cast<unsigned>(p.flags));
}

inline int sampleLine(char* b, size_t n, int32_t k, const int16_t s[6]) {
  return std::snprintf(b, n, "s,%ld,%d,%d,%d,%d,%d,%d", static_cast<long>(k), s[0], s[1], s[2], s[3],
                       s[4], s[5]);
}

// Writes lines through out(const char*, size_t) and keeps the CRC and the line count.
class Writer {
 public:
  template <typename Out>
  void line(Out&& out, const char* b, int n) {
    if (n <= 0) return;
    crc_.add(b, static_cast<size_t>(n));
    crc_.add("\n", 1);
    out(b, static_cast<size_t>(n));
    out("\n", 1);
    ++lines_;
  }
  template <typename Out>
  void end(Out&& out) {
    char b[64];
    const int n = std::snprintf(b, sizeof b, "bench_end {\"crc32\":\"%08lx\",\"lines\":%lu}",
                                static_cast<unsigned long>(crc_.value()), static_cast<unsigned long>(lines_));
    out(b, static_cast<size_t>(n));
    out("\n", 1);
  }

 private:
  Crc32 crc_;
  uint32_t lines_ = 0;
};

}  // namespace bench

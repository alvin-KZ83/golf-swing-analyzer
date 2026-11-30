// Host test for src/bmi270_fifo.h (FIFO parser, ODR codes, readback check) and
// src/bench_dump.h (bench dump lines and CRC32).
//   built and run by sim/tests/test_firmware_host.py
//   bmi270_test --dump   writes a small bench dump to stdout (parsed by sim/raw_report.py)
#include <cstdio>
#include <cstring>
#include <string>
#include <vector>

#include "bench_dump.h"
#include "bmi270_fifo.h"

using namespace bmi270;

static int g_fail = 0;
#define CHECK(cond, ...)                              \
  do {                                                \
    if (!(cond)) {                                    \
      ++g_fail;                                       \
      std::printf("FAIL %s:%d ", __FILE__, __LINE__); \
      std::printf(__VA_ARGS__);                       \
      std::printf("\n");                              \
    }                                                 \
  } while (0)

struct Sample {
  int32_t k;
  int s[6];
};

static void frame(std::vector<uint8_t>& b, uint8_t header, const int v[6]) {
  b.push_back(header);
  for (int a = 0; a < 6; ++a) {
    b.push_back(static_cast<uint8_t>(v[a] & 0xFF));
    b.push_back(static_cast<uint8_t>((v[a] >> 8) & 0xFF));
  }
}

static void dump(void) {
  // a small synthetic bench run: 2 polls, 5 samples with a 2-frame gap, rail values
  bench::Summary s;
  s.hz_req = 400;
  s.seconds = 0.01;
  s.cfg_ok = true;
  s.init_status = 1;
  uint8_t vals[kNumReadback] = {0x24, 0x00, 0x01, accConf(odrCode(400)), 0x03, gyrConf(odrCode(400)),
                                0x00, 0x00, 0xD0, 0x00, 0x0E};
  configString(vals, s.regs, sizeof s.regs);
  s.odr_meas = 400.0;
  s.skipped = 2;
  s.fifo_hwm = 52;
  s.poll_gap_max_us = 4100;
  s.n_frames = 5;
  s.n_polls = 2;
  const bench::Board d{"0.4.0", "M5Stack StickS3", "BMI270", 16.384, 2048.0, 2000, 16};
  auto out = [](const char* p, size_t n) { std::fwrite(p, 1, n, stdout); };
  bench::Writer w;
  char b[700];
  w.line(out, b, bench::headerLine(b, sizeof b, s, d));
  bmi270::PollInfo p1, p2;
  p1.t_us = 1000000;
  p1.fifo_bytes = 26;
  p1.frames = 2;
  p1.k_end = 2;
  p2.t_us = 1004100;
  p2.fifo_bytes = 52;
  p2.frames = 3;
  p2.k_end = 7;
  w.line(out, b, bench::pollLine(b, sizeof b, p1));
  w.line(out, b, bench::pollLine(b, sizeof b, p2));
  const int16_t smp[5][6] = {{1, -2, 3, 0, 0, 2048},
                             {32767, -32768, 0, 100, -100, 2048},
                             {-32768, 0, 31200, 32767, 0, 2048},
                             {0, 0, 0, -31200, 0, 2048},
                             {5, 6, 7, 8, 9, 10}};
  const int32_t ks[5] = {0, 1, 4, 5, 6};
  for (int i = 0; i < 5; ++i) w.line(out, b, bench::sampleLine(b, sizeof b, ks[i], smp[i]));
  w.end(out);
}

int main(int argc, char** argv) {
  if (argc > 1 && !std::strcmp(argv[1], "--dump")) {
    dump();
    return 0;
  }
  {  // ODR codes and the 1600 Hz constants used since v0.1
    CHECK(odrCode(200) == 0x09 && odrCode(400) == 0x0A && odrCode(800) == 0x0B && odrCode(1600) == 0x0C,
          "bench ODR codes");
    CHECK(odrCode(100) == 0 && odrCode(3200) == 0 && odrCode(0) == 0, "only bench rates");
    CHECK(accConf(odrCode(1600)) == ACC_CONF_1600 && ACC_CONF_1600 == 0xAC, "ACC_CONF 1600 = 0xAC");
    CHECK(gyrConf(odrCode(1600)) == GYR_CONF_1600 && GYR_CONF_1600 == 0xEC, "GYR_CONF 1600 = 0xEC");
    CHECK(accConf(odrCode(400)) == 0xAA && gyrConf(odrCode(200)) == 0xE9, "filter bits kept");
  }
  {  // parser: regular, skip, config, sensortime, junk, INT-tagged, partial, incomplete frames
    std::vector<uint8_t> b;
    const int v1[6] = {1, -1, 300, -300, 2048, -32768};
    const int v2[6] = {32767, 2, 3, 4, 5, 6};
    const int v3[6] = {7, 8, 9, 10, 11, 12};
    frame(b, H_ACC_GYR, v1);
    b.insert(b.end(), {H_SKIP, 3});
    b.insert(b.end(), {H_CFG, 0, 0, 0, 0});
    b.insert(b.end(), {H_TIME, 1, 2, 3});
    b.push_back(0x13);                     // junk
    frame(b, H_ACC_GYR | 0x01, v2);        // INT1 tag bit set
    b.insert(b.end(), {H_GYR, 1, 0, 2, 0, 3, 0});
    std::vector<uint8_t> tail;
    frame(tail, H_ACC_GYR, v3);
    b.insert(b.end(), tail.begin(), tail.begin() + 6);  // incomplete
    std::vector<Sample> got;
    int32_t k = 0;
    auto sink = [&](int32_t kk, const int16_t s[6]) {
      got.push_back({kk, {s[0], s[1], s[2], s[3], s[4], s[5]}});
    };
    ParseResult r = parseFifo(b.data(), b.size(), k, sink);
    CHECK(r.frames == 2, "2 frames (got %d)", r.frames);
    CHECK(r.skipped == 3 && r.junk == 1 && r.partial == 1, "skip 3 / junk 1 / partial 1 (got %u %u %u)",
          r.skipped, r.junk, r.partial);
    CHECK(r.used == b.size() - 6, "incomplete frame carried (used %zu of %zu)", r.used, b.size());
    CHECK(got.size() == 2 && got[0].k == 0 && got[1].k == 4, "k jumps over the 3 skipped frames");
    CHECK(got.size() == 2 && got[0].s[2] == 300 && got[0].s[5] == -32768 && got[1].s[0] == 32767,
          "payload order and sign");
    CHECK(k == 5, "k after the read (got %d)", k);
    // next read: carry + the rest of the frame + over-read marker
    std::vector<uint8_t> c(b.end() - 6, b.end());
    c.insert(c.end(), tail.begin() + 6, tail.end());
    c.insert(c.end(), {H_EMPTY, 0, 0});
    got.clear();
    r = parseFifo(c.data(), c.size(), k, sink);
    CHECK(r.frames == 1 && got.size() == 1 && got[0].k == 5 && got[0].s[5] == 12, "carried frame completes");
    CHECK(r.used == c.size(), "over-read marker ends the read");
  }
  {  // readback check
    uint8_t vals[kNumReadback] = {0x24, 0x00, 0x01, 0xAC, 0x03, 0xEC, 0x00, 0x00, 0xD0, 0x00, 0x0E};
    CHECK(configMatches(vals, 0xAC, 0xEC), "default config matches");
    vals[2] = 0x02;  // INTERNAL_STATUS: reported, not compared
    CHECK(configMatches(vals, 0xAC, 0xEC), "INTERNAL_STATUS not compared");
    vals[7] = 0xFC;  // FIFO_CONFIG_0 reserved bits
    CHECK(configMatches(vals, 0xAC, 0xEC), "reserved bits ignored");
    vals[7] = 0x01;  // stop-on-full set
    CHECK(!configMatches(vals, 0xAC, 0xEC), "FIFO_CONFIG_0 mismatch caught");
    vals[7] = 0x00;
    vals[10] = 0x06;  // temperature sensor off
    CHECK(!configMatches(vals, 0xAC, 0xEC), "PWR_CTRL mismatch caught");
    vals[10] = 0x0E;
    CHECK(!configMatches(vals, 0xAA, 0xEA), "ODR mismatch caught (expected 400 Hz)");
    char s[96];
    configString(vals, s, sizeof s);
    CHECK(!std::strcmp(s, "00=24 02=00 21=02 40=ac 41=03 42=ec 43=00 48=00 49=d0 7c=00 7d=0e"),
          "config string (got %s)", s);
  }
  {  // CRC32 (zlib / IEEE check value) and line framing
    bench::Crc32 c;
    c.add("123456789", 9);
    CHECK(c.value() == 0xCBF43926u, "CRC32 check value (got %08lx)", static_cast<unsigned long>(c.value()));
    std::string all;
    auto out = [&](const char* p, size_t n) { all.append(p, n); };
    bench::Writer w;
    w.line(out, "abc", 3);
    w.line(out, "de", 2);
    w.end(out);
    bench::Crc32 e;
    e.add("abc\nde\n", 7);
    char want[80];
    std::snprintf(want, sizeof want, "abc\nde\nbench_end {\"crc32\":\"%08lx\",\"lines\":2}\n",
                  static_cast<unsigned long>(e.value()));
    CHECK(all == want, "writer output (got %s)", all.c_str());
    char b[64];
    const int16_t smp[6] = {-32768, 32767, 0, -1, 1, 2048};
    bench::sampleLine(b, sizeof b, 123456, smp);
    CHECK(!std::strcmp(b, "s,123456,-32768,32767,0,-1,1,2048"), "sample line (got %s)", b);
    bmi270::PollInfo p;
    p.t_us = 5000000000LL;
    p.fifo_bytes = 2047;
    p.frames = 157;
    p.k_end = 99;
    p.flags = 1;
    bench::pollLine(b, sizeof b, p);
    CHECK(!std::strcmp(b, "p,5000000000,2047,157,99,1"), "poll line (got %s)", b);
  }
  std::printf("%s (%d failures)\n", g_fail ? "FAILED" : "ALL PASS", g_fail);
  return g_fail ? 1 : 0;
}

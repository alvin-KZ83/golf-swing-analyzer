// Host test for src/lsm6_fifo.* (LSM6DSV320X FIFO rows -> merged 6-axis samples).
//   built and run by sim/tests/test_firmware_host.py
#include <cmath>
#include <cstdio>
#include <vector>

#include "lsm6_fifo.h"
#include "lsm6dsv320x_regs.h"

namespace R = lsm6dsv320x;

static int g_fail = 0;
#define CHECK(cond, ...)                         \
  do {                                           \
    if (!(cond)) {                               \
      ++g_fail;                                  \
      std::printf("FAIL %s:%d ", __FILE__, __LINE__); \
      std::printf(__VA_ARGS__);                  \
      std::printf("\n");                         \
    }                                            \
  } while (0)

struct Out {
  std::vector<std::vector<int>> s;
};
static void sink(const int16_t s[6], void* ctx) {
  static_cast<Out*>(ctx)->s.push_back({s[0], s[1], s[2], s[3], s[4], s[5]});
}

static void row(Lsm6FifoAssembler& a, Out& o, uint8_t sensor, int cnt, int x, int y, int z) {
  const uint8_t tag = static_cast<uint8_t>((sensor << 3) | ((cnt & 3) << 1));
  const uint8_t d[6] = {uint8_t(x & 0xFF), uint8_t((x >> 8) & 0xFF), uint8_t(y & 0xFF),
                        uint8_t((y >> 8) & 0xFF), uint8_t(z & 0xFF), uint8_t((z >> 8) & 0xFF)};
  a.push(tag, d, sink, &o);
}

static void slot(Lsm6FifoAssembler& a, Out& o, int cnt, int g, int xl, int hg) {
  row(a, o, R::TAG_GYRO, cnt, g, g + 1, g + 2);
  row(a, o, R::TAG_XL, cnt, xl, xl, xl);
  row(a, o, R::TAG_XL_HG, cnt, hg, hg, hg);
}

int main() {
  // scales: 1 g of low-g = 1 / 0.488 mg = 2049 LSB -> 100 out-LSB; high-g 1 LSB = 10.417 mg
  {
    Lsm6FifoAssembler a;
    Out o;
    slot(a, o, 0, 100, 2049, 96);
    slot(a, o, 1, -200, -4098, -192);
    slot(a, o, 2, 7, 0, 0);
    CHECK(o.s.size() == 3, "3 slots -> %zu samples", o.s.size());
    CHECK(o.s[0][0] == 100 && o.s[0][1] == 101 && o.s[0][2] == 102, "gyro raw passes through");
    CHECK(o.s[0][3] == 100, "1 g low-g -> 100 (got %d)", o.s[0][3]);
    CHECK(o.s[1][3] == -200, "-2 g -> -200 (got %d)", o.s[1][3]);
    CHECK(a.partialSlots() == 0, "no partial slots");
  }
  {  // order inside a slot does not matter
    Lsm6FifoAssembler a;
    Out o;
    row(a, o, R::TAG_XL_HG, 1, 10, 10, 10);
    row(a, o, R::TAG_GYRO, 1, 5, 5, 5);
    row(a, o, R::TAG_XL, 1, 2049, 2049, 2049);
    CHECK(o.s.size() == 1 && o.s[0][0] == 5 && o.s[0][5] == 100, "out-of-order rows -> one sample");
  }
  {  // low-g near its limit -> high-g value (25 g = 2400 hg LSB -> 2500 out-LSB)
    Lsm6FifoAssembler a;
    Out o;
    row(a, o, R::TAG_GYRO, 0, 0, 0, 0);
    row(a, o, R::TAG_XL, 0, 32000, 2049, -32767);
    row(a, o, R::TAG_XL_HG, 0, 2400, 96, -3000);
    CHECK(o.s.size() == 1, "one sample");
    CHECK(o.s[0][3] == 2500, "x from high-g: 2500 (got %d)", o.s[0][3]);
    CHECK(o.s[0][4] == 100, "y stays low-g: 100 (got %d)", o.s[0][4]);
    CHECK(o.s[0][5] == -3125, "z from high-g: -3125 (got %d)", o.s[0][5]);
    CHECK(Lsm6FifoAssembler::mergeAxis(31743, 0) != 0, "31743 is still low-g");
    CHECK(Lsm6FifoAssembler::mergeAxis(31744, 0) == 0, "31744 switches to high-g");
  }
  {  // a slot without its high-g row: emitted when the next slot starts, previous value reused
    Lsm6FifoAssembler a;
    Out o;
    slot(a, o, 0, 1, 2049, 500);
    row(a, o, R::TAG_GYRO, 1, 2, 2, 2);
    row(a, o, R::TAG_XL, 1, 32767, 32767, 32767);  // saturated low-g, high-g missing
    slot(a, o, 2, 3, 2049, 96);
    CHECK(o.s.size() == 3, "3 samples (got %zu)", o.s.size());
    CHECK(o.s[1][0] == 2 && o.s[1][3] == static_cast<int>(std::lround(500 * 1.0417)),
          "partial slot reuses the last high-g value (got %d)", o.s[1][3]);
    CHECK(a.partialSlots() == 1, "1 partial slot (got %u)", a.partialSlots());
  }
  {  // start-up: nothing is emitted before every channel has been seen once
    Lsm6FifoAssembler a;
    Out o;
    row(a, o, R::TAG_GYRO, 0, 1, 1, 1);
    row(a, o, R::TAG_GYRO, 1, 1, 1, 1);
    CHECK(o.s.empty(), "no sample before all channels arrived");
    slot(a, o, 2, 1, 2049, 96);
    CHECK(o.s.size() == 1, "then normal (got %zu)", o.s.size());
  }
  {  // unknown tags ignored; tag_cnt wraps 3 -> 0
    Lsm6FifoAssembler a;
    Out o;
    for (int i = 0; i < 9; ++i) {
      row(a, o, 0x04, i & 3, 0, 0, 0);  // e.g. timestamp rows
      slot(a, o, i & 3, i, 2049, 96);
    }
    CHECK(o.s.size() == 9, "9 samples across the wrap (got %zu)", o.s.size());
    CHECK(a.unknownTags() == 9, "9 unknown tags counted (got %u)", a.unknownTags());
    CHECK(o.s[8][0] == 8, "order kept");
  }
  std::printf("%s (%d failures)\n", g_fail ? "FAILED" : "ALL PASS", g_fail);
  return g_fail ? 1 : 0;
}

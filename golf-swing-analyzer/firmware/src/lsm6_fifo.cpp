#include "lsm6_fifo.h"

#include <cmath>
#include <cstdlib>

#include "lsm6dsv320x_regs.h"

namespace {
int16_t clamp16(double v) {
  const double r = std::lround(v);
  return static_cast<int16_t>(r > 32767 ? 32767 : r < -32768 ? -32768 : r);
}
int16_t le16(const uint8_t* p) { return static_cast<int16_t>(p[0] | (p[1] << 8)); }
}  // namespace

int16_t Lsm6FifoAssembler::mergeAxis(int16_t low_g, int16_t high_g) {
  if (std::abs(static_cast<int>(low_g)) < kLowGLimit) return clamp16(low_g * kLowGPerLsb * kOutLsbPerG);
  return clamp16(high_g * kHighGPerLsb * kOutLsbPerG);
}

void Lsm6FifoAssembler::reset() { *this = Lsm6FifoAssembler(); }

void Lsm6FifoAssembler::emit(Sink sink, void* ctx) {
  // a slot only counts once every channel has been seen at least once (start-up)
  if (!(ever_g_ && ever_xl_ && ever_hg_)) return;
  if (!(have_g_ && have_xl_ && have_hg_)) ++partial_;
  int16_t s[6];
  for (int a = 0; a < 3; ++a) {
    s[a] = g_[a];
    s[3 + a] = mergeAxis(xl_[a], hg_[a]);
  }
  ++slots_;
  sink(s, ctx);
}

void Lsm6FifoAssembler::push(uint8_t tag_byte, const uint8_t d[6], Sink sink, void* ctx) {
  const uint8_t sensor = tag_byte >> 3;
  const int cnt = (tag_byte >> 1) & 0x3;
  int16_t* dst = nullptr;
  bool* have = nullptr;
  bool* ever = nullptr;
  if (sensor == lsm6dsv320x::TAG_GYRO) {
    dst = g_, have = &have_g_, ever = &ever_g_;
  } else if (sensor == lsm6dsv320x::TAG_XL) {
    dst = xl_, have = &have_xl_, ever = &ever_xl_;
  } else if (sensor == lsm6dsv320x::TAG_XL_HG) {
    dst = hg_, have = &have_hg_, ever = &ever_hg_;
  } else {
    ++unknown_;  // timestamps, peak tags, ...: not used
    return;
  }
  if (cnt != cnt_) {  // a new time slot starts: close the previous one
    if (cnt_ >= 0 && !emitted_ && (have_g_ || have_xl_ || have_hg_)) emit(sink, ctx);
    cnt_ = cnt;
    emitted_ = false;
    have_g_ = have_xl_ = have_hg_ = false;
  }
  for (int a = 0; a < 3; ++a) dst[a] = le16(d + 2 * a);
  *have = true;
  *ever = true;
  if (have_g_ && have_xl_ && have_hg_ && !emitted_) {
    emit(sink, ctx);
    emitted_ = true;
  }
}

void Lsm6FifoAssembler::flush(Sink sink, void* ctx) {
  if (cnt_ >= 0 && !emitted_ && (have_g_ || have_xl_ || have_hg_)) emit(sink, ctx);
  emitted_ = true;
}

#include "swing_capture.h"

#include <cmath>

namespace swing {

SwingCapture::SwingCapture(size_t capacity_samples, const CaptureConfig& cfg)
    : cfg_(cfg), cap_(capacity_samples), ring_(6 * capacity_samples), ringk_(capacity_samples) {}

void SwingCapture::reset() {
  pos_ = 0;
  state_ = State::Idle;
  quiet_run_ = quiet_start_ = address_start_ = motion_start_ = 0;
  peak_dps_ = 0;
  ready_ = false;
  last_k_ = -1;
}

bool SwingCapture::quiet(const int16_t s[6]) const {
  const double gx = s[0] / cfg_.gyro_lsb_per_dps, gy = s[1] / cfg_.gyro_lsb_per_dps,
               gz = s[2] / cfg_.gyro_lsb_per_dps;
  const double ax = s[3] / cfg_.acc_lsb_per_g, ay = s[4] / cfg_.acc_lsb_per_g,
               az = s[5] / cfg_.acc_lsb_per_g;
  const double wn = std::sqrt(gx * gx + gy * gy + gz * gz);
  const double fn = std::sqrt(ax * ax + ay * ay + az * az);
  return wn < cfg_.still_gyro_dps && std::fabs(fn - 1.0) < cfg_.still_acc_dev_g;
}

bool SwingCapture::push(int32_t k, const int16_t s[6]) {
  // a gap (lost samples) breaks any stillness count
  const bool gap = last_k_ >= 0 && k - last_k_ > 1;
  last_k_ = k;
  const size_t i = idx(pos_);
  for (int a = 0; a < 6; ++a) ring_[6 * i + a] = s[a];
  ringk_[i] = k;
  const uint64_t p = pos_++;

  const bool q = quiet(s) && !gap;
  if (q) {
    if (quiet_run_ == 0) quiet_start_ = p;
    ++quiet_run_;
  } else {
    quiet_run_ = 0;
  }
  const uint64_t still_min = static_cast<uint64_t>(cfg_.still_min_s * cfg_.fs);
  const uint64_t end_still = static_cast<uint64_t>(cfg_.end_still_s * cfg_.fs);
  const uint64_t pre = static_cast<uint64_t>(cfg_.pre_s * cfg_.fs);
  const uint64_t max_motion = static_cast<uint64_t>(cfg_.max_motion_s * cfg_.fs);

  switch (state_) {
    case State::Idle:
      if (quiet_run_ >= still_min) {
        state_ = State::Address;
        address_start_ = quiet_start_;
      }
      break;
    case State::Address:
      if (!q) {
        state_ = State::Motion;
        motion_start_ = p;
        peak_dps_ = 0;
      }
      break;
    case State::Motion: {
      const double gx = s[0] / cfg_.gyro_lsb_per_dps, gy = s[1] / cfg_.gyro_lsb_per_dps,
                   gz = s[2] / cfg_.gyro_lsb_per_dps;
      const double wn = std::sqrt(gx * gx + gy * gy + gz * gz);
      if (wn > peak_dps_) peak_dps_ = wn;
      if (p - motion_start_ > max_motion) {  // too long: not a swing
        state_ = State::Idle;
        break;
      }
      if (quiet_run_ >= end_still) {
        if (peak_dps_ >= cfg_.min_peak_dps && !ready_) {
          uint64_t ws = motion_start_ > pre ? motion_start_ - pre : 0;
          if (ws < address_start_) ws = address_start_;
          // never reach further back than the ring holds
          if (pos_ - ws > cap_) ws = pos_ - cap_;
          win_start_ = ws;
          win_end_ = pos_;
          ready_ = true;
        }
        // the finish stillness is the next address
        state_ = State::Address;
        address_start_ = quiet_start_;
      }
      break;
    }
  }
  return ready_;
}

size_t SwingCapture::takeWindow(std::vector<int16_t>& out, std::vector<int32_t>& out_k,
                                std::vector<Gap>& gaps) {
  if (!ready_) return 0;
  ready_ = false;
  // the caller must take the window before the ring wraps over it
  if (pos_ - win_start_ > cap_) return 0;
  const size_t n = static_cast<size_t>(win_end_ - win_start_);
  out.resize(6 * n);
  out_k.resize(n);
  gaps.clear();
  const int32_t k0 = ringk_[idx(win_start_)];
  win_k0_ = k0;
  for (size_t j = 0; j < n; ++j) {
    const size_t i = idx(win_start_ + j);
    for (int a = 0; a < 6; ++a) out[6 * j + a] = ring_[6 * i + a];
    out_k[j] = ringk_[i] - k0;
    if (j > 0 && out_k[j] - out_k[j - 1] > 1)
      gaps.push_back(Gap{static_cast<int32_t>(j), out_k[j] - out_k[j - 1] - 1});
  }
  return n;
}

}  // namespace swing

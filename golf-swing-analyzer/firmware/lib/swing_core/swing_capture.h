// swing_capture — online segmentation of the live IMU stream (portable C++17).
//
// Feeds on raw samples one at a time (from the BMI270 FIFO on the device, or
// from a simulator recording on the PC) and cuts out "windows" that contain
//   still address (>= 0.6 s, up to 1.5 s kept) + motion + still finish (0.4 s).
// Each window goes to swing::Analyzer, which decides whether it is a swing.
//
//   Idle --(quiet >= still_min_s)--> Address --(motion)--> Motion
//   Motion --(quiet >= end_still_s, peak >= min_peak_dps)--> window ready, Address
//   Motion --(longer than max_motion_s)--> Idle (discard: walking, practice drills)
#pragma once

#include <cstddef>
#include <cstdint>
#include <vector>

#include "swing_core.h"

namespace swing {

struct CaptureConfig {
  double fs = 1600.0;
  double gyro_lsb_per_dps = 16.384;
  double acc_lsb_per_g = 2048.0;
  double still_gyro_dps = 8.0;     // same "quiet" test as the analyzer
  double still_acc_dev_g = 0.08;
  double still_min_s = 0.6;        // address stillness needed (analyzer needs 0.4 s + edges)
  double end_still_s = 0.4;        // stillness that ends a motion
  double pre_s = 1.5;              // address data kept before the motion
  double max_motion_s = 6.0;       // longer motions are discarded
  double min_peak_dps = 25.0;      // smaller motions are not analysed (a putt peaks ~60 dps)
};

class SwingCapture {
 public:
  enum class State : uint8_t { Idle, Address, Motion };

  SwingCapture(size_t capacity_samples, const CaptureConfig& cfg);

  // Push one sample with its index k (k jumps after a FIFO overrun = gap).
  // Returns true when a window is ready; then call takeWindow().
  bool push(int32_t k, const int16_t s[6]);

  // Copy the ready window out (n x 6 counts, indices, gaps relative to the
  // window). Returns n (0 if nothing ready).
  size_t takeWindow(std::vector<int16_t>& out, std::vector<int32_t>& out_k,
                    std::vector<Gap>& gaps);

  // Discard a ready window (e.g. the analysis is still busy with the previous one).
  void dropWindow() { ready_ = false; }

  // Absolute sample index k of the first sample of the last window taken (takeWindow makes
  // the window's indices relative to it). Lets an export keep device time across windows.
  int32_t windowK0() const { return win_k0_; }

  State state() const { return state_; }
  double motionPeakDps() const { return peak_dps_; }
  void reset();

 private:
  bool quiet(const int16_t s[6]) const;
  size_t idx(uint64_t pos) const { return static_cast<size_t>(pos % cap_); }

  CaptureConfig cfg_;
  size_t cap_;
  std::vector<int16_t> ring_;
  std::vector<int32_t> ringk_;
  uint64_t pos_ = 0;            // samples pushed so far
  State state_ = State::Idle;
  uint64_t quiet_run_ = 0, quiet_start_ = 0;
  uint64_t address_start_ = 0, motion_start_ = 0;
  double peak_dps_ = 0;
  bool ready_ = false;
  uint64_t win_start_ = 0, win_end_ = 0;  // [start, end)
  int32_t last_k_ = -1;
  int32_t win_k0_ = 0;
};

}  // namespace swing

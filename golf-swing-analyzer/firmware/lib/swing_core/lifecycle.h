// lifecycle — swing lifecycle detector (G3.2 brief §3; docs/09_g32_review.md §5 step C).
// StickS3 path. 1:1 port of sim/swingsim/lifecycle.py (the reference), checked by
// sim/compare_lifecycle.py.
//
// LifecycleCapture (online, one sample at a time) only decides where a window starts and ends.
// No still address is needed:
//   onset    : |w| > onset_dps for onset_s, backtracked to the last sample under onset_low_dps
//   downswing: the rate turns against the takeaway direction by more than downswing_dps after
//              at least min_turn_deg of turn (a reversal before that is a forward press)
//   finish   : after a downswing, quiet for finish_s; the window keeps postroll_s after the
//              start of that rest
//   follow   : after a downswing without such a rest, follow_max_s after the downswing was seen
//              (lc-0.2, docs/10 §11); the capture then waits for a rest before it arms again
//   stopped  : no downswing, and quiet for pause_max_s (waggles, handling, aborted backswings)
//   timeout  : timeout_s after the onset; the data are kept, and the capture waits for a rest
//              before it arms again
//   split    : a new onset during the post-roll ends the window there
//   manual   : armManual(s) records the pre-roll plus s seconds, whatever the motion
//
// analyzeWindow (offline, per window) runs the v0.3 Analyzer with a relaxed address, then with
// a weak one, and builds the schema-2 record: class, events with confidence and reason,
// metrics with a status, follow-through, total duration, clipping by phase.
//
// Every threshold is a proposed starting value (G3.2 §3), not a validated one. lc-0.2 set
// ready_dps, follow_max_s and addr_bias_max_dps from the user's five recorded practice swings
// (Experiment step 1, docs/10 §11).
#pragma once

#include <cstddef>
#include <cstdint>
#include <vector>

#include "swing_core.h"

namespace swing {

struct LifecycleConfig {
  double fs = 1600.0;
  double gyro_lsb_per_dps = 16.384;
  double acc_lsb_per_g = 2048.0;
  // online capture
  double ready_dps = 30.0;        // "Ready" display only; never a gate (lc-0.2: was 15)
  double ready_acc_g = 0.10;
  double ready_s = 0.30;
  double onset_dps = 40.0;
  double onset_s = 0.06;
  double onset_low_dps = 15.0;
  double dir_tau_s = 0.05;        // takeaway direction follows the rate this slowly
  double downswing_dps = 150.0;   // rate against the takeaway direction = a downswing
  double min_turn_deg = 15.0;     // ... once the club has turned this far (else: forward press)
  double quiet_dps = 30.0;
  double quiet_acc_g = 0.15;
  double finish_s = 0.35;
  double follow_max_s = 2.0;      // after a downswing: end the window this long after it, if no rest
  double pause_max_s = 1.2;
  double preroll_s = 1.5;
  double postroll_s = 0.5;
  double timeout_s = 8.0;
  // offline: relaxed address for the v0.3 analyser, and the class limits
  double addr_dps = 12.0;
  double addr_acc_g = 0.12;
  double addr_min_s = 0.25;
  double weak_addr_s = 0.10;      // fallback: a quiet moment (quiet_dps, quiet_acc_g) this long
  double addr_bias_max_dps = 1.0; // an address whose mean rate is larger is moving: zero gyro bias
  double min_backswing_deg = 20.0;
  double min_down_peak_dps = 150.0;
  double full_swing_deg = 150.0;  // backswing club rotation for a "full" swing
  double handling_peak_dps = 150.0;

  // LifecycleConfig.for_club(putter=True): putting strokes peak at ~30-100 deg/s
  void applyPutterDefaults();
  // seconds -> samples, as _n() in the reference
  int64_t samples(double seconds) const;
};

enum class EndReason : uint8_t { Finish, Stopped, Timeout, Split, Manual, Follow };
const char* endReasonName(EndReason r);

struct WindowInfo {
  int32_t k0 = 0;        // absolute sample index k of the window's first sample
  size_t n = 0;
  int32_t onset = 0;     // window index of the onset (0 for manual windows)
  int32_t finish = -1;   // window index where the finish rest starts, -1 if none
  EndReason reason = EndReason::Finish;
  double peak_dps = 0;   // peak |w| after the onset (raw)
  bool downswing = false;
};

class LifecycleCapture {
 public:
  enum class State : uint8_t { Idle, Active, Post, Cooldown };

  // capacity_samples is raised to pre-roll + timeout + post-roll if smaller.
  LifecycleCapture(size_t capacity_samples, const LifecycleConfig& cfg);
  // New thresholds (e.g. the putter's); keeps the ring if it is big enough, and resets.
  void configure(const LifecycleConfig& cfg, size_t capacity_samples = 0);
  const LifecycleConfig& config() const { return cfg_; }

  // Push one sample with its index k (k jumps after a FIFO overrun = gap).
  // Returns true when a window is ready; take it before the next push.
  bool push(int32_t k, const int16_t s[6]);
  bool windowReady() const { return ready_; }
  // Copy the ready window out (n x 6 counts, indices relative to the first sample, gaps).
  // Returns n (0 if nothing is ready).
  size_t takeWindow(std::vector<int16_t>& out, std::vector<int32_t>& out_k, std::vector<Gap>& gaps,
                    WindowInfo& info);
  void dropWindow() { ready_ = false; }

  // Record the pre-roll already in the ring plus the next `seconds` as one window.
  void armManual(double seconds);
  bool recordingManual() const { return manual_end_ >= 0; }
  // For the "Ready" display: idle and held still for ready_s.
  bool isReady() const;
  State state() const { return state_; }
  size_t capacity() const { return cap_; }
  uint32_t windowsOverwritten() const { return overwritten_; }
  void reset();

 private:
  void resetCandidate(State s);
  void startCandidate(int64_t p);
  void emit(int64_t start, int64_t end, EndReason reason, int64_t onset);
  size_t idx(int64_t pos) const { return static_cast<size_t>(pos % static_cast<int64_t>(cap_)); }

  LifecycleConfig cfg_;
  int64_t n_pre_, n_post_, n_onset_, n_fin_, n_pause_, n_timeout_, n_ready_, n_follow_;
  double alpha_;
  size_t cap_ = 0;
  std::vector<int16_t> ring_;
  std::vector<int32_t> ringk_;
  std::vector<real> ringw_;    // |w| per sample (deg/s), for the onset backtrack
  int64_t pos_ = 0;
  int32_t last_k_ = -1;
  int64_t ready_run_ = 0, over_run_ = 0, quiet_run_ = 0;
  double osum_[3] = {0, 0, 0};
  int64_t manual_start_ = -1, manual_end_ = -1;
  State state_ = State::Idle;
  int64_t onset_ = -1, finish_ = -1, post_end_ = -1;
  double d_[3] = {0, 0, 0};
  double turn_ = 0, peak_ = 0;
  bool downswing_ = false;
  int64_t down_at_ = -1;       // stream position where the downswing was seen
  // the pending window
  bool ready_ = false;
  int64_t w_start_ = 0, w_end_ = 0, w_onset_ = 0, w_finish_ = -1;
  EndReason w_reason_ = EndReason::Finish;
  double w_peak_ = 0;
  bool w_down_ = false;
  uint32_t overwritten_ = 0;
};

// ---------------------------------------------------------------- offline analysis
enum class LcClass : uint8_t { FullSwing, PartialSwing, Putt, Aborted, Handling, Timeout, Uncertain, NoMotion };
const char* lcClassName(LcClass c);
inline bool isSwingClass(LcClass c) {
  return c == LcClass::FullSwing || c == LcClass::PartialSwing || c == LcClass::Putt;
}

struct LcEvent {
  bool valid = false;
  double t = 0;                  // s from the window's first sample
  const char* conf = nullptr;    // "high" | "medium" | "low" (valid only)
  const char* reason = nullptr;  // why it is missing (invalid only)
};

struct LcMetric {
  bool valid = false;
  double v = 0;
  const char* status = "unavailable";  // measured | derived | estimated | experimental | unavailable
};

struct WindowRecord {
  enum Ev { Onset, Top, Passage, Contact, Finish, kEvents };
  enum Phase { kMaxPhases = 5 };
  WindowInfo win;
  LcClass cls = LcClass::Uncertain;
  const char* cls_conf = "low";
  char cls_reason[160] = {0};     // empty for swings
  const char* address = nullptr;  // "still" | "weak" | nullptr (no swing found)
  const char* endpoint = nullptr; // downswing end: "contact" | "passage" | nullptr
  LcEvent ev[kEvents];
  char none_reason[160] = {0};    // shared text for missing top / passage / contact
  char finish_reason[48] = {0};   // text for a missing finish after a "follow" end
  LcMetric backswing_s, downswing_s, tempo_ratio, follow_through_s, total_s;
  LcMetric backswing_deg, speed_mph, face_deg, peak_rate_dps;
  bool peak_axes_valid = false;
  double peak_axes_dps[3] = {0, 0, 0};
  bool peak_axes_clipped[3] = {false, false, false};
  int n_phases = 0;
  const char* phase_name[kMaxPhases] = {nullptr};
  int32_t phase_clip[kMaxPhases][6] = {{0}};  // clipped samples per axis: gyro x y z, accel x y z
  int gaps = 0;
  int32_t lost = 0;
  bool has_main = false;
  Result main;                    // the v0.3 result (schema-1 fields) when a swing was found
};

// Analyse one captured window (in: the window's samples, k relative to its first sample, gaps;
// club_cfg: the club's v0.3 settings). `an` must hold windows of in.n samples.
void analyzeWindow(Analyzer& an, const Input& in, const Config& club_cfg, const LifecycleConfig& lc,
                   const WindowInfo& win, WindowRecord& out);

}  // namespace swing

// lifecycle — port of sim/swingsim/lifecycle.py. Keep the two in step: every branch here has
// its twin there, and sim/compare_lifecycle.py checks them against each other.
#include "lifecycle.h"

#include <algorithm>
#include <cmath>
#include <cstdio>
#include <cstring>
#include <initializer_list>

namespace swing {

void LifecycleConfig::applyPutterDefaults() {
  onset_dps = 10.0;
  onset_low_dps = 4.0;
  downswing_dps = 10.0;
  min_turn_deg = 2.0;
  quiet_dps = 6.0;
  quiet_acc_g = 0.05;
  handling_peak_dps = 15.0;
}

int64_t LifecycleConfig::samples(double seconds) const {
  // max(1, int(round(seconds * fs))); Python rounds half to even, as nearbyint does by default
  const int64_t v = static_cast<int64_t>(std::nearbyint(seconds * fs));
  return v < 1 ? 1 : v;
}

const char* endReasonName(EndReason r) {
  switch (r) {
    case EndReason::Finish: return "finish";
    case EndReason::Stopped: return "stopped";
    case EndReason::Timeout: return "timeout";
    case EndReason::Split: return "split";
    case EndReason::Manual: return "manual";
    case EndReason::Follow: return "follow";
  }
  return "?";
}

const char* lcClassName(LcClass c) {
  switch (c) {
    case LcClass::FullSwing: return "full_swing";
    case LcClass::PartialSwing: return "partial_swing";
    case LcClass::Putt: return "putt";
    case LcClass::Aborted: return "aborted";
    case LcClass::Handling: return "handling";
    case LcClass::Timeout: return "timeout";
    case LcClass::Uncertain: return "uncertain";
    case LcClass::NoMotion: return "no_motion";
  }
  return "?";
}

// ---------------------------------------------------------------- online capture
LifecycleCapture::LifecycleCapture(size_t capacity_samples, const LifecycleConfig& cfg) {
  configure(cfg, capacity_samples);
}

void LifecycleCapture::configure(const LifecycleConfig& cfg, size_t capacity_samples) {
  cfg_ = cfg;
  const LifecycleConfig& c = cfg_;
  n_pre_ = c.samples(c.preroll_s);
  n_post_ = c.samples(c.postroll_s);
  n_onset_ = c.samples(c.onset_s);
  n_fin_ = c.samples(c.finish_s);
  n_pause_ = c.samples(c.pause_max_s);
  n_timeout_ = c.samples(c.timeout_s);
  n_ready_ = c.samples(c.ready_s);
  n_follow_ = c.samples(c.follow_max_s);
  alpha_ = 1.0 / (c.fs * c.dir_tau_s);
  const size_t need = static_cast<size_t>(n_pre_ + n_timeout_ + n_post_ + 16);
  const size_t cap = std::max({capacity_samples, cap_, need});
  if (cap != cap_) {  // the ring only grows (no reallocation when switching to the putter)
    cap_ = cap;
    ring_.assign(cap_ * 6, 0);
    ringk_.assign(cap_, 0);
    ringw_.assign(cap_, 0);
  }
  reset();
}

void LifecycleCapture::reset() {
  pos_ = 0;
  last_k_ = -1;
  ready_run_ = over_run_ = quiet_run_ = 0;
  osum_[0] = osum_[1] = osum_[2] = 0;
  manual_start_ = manual_end_ = -1;
  ready_ = false;
  overwritten_ = 0;
  resetCandidate(State::Idle);
}

void LifecycleCapture::resetCandidate(State s) {
  state_ = s;
  onset_ = -1;
  d_[0] = d_[1] = d_[2] = 0;
  turn_ = 0;
  peak_ = 0;
  downswing_ = false;
  down_at_ = -1;
  finish_ = -1;
  post_end_ = -1;
}

bool LifecycleCapture::isReady() const {
  return state_ == State::Idle && manual_end_ < 0 && ready_run_ >= n_ready_;
}

void LifecycleCapture::emit(int64_t start, int64_t end, EndReason reason, int64_t onset) {
  if (ready_) ++overwritten_;  // the previous window was never taken
  start = std::max<int64_t>({start, pos_ - static_cast<int64_t>(cap_), 0});
  ready_ = true;
  w_start_ = start;
  w_end_ = end;
  w_onset_ = onset;
  w_finish_ = finish_;
  w_reason_ = reason;
  w_peak_ = peak_;
  w_down_ = downswing_;
}

size_t LifecycleCapture::takeWindow(std::vector<int16_t>& out, std::vector<int32_t>& out_k,
                                    std::vector<Gap>& gaps, WindowInfo& info) {
  if (!ready_) return 0;
  ready_ = false;
  // samples overwritten since the window was emitted are lost (take it before the next push)
  const int64_t start = std::max<int64_t>(w_start_, pos_ - static_cast<int64_t>(cap_));
  const size_t n = static_cast<size_t>(std::max<int64_t>(0, w_end_ - start));
  out.resize(n * 6);
  out_k.resize(n);
  gaps.clear();
  if (n == 0) return 0;
  const int32_t k0 = ringk_[idx(start)];
  for (size_t j = 0; j < n; ++j) {
    const size_t i = idx(start + static_cast<int64_t>(j));
    std::memcpy(&out[6 * j], &ring_[6 * i], 6 * sizeof(int16_t));
    out_k[j] = ringk_[i] - k0;
    if (j > 0 && out_k[j] - out_k[j - 1] > 1)
      gaps.push_back(Gap{static_cast<int32_t>(j), out_k[j] - out_k[j - 1] - 1});
  }
  info.k0 = k0;
  info.n = n;
  info.onset = static_cast<int32_t>(std::max<int64_t>(w_onset_ - start, 0));
  info.finish = w_finish_ >= 0 ? static_cast<int32_t>(w_finish_ - start) : -1;
  info.reason = w_reason_;
  info.peak_dps = w_peak_;
  info.downswing = w_down_;
  return n;
}

void LifecycleCapture::armManual(double seconds) {
  const int64_t n = std::min<int64_t>(cfg_.samples(seconds), static_cast<int64_t>(cap_) - n_pre_ - 16);
  manual_start_ = std::max<int64_t>(pos_ - n_pre_, 0);
  manual_end_ = pos_ + n;
  resetCandidate(State::Idle);
}

void LifecycleCapture::startCandidate(int64_t p) {
  const int64_t first = p - over_run_ + 1;
  const int64_t lo = std::max<int64_t>({first - n_pre_, pos_ - static_cast<int64_t>(cap_), 0});
  int64_t j = first;
  while (j > lo && ringw_[idx(j - 1)] >= cfg_.onset_low_dps) --j;
  resetCandidate(State::Active);
  onset_ = j;
  const double nrm = std::sqrt(osum_[0] * osum_[0] + osum_[1] * osum_[1] + osum_[2] * osum_[2]);
  d_[0] = osum_[0] / nrm;
  d_[1] = osum_[1] / nrm;
  d_[2] = osum_[2] / nrm;
  turn_ = nrm / cfg_.fs;  // deg turned during the onset run
  double pk = 0;
  for (int64_t q = first; q <= p; ++q) pk = std::max(pk, static_cast<double>(ringw_[idx(q)]));
  peak_ = pk;
}

bool LifecycleCapture::push(int32_t k, const int16_t s[6]) {
  const LifecycleConfig& c = cfg_;
  const bool gap = last_k_ >= 0 && k - last_k_ > 1;
  last_k_ = k;
  const int64_t p = pos_;
  const size_t i = idx(p);
  std::memcpy(&ring_[6 * i], s, 6 * sizeof(int16_t));
  ringk_[i] = k;
  const double wx = static_cast<double>(s[0]) / c.gyro_lsb_per_dps;
  const double wy = static_cast<double>(s[1]) / c.gyro_lsb_per_dps;
  const double wz = static_cast<double>(s[2]) / c.gyro_lsb_per_dps;
  const double ax = static_cast<double>(s[3]) / c.acc_lsb_per_g;
  const double ay = static_cast<double>(s[4]) / c.acc_lsb_per_g;
  const double az = static_cast<double>(s[5]) / c.acc_lsb_per_g;
  const double wn = std::sqrt(wx * wx + wy * wy + wz * wz);
  const double an = std::sqrt(ax * ax + ay * ay + az * az);
  ringw_[i] = static_cast<real>(wn);
  ++pos_;
  if (gap) ready_run_ = quiet_run_ = over_run_ = 0;

  if (manual_end_ >= 0) {  // manual recording overrides the capture
    if (pos_ >= manual_end_) {
      finish_ = -1;
      peak_ = 0;
      emit(manual_start_, pos_, EndReason::Manual, manual_start_);
      manual_start_ = manual_end_ = -1;
      resetCandidate(State::Cooldown);
      quiet_run_ = over_run_ = 0;
    }
    return ready_;
  }

  const bool quiet = wn < c.quiet_dps && std::fabs(an - 1.0) < c.quiet_acc_g;
  quiet_run_ = quiet ? quiet_run_ + 1 : 0;
  const bool rq = wn < c.ready_dps && std::fabs(an - 1.0) < c.ready_acc_g;
  ready_run_ = rq ? ready_run_ + 1 : 0;
  if (wn > c.onset_dps) {
    if (over_run_ == 0) {
      osum_[0] = wx;
      osum_[1] = wy;
      osum_[2] = wz;
    } else {
      osum_[0] = osum_[0] + wx;
      osum_[1] = osum_[1] + wy;
      osum_[2] = osum_[2] + wz;
    }
    ++over_run_;
  } else {
    over_run_ = 0;
  }

  switch (state_) {
    case State::Cooldown:
      if (quiet_run_ >= n_fin_) resetCandidate(State::Idle);
      break;
    case State::Idle:
      if (over_run_ >= n_onset_) startCandidate(p);
      break;
    case State::Active: {
      if (wn > peak_) peak_ = wn;
      const double dot = wx * d_[0] + wy * d_[1] + wz * d_[2];
      if (!downswing_) {
        if (dot < -c.downswing_dps) {
          if (turn_ >= c.min_turn_deg) {
            downswing_ = true;
            down_at_ = p;
          } else {  // forward press: restart the direction
            d_[0] = wx / wn;
            d_[1] = wy / wn;
            d_[2] = wz / wn;
            turn_ = 0;
          }
        } else if (dot > 0.0) {
          turn_ += dot / c.fs;
          if (wn > c.onset_dps) {
            const double a = alpha_ / wn;
            const double dx = d_[0] + a * wx, dy = d_[1] + a * wy, dz = d_[2] + a * wz;
            const double nrm = std::sqrt(dx * dx + dy * dy + dz * dz);
            d_[0] = dx / nrm;
            d_[1] = dy / nrm;
            d_[2] = dz / nrm;
          }
        }
      }
      if (downswing_ && quiet_run_ >= n_fin_) {
        finish_ = p - quiet_run_ + 1;
        post_end_ = finish_ + n_post_;
        state_ = State::Post;
        if (pos_ >= post_end_) {
          emit(onset_ - n_pre_, pos_, EndReason::Finish, onset_);
          resetCandidate(State::Idle);
        }
      } else if (downswing_ && p - down_at_ >= n_follow_) {
        emit(onset_ - n_pre_, pos_, EndReason::Follow, onset_);
        resetCandidate(State::Cooldown);
      } else if (!downswing_ && quiet_run_ >= n_pause_) {
        emit(onset_ - n_pre_, pos_, EndReason::Stopped, onset_);
        resetCandidate(State::Idle);
      } else if (p - onset_ >= n_timeout_) {
        emit(onset_ - n_pre_, pos_, EndReason::Timeout, onset_);
        resetCandidate(State::Cooldown);
      }
      break;
    }
    case State::Post:
      if (over_run_ >= n_onset_) {
        // a new motion during the post-roll: end this window where it began
        emit(onset_ - n_pre_, p - over_run_ + 1, EndReason::Split, onset_);
        startCandidate(p);
      } else if (pos_ >= post_end_) {
        emit(onset_ - n_pre_, pos_, EndReason::Finish, onset_);
        resetCandidate(State::Idle);
      }
      break;
  }
  return ready_;
}

// ---------------------------------------------------------------- offline analysis
namespace {

struct Sample {
  double wn;    // |w| deg/s
  bool quiet;
};

inline Sample sampleAt(const Input& in, const LifecycleConfig& lc, size_t i) {
  const int16_t* s = in.samples + 6 * i;
  const double wx = s[0] / in.gyro_lsb_per_dps, wy = s[1] / in.gyro_lsb_per_dps, wz = s[2] / in.gyro_lsb_per_dps;
  const double ax = s[3] / in.acc_lsb_per_g, ay = s[4] / in.acc_lsb_per_g, az = s[5] / in.acc_lsb_per_g;
  const double wn = std::sqrt(wx * wx + wy * wy + wz * wz);
  const double an = std::sqrt(ax * ax + ay * ay + az * az);
  return Sample{wn, wn < lc.quiet_dps && std::fabs(an - 1.0) < lc.quiet_acc_g};
}

inline double tAt(const Input& in, size_t i) {
  return (in.k ? static_cast<double>(in.k[i]) : static_cast<double>(i)) / in.fs;
}

// first index >= start that begins a run of min_len quiet samples, else -1
int64_t firstQuietRun(const Input& in, const LifecycleConfig& lc, int64_t start, int64_t min_len) {
  int64_t run = 0;
  for (int64_t i = std::max<int64_t>(start, 0); i < static_cast<int64_t>(in.n); ++i) {
    run = sampleAt(in, lc, static_cast<size_t>(i)).quiet ? run + 1 : 0;
    if (run >= min_len) return i - min_len + 1;
  }
  return -1;
}

int64_t offlineOnset(const Input& in, const LifecycleConfig& lc, int64_t n_onset) {
  int64_t run = 0, first = -1;
  for (size_t i = 0; i < in.n; ++i) {
    run = sampleAt(in, lc, i).wn > lc.onset_dps ? run + 1 : 0;
    if (run >= n_onset) {
      first = static_cast<int64_t>(i) - n_onset + 1;
      break;
    }
  }
  if (first < 0) return -1;
  int64_t j = first;
  while (j > 0 && sampleAt(in, lc, static_cast<size_t>(j - 1)).wn >= lc.onset_low_dps) --j;
  return j;
}

size_t searchSorted(const Input& in, double t) {
  size_t lo = 0, hi = in.n;
  while (lo < hi) {
    const size_t mid = (lo + hi) / 2;
    if (tAt(in, mid) < t) lo = mid + 1;
    else hi = mid;
  }
  return lo;
}

bool startsWith(const char* s, const char* p) { return std::strncmp(s, p, std::strlen(p)) == 0; }

void setEvent(LcEvent& e, double t, const char* conf) {
  e.valid = true;
  e.t = t;
  e.conf = conf;
  e.reason = nullptr;
}
void missEvent(LcEvent& e, const char* reason) {
  e.valid = false;
  e.t = 0;
  e.conf = nullptr;
  e.reason = reason;
}
void setMetric(LcMetric& m, double v, const char* status) {
  m.valid = true;
  m.v = v;
  m.status = status;
}

}  // namespace

void analyzeWindow(Analyzer& an, const Input& in, const Config& club_cfg, const LifecycleConfig& lc,
                   const WindowInfo& win, WindowRecord& out) {
  out = WindowRecord();
  out.win = win;
  const int64_t n = static_cast<int64_t>(in.n);
  const bool putt = club_cfg.putt_mode;
  const int64_t n_fin = lc.samples(lc.finish_s);
  const int64_t onset = win.reason != EndReason::Manual ? win.onset : offlineOnset(in, lc, lc.samples(lc.onset_s));

  Config relaxed = club_cfg;
  relaxed.still_gyro_dps = lc.addr_dps;
  relaxed.still_acc_dev_g = lc.addr_acc_g;
  relaxed.still_min_s = lc.addr_min_s;
  relaxed.sign_from_peak = true;
  relaxed.max_bias_dps = lc.addr_bias_max_dps;
  if (!putt) {
    relaxed.min_backswing_deg = lc.min_backswing_deg;
    relaxed.min_down_peak_dps = lc.min_down_peak_dps;
  }
  Config weak = relaxed;
  weak.still_gyro_dps = lc.quiet_dps;
  weak.still_acc_dev_g = lc.quiet_acc_g;
  weak.still_win_s = lc.weak_addr_s / 2;
  weak.still_min_s = lc.weak_addr_s;

  constexpr size_t kMaxRes = 8;
  Result res[kMaxRes];
  char rejects[160] = {0};   // "; "-joined reasons of the first pass that had results
  bool have_rejects = false, all_backswing = true, all_aborted = true;
  bool weak_addr = false;
  if (onset >= 0) {
    for (int pass = 0; pass < 2 && !out.has_main; ++pass) {
      // one motion from the capture's onset (a pause at the top stays in it); manual windows:
      // every motion, the largest swing wins
      const bool manual = win.reason == EndReason::Manual;
      const size_t m = an.analyze(in, pass == 0 ? relaxed : weak, res, kMaxRes, manual ? -1 : static_cast<long>(onset));
      int best = -1;
      for (size_t r = 0; r < m; ++r) {
        if (!res[r].ok) continue;
        if (best < 0 || (manual && res[r].backswing_deg > res[best].backswing_deg)) best = static_cast<int>(r);
      }
      if (best >= 0) {
        out.has_main = true;
        out.main = res[best];
        weak_addr = pass == 1;
        break;
      }
      if (!have_rejects && m > 0) {
        have_rejects = true;
        size_t len = 0;
        for (size_t r = 0; r < m; ++r) {
          const int w = std::snprintf(rejects + len, sizeof rejects - len, "%s%s", r ? "; " : "", res[r].reason);
          if (w > 0) len = std::min(sizeof rejects - 1, len + static_cast<size_t>(w));
          all_backswing = all_backswing && startsWith(res[r].reason, "backswing");
          all_aborted = all_aborted && (startsWith(res[r].reason, "never returned") ||
                                        startsWith(res[r].reason, "downswing peak"));
        }
      }
    }
  }
  const char* reason_txt = have_rejects ? rejects : "no still moment before the motion";
  const Result& mr = out.main;

  // events
  int64_t i_from;
  double t_end_down = 0;
  const char* hi_conf = weak_addr ? "low" : "high";
  if (out.has_main) {
    setEvent(out.ev[WindowRecord::Onset], mr.t_start, hi_conf);
    setEvent(out.ev[WindowRecord::Top], mr.t_top, hi_conf);
    setEvent(out.ev[WindowRecord::Passage], mr.t_return, hi_conf);
    if (mr.impact) {
      setEvent(out.ev[WindowRecord::Contact], mr.t_impact, weak_addr ? "low" : "medium");
      out.endpoint = "contact";
    } else {
      missEvent(out.ev[WindowRecord::Contact], "no shock found (not proof of no contact)");
      out.endpoint = "passage";
    }
    t_end_down = mr.t_impact;
    i_from = static_cast<int64_t>(searchSorted(in, t_end_down));
    out.address = weak_addr ? "weak" : "still";
  } else {
    if (onset >= 0) {
      setEvent(out.ev[WindowRecord::Onset], tAt(in, static_cast<size_t>(onset)), "medium");
      std::snprintf(out.none_reason, sizeof out.none_reason, "no swing found: %s", reason_txt);
    } else {
      missEvent(out.ev[WindowRecord::Onset], "no motion in the window");
      std::snprintf(out.none_reason, sizeof out.none_reason, "no motion");
    }
    for (int e : {WindowRecord::Top, WindowRecord::Passage, WindowRecord::Contact})
      missEvent(out.ev[e], out.none_reason);
    if (onset >= 0) {
      int64_t im = onset;
      double best = -1;
      for (int64_t i = onset; i < n; ++i) {
        const double w = sampleAt(in, lc, static_cast<size_t>(i)).wn;
        if (w > best) {
          best = w;
          im = i;
        }
      }
      i_from = im;
    } else {
      i_from = n;
    }
  }
  const int64_t fi = i_from < n ? firstQuietRun(in, lc, i_from, n_fin) : -1;
  if (fi >= 0) {
    setEvent(out.ev[WindowRecord::Finish], tAt(in, static_cast<size_t>(fi)), "medium");
  } else if (onset < 0) {
    missEvent(out.ev[WindowRecord::Finish], "no motion");
  } else {
    std::snprintf(out.finish_reason, sizeof out.finish_reason, "no rest within %g s of the downswing",
                  lc.follow_max_s);
    const char* why = win.reason == EndReason::Timeout ? "timeout before the club came to rest"
                    : win.reason == EndReason::Split   ? "the next motion began before a rest"
                    : win.reason == EndReason::Manual  ? "no rest before the end of the recording"
                    : win.reason == EndReason::Follow  ? out.finish_reason
                                                       : "no rest before the window end";
    missEvent(out.ev[WindowRecord::Finish], why);
  }

  const int64_t seg_end = fi >= 0 ? fi : n;
  double peak = 0;
  if (onset >= 0 && onset < seg_end) {
    for (int64_t i = onset; i < seg_end; ++i) peak = std::max(peak, sampleAt(in, lc, static_cast<size_t>(i)).wn);
  }

  // class
  if (out.has_main) {
    out.cls = putt ? LcClass::Putt
                   : (mr.backswing_deg >= lc.full_swing_deg ? LcClass::FullSwing : LcClass::PartialSwing);
    const bool good = !weak_addr && mr.still_s >= 0.4 && mr.gyro_unrecovered_ms == 0 && mr.gaps == 0 && fi >= 0;
    out.cls_conf = good ? "high" : (weak_addr ? "low" : "medium");
  } else if (onset < 0) {
    out.cls = LcClass::NoMotion;
    out.cls_conf = "high";
    std::snprintf(out.cls_reason, sizeof out.cls_reason, "no motion in the window");
  } else if (win.reason == EndReason::Timeout) {
    out.cls = LcClass::Timeout;
    out.cls_conf = "medium";
    std::snprintf(out.cls_reason, sizeof out.cls_reason, "no finish within %g s", lc.timeout_s);
  } else if (peak < lc.handling_peak_dps || (have_rejects && all_backswing)) {
    out.cls = LcClass::Handling;  // slow, or too small a turn: waggles, handling the club
    out.cls_conf = "medium";
    std::snprintf(out.cls_reason, sizeof out.cls_reason, "peak %.0f deg/s; %s", peak, reason_txt);
  } else if (have_rejects && all_aborted) {
    out.cls = LcClass::Aborted;   // a real turn back, but no proper downswing through the address
    out.cls_conf = "medium";
    std::snprintf(out.cls_reason, sizeof out.cls_reason, "%s", reason_txt);
  } else {
    out.cls = LcClass::Uncertain;
    out.cls_conf = "low";
    std::snprintf(out.cls_reason, sizeof out.cls_reason, "%s", reason_txt);
  }

  // metrics with a status
  if (out.has_main) {
    setMetric(out.backswing_s, mr.backswing_s, "measured");
    setMetric(out.downswing_s, mr.downswing_s, "measured");
    setMetric(out.tempo_ratio, mr.tempo_ratio, "derived");
    setMetric(out.backswing_deg, mr.backswing_deg, "estimated");
    setMetric(out.speed_mph, mr.head_speed_mph, "estimated");
    setMetric(out.face_deg, mr.face_angle_open_deg, "experimental");
  }
  const LcEvent& eo = out.ev[WindowRecord::Onset];
  const LcEvent& ef = out.ev[WindowRecord::Finish];
  if (ef.valid && out.has_main) setMetric(out.follow_through_s, ef.t - t_end_down, "measured");
  if (ef.valid && eo.valid) setMetric(out.total_s, ef.t - eo.t, "measured");
  const double g_lim = in.gyro_range_dps * in.gyro_lsb_per_dps;
  const double a_lim = in.acc_range_g * in.acc_lsb_per_g;
  if (onset >= 0 && onset < seg_end) {
    setMetric(out.peak_rate_dps, peak, "measured");
    out.peak_axes_valid = true;
    int32_t mx[3] = {0, 0, 0};
    for (int64_t i = onset; i < seg_end; ++i) {
      for (int a = 0; a < 3; ++a) {
        const int32_t v = std::abs(static_cast<int32_t>(in.samples[6 * i + a]));
        mx[a] = std::max(mx[a], v);
        if (v >= 0.999 * g_lim) out.peak_axes_clipped[a] = true;
      }
    }
    for (int a = 0; a < 3; ++a) out.peak_axes_dps[a] = mx[a] / in.gyro_lsb_per_dps;
  }

  // clipping by phase (samples per axis: gyro x y z, accel x y z)
  const int64_t o = std::max<int64_t>(onset, 0);
  int64_t b[WindowRecord::kMaxPhases][2];
  int np = 0;
  auto phase = [&](const char* name, int64_t a0, int64_t a1) {
    out.phase_name[np] = name;
    b[np][0] = std::min(std::max<int64_t>(0, a0), n);
    b[np][1] = std::min(std::max(a0, a1), n);
    ++np;
  };
  if (out.has_main) {
    const int64_t i_top = static_cast<int64_t>(searchSorted(in, mr.t_top));
    phase("address", 0, o);
    phase("backswing", o, i_top);
    phase("downswing", i_top, i_from);
    phase("follow_through", i_from, seg_end);
  } else {
    phase("before", 0, o);
    phase("motion", o, seg_end);
  }
  phase("finish", seg_end, n);
  out.n_phases = np;
  for (int p = 0; p < np; ++p) {
    for (int64_t i = b[p][0]; i < b[p][1]; ++i) {
      for (int a = 0; a < 6; ++a) {
        const double v = std::abs(static_cast<int32_t>(in.samples[6 * i + a]));
        if (v >= 0.999 * (a < 3 ? g_lim : a_lim)) ++out.phase_clip[p][a];
      }
    }
  }
  out.gaps = static_cast<int>(in.n_gaps);
  for (size_t g = 0; g < in.n_gaps; ++g) out.lost += in.gaps[g].lost;
}

}  // namespace swing

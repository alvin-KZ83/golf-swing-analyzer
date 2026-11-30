#include "feedback.h"

#include <cmath>

namespace swing {
namespace {
struct Spec {
  double target, w0, wmin, wmax;
};
// same values as SPEC in web/feedback.js
constexpr Spec kTempo[2] = {{3.0, 0.40, 0.10, 0.60}, {2.0, 0.25, 0.08, 0.45}};
constexpr Spec kFace[2] = {{0.0, 5.0, 1.5, 9.0}, {0.0, 2.5, 0.8, 4.5}};
// same values as ADAPT in web/feedback.js
constexpr int kMinN = 5;           // swings before a zone adapts (until then: w0)
constexpr double kQ = 0.806;       // coverage per metric; both: 0.806^2 = 0.65
constexpr double kSmooth = 0.0;    // 0 = follow the coverage width directly

void push(double* ring, uint8_t& n, uint8_t& head, double v) {
  ring[head] = v;
  head = static_cast<uint8_t>((head + 1) % kZoneWindow);
  if (n < kZoneWindow) ++n;
}

// Width that covers a share q of the next swing, from n recent errors: the
// order statistic of rank q (n + 1), interpolated (P(next <= x_(k)) = k / (n + 1)).
double coverWidth(const double* ring, int n, double q) {
  double x[kZoneWindow];
  for (int i = 0; i < n; ++i) {  // insertion sort (n <= 15)
    const double v = ring[i];
    int j = i;
    while (j > 0 && x[j - 1] > v) {
      x[j] = x[j - 1];
      --j;
    }
    x[j] = v;
  }
  const double r = q * (n + 1);
  if (r <= 1) return x[0];
  if (r >= n) return x[n - 1];
  const int k = static_cast<int>(std::floor(r));
  return x[k - 1] + (r - k) * (x[k] - x[k - 1]);
}

double clampW(double w, const Spec& sp) { return std::fmin(sp.wmax, std::fmax(sp.wmin, w)); }
}  // namespace

void zonesInit(ZoneState& s, bool putt) {
  s = ZoneState();
  s.putt = putt;
  s.tempo_w = kTempo[putt].w0;
  s.face_w = kFace[putt].w0;
}

Verdict judge(const ZoneState& s, double ratio, double face, bool impact) {
  const Spec& t = kTempo[s.putt];
  const Spec& f = kFace[s.putt];
  const double t_err = std::fabs(ratio - t.target);
  const bool tempo_in = t_err <= s.tempo_w;
  const bool face_judged = impact;
  const double f_err = std::fabs(face - f.target);
  const bool face_in = !face_judged || f_err <= s.face_w;
  Cue cue = Cue::InZone;
  if (!(tempo_in && face_in)) {
    const double dt = tempo_in ? 0 : t_err / s.tempo_w;
    const double df = face_in ? 0 : f_err / s.face_w;
    if (dt >= df) cue = ratio < t.target ? Cue::TempoLow : Cue::TempoHigh;
    else cue = face > f.target ? Cue::FaceOpen : Cue::FaceClosed;
  }
  return Verdict{tempo_in && face_in, tempo_in, face_in, face_judged, cue, t_err, f_err};
}

void zonesUpdate(ZoneState& s, const Verdict& v) {
  ++s.count;
  push(s.err_t, s.n_t, s.head_t, v.t_err);
  if (v.face_judged) push(s.err_f, s.n_f, s.head_f, v.f_err);
  if (s.n_t >= kMinN) {
    const double w = clampW(coverWidth(s.err_t, s.n_t, kQ), kTempo[s.putt]);
    s.tempo_w = kSmooth * s.tempo_w + (1 - kSmooth) * w;
  }
  if (s.n_f >= kMinN) {
    const double w = clampW(coverWidth(s.err_f, s.n_f, kQ), kFace[s.putt]);
    s.face_w = kSmooth * s.face_w + (1 - kSmooth) * w;
  }
}

const char* cueCode(Cue c) {
  switch (c) {
    case Cue::InZone: return "in_zone";
    case Cue::TempoLow: return "tempo_low";
    case Cue::TempoHigh: return "tempo_high";
    case Cue::FaceOpen: return "face_open";
    default: return "face_closed";
  }
}

const char* cueText(Cue c) {
  switch (c) {
    case Cue::InZone: return "In the zone";
    case Cue::TempoLow: return "Smoother, slower takeaway";
    case Cue::TempoHigh: return "Swing through without pausing";
    case Cue::FaceOpen: return "Let the clubface close through impact";
    default: return "Hold the clubface square longer";
  }
}

const char* cueShort(Cue c) {
  switch (c) {
    case Cue::InZone: return "In the zone";
    case Cue::TempoLow: return "Slower takeaway";
    case Cue::TempoHigh: return "Swing through";
    case Cue::FaceOpen: return "Let face close";
    default: return "Hold face square";
  }
}

}  // namespace swing

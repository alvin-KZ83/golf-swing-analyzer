#include "feedback.h"

#include <cmath>

namespace swing {
namespace {
struct Spec {
  double target, w0, wmin, wmax;
};
// same values as SPEC in web/feedback.js (v0.2: wider start for true beginners)
constexpr Spec kTempo[2] = {{3.0, 0.40, 0.10, 0.50}, {2.0, 0.25, 0.08, 0.35}};
constexpr Spec kFace[2] = {{0.0, 5.0, 1.5, 7.0}, {0.0, 2.5, 0.8, 3.5}};
// same values as ADAPT in web/feedback.js (v0.2: steer the overall success rate)
constexpr int kEvery = 5, kWindow = 10, kMinN = 5;
constexpr double kLo = 0.50, kHi = 0.80, kFarLo = 0.35, kFarHi = 0.90;
constexpr double kWiden = 1.15, kWidenFar = 1.25, kNarrow = 0.85, kNarrowFar = 0.75;

void push(uint8_t* ring, uint8_t& n, uint8_t& head, uint8_t v) {
  ring[head] = v;
  head = static_cast<uint8_t>((head + 1) % kWindow);
  if (n < kWindow) ++n;
}
double rate(const uint8_t* ring, uint8_t n) {
  int hits = 0;
  for (int i = 0; i < n; ++i) hits += ring[i];  // ring holds exactly the last n entries
  return static_cast<double>(hits) / n;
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
  return Verdict{tempo_in && face_in, tempo_in, face_in, face_judged, cue};
}

void zonesUpdate(ZoneState& s, const Verdict& v) {
  push(s.hist_t, s.n_t, s.head_t, v.tempo_in ? 1 : 0);
  if (v.face_judged) push(s.hist_f, s.n_f, s.head_f, v.face_in ? 1 : 0);
  push(s.hist_a, s.n_a, s.head_a, v.in_zone ? 1 : 0);
  ++s.count;
  if (s.count % kEvery == 0 && s.n_a >= kMinN) {
    const double r_a = rate(s.hist_a, s.n_a);
    const double r_t = rate(s.hist_t, s.n_t);
    const double r_f = s.n_f >= kMinN ? rate(s.hist_f, s.n_f) : 1.0;
    if (r_a < kLo) {
      const double k = r_a < kFarLo ? kWidenFar : kWiden;
      if (r_t <= r_f) s.tempo_w = clampW(s.tempo_w * k, kTempo[s.putt]);
      else s.face_w = clampW(s.face_w * k, kFace[s.putt]);
    } else if (r_a > kHi) {
      const double k = r_a > kFarHi ? kNarrowFar : kNarrow;
      if (r_t >= r_f) s.tempo_w = clampW(s.tempo_w * k, kTempo[s.putt]);
      else s.face_w = clampW(s.face_w * k, kFace[s.putt]);
    }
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

}  // namespace swing

// Zone feedback (docs/04_presentation_design.md section 4). Twin of web/feedback.js:
// the device and the phone must give the same verdict for the same swing (UX-11).
//
// v0.3 "coverage zones": after each swing, each zone's half-width is set to the
// value that would have covered a share q of the club's recent swings on that metric
// (q = sqrt(0.65), so about 65 % of swings are inside both zones). The zone follows
// the golfer's own spread: it narrows as they get consistent and opens on a bad day.
#pragma once

#include <cstdint>

namespace swing {

enum class Cue : uint8_t { InZone, TempoLow, TempoHigh, FaceOpen, FaceClosed };

constexpr int kZoneWindow = 15;  // recent swings per metric

struct ZoneState {
  bool putt = false;
  double tempo_w = 0.40, face_w = 5.0;          // half-widths for the next swing
  double err_t[kZoneWindow] = {0};              // |tempo ratio - target| of recent swings
  double err_f[kZoneWindow] = {0};              // |face angle| of recent swings with impact
  uint8_t n_t = 0, n_f = 0, head_t = 0, head_f = 0;
  uint32_t count = 0;
};

struct Verdict {
  bool in_zone, tempo_in, face_in, face_judged;
  Cue cue;
  double t_err, f_err;  // the errors this verdict was made from (the zones learn from them)
};

void zonesInit(ZoneState& s, bool putt);
Verdict judge(const ZoneState& s, double ratio, double face_deg, bool impact);
void zonesUpdate(ZoneState& s, const Verdict& v);
const char* cueCode(Cue c);   // "in_zone", "tempo_low", ...
const char* cueText(Cue c);   // phone wording, e.g. "Smoother, slower takeaway"
const char* cueShort(Cue c);  // device wording (fits the 240 px verdict bar), e.g. "Slower takeaway"

}  // namespace swing

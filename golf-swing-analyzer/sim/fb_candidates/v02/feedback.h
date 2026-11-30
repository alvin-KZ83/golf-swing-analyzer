// Zone feedback (docs/04_presentation_design.md section 4). Twin of web/feedback.js:
// the device and the phone must give the same verdict for the same swing (UX-11).
#pragma once

#include <cstdint>

namespace swing {

enum class Cue : uint8_t { InZone, TempoLow, TempoHigh, FaceOpen, FaceClosed };

struct ZoneState {
  bool putt = false;
  double tempo_w = 0.40, face_w = 5.0;   // current half-widths
  uint8_t hist_t[10] = {0}, hist_f[10] = {0}, hist_a[10] = {0};  // tempo / face / overall hits
  uint8_t n_t = 0, n_f = 0, n_a = 0;     // entries in each ring (<= 10)
  uint8_t head_t = 0, head_f = 0, head_a = 0;
  uint32_t count = 0;
};

struct Verdict {
  bool in_zone, tempo_in, face_in, face_judged;
  Cue cue;
};

void zonesInit(ZoneState& s, bool putt);
Verdict judge(const ZoneState& s, double ratio, double face_deg, bool impact);
void zonesUpdate(ZoneState& s, const Verdict& v);
const char* cueCode(Cue c);   // "in_zone", "tempo_low", ...
const char* cueText(Cue c);   // "In the zone", ...

}  // namespace swing

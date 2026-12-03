// StickS3 screen (240 x 135 landscape), docs/04_presentation_design.md section 5.1.
// Drawn into a PSRAM canvas and pushed in one go (no flicker). Called only from the
// main loop. Twin of web/dev/device_ui.js: the host build (test_host/ui_main.cpp) and
// the browser mock (web/dev/device.html) must produce the same draw calls (D-5).
#pragma once

#include <cstdint>

namespace ui {

enum class Screen : uint8_t { Live, Session, Calib, Error };

struct View {
  Screen screen = Screen::Live;
  const char* club = "Driver";   // label
  bool putt = false;             // putt mode (putter, or forced on another club)
  bool ble = false;
  int batt = -1;                 // %, -1 unknown
  uint8_t cap = 0;               // capture: 0 hold still, 1 ready at address, 2 swinging
  uint8_t fb = 0;                // feedback mode: 0 every swing, 1 learning, 2 self-check
  // StickS3 lifecycle capture (docs/09 §5): no still address needed. cap 0 idle, 1 idle and
  // still, 2 swinging, 3 manual recording, 4 waiting for a rest after a timeout
  bool lc = false;
  int recs = 0;                  // manual recording: seconds left
  // last swing
  bool has = false;
  double ratio = 0, mph = 0, face = 0;  // face: + open
  bool impact = false;
  uint8_t conf = 0;              // 0 high, 1 medium, 2 low
  bool part = false;             // a partial swing: tempo only, no verdict, not in the statistics
  // lc: the last motion was not a swing; shown instead of the result until the next swing
  bool rej = false;
  char note[24] = "";            // what it was ("Aborted swing")
  char why1[40] = "";            // why, on up to two lines (the firmware wraps it)
  char why2[40] = "";
  // verdict (lib/swing_core/feedback.h)
  bool inz = false;
  uint8_t cue = 0;               // swing::Cue
  double tw = 0.6;               // tempo half-width the swing was judged with
  double rec[10] = {};           // earlier tempo ratios, this club and session, oldest first
  uint8_t nrec = 0;
  uint8_t hits = 0, n10 = 0;     // in zone among the last n10 swings (this one included)
  // learning mode: swing k of a set of 5; the set summary at k = 5
  uint8_t setk = 0, seth = 0;
  double setm = 0, sets = 0, setfm = 0, setfs = 0;
  // self-check
  bool prompt = false;           // waiting for "how did it feel?"
  int left = 0;                  // seconds left to answer
  int8_t feel = -1;              // -1 not asked, 0 feel and result differ, 1 matched
  // session, this club
  int n = 0, nin = 0, best = 0;
  double rm = 0, rs = 0, sm = 0, ss = 0, fm = 0, fs = 0;
  // calibration / error text
  const char* l1 = "";
  const char* l2 = "";
};

void begin();
void draw(const View& v);

}  // namespace ui

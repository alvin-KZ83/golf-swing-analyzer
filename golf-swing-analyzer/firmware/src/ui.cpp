// StickS3 screen. Line-for-line twin of web/dev/device_ui.js (same calls, same
// coordinates, same strings); web/dev/device.html checks layout, contrast and size
// with the real M5GFX glyphs and compares its draw-call log with this file's (D-5).
#include "ui.h"

#include "display.h"

#include <algorithm>
#include <cmath>
#include <cstdio>
#include <cstring>

namespace ui {
namespace {
M5Canvas* g_canvas = nullptr;

constexpr uint16_t rgb(uint8_t r, uint8_t g, uint8_t b) {
  return static_cast<uint16_t>(((r & 0xF8) << 8) | ((g & 0xFC) << 3) | (b >> 3));
}
// RGB565 (uint16_t: LovyanGFX takes 16-bit colours as RGB565)
constexpr uint16_t kBg = rgb(0, 0, 0), kInk = rgb(255, 255, 255), kDim = rgb(160, 160, 160),
                   kFaint = rgb(80, 80, 80), kGood = rgb(12, 163, 12), kWarn = rgb(250, 178, 25),
                   kNeutral = rgb(58, 58, 58), kCrit = rgb(208, 59, 59), kAccent = rgb(57, 135, 229),
                   kBand = rgb(28, 58, 102), kAxis = rgb(106, 106, 106);
// device wording of the cues (swing::cueShort), indexed by swing::Cue
const char* const kShort[5] = {"In the zone", "Slower takeaway", "Swing through", "Let face close",
                               "Hold face square"};

void header(M5Canvas& g, const View& v) {
  char s[16];
  g.setFont(&fonts::Font2);
  g.setTextDatum(top_left);
  g.setTextColor(kInk);
  g.drawString(v.club, 4, 1);
  int x = 4 + g.textWidth(v.club) + 6;
  if (v.putt && std::strcmp(v.club, "Putter") != 0) {  // putt mode forced on another club
    g.setTextColor(kAccent);
    g.drawString("PUTT", x, 1);
    x += g.textWidth("PUTT") + 6;
  }
  if (v.fb) {
    g.setTextColor(kDim);
    g.drawString(v.fb == 1 ? "LEARN" : "SELF", x, 1);
  }
  g.setTextDatum(top_right);
  int r = 236;
  if (v.batt >= 0) {
    snprintf(s, sizeof s, "%d%%", v.batt);
    g.setTextColor(v.batt < 20 ? kWarn : kInk);
    g.drawString(s, r, 1);
    r -= g.textWidth(s) + 6;
  }
  const char* b = v.ble ? "BLE" : "no BLE";
  g.setTextColor(v.ble ? kAccent : kDim);
  g.drawString(b, r, 1);
  r -= g.textWidth(b) + 8;
  g.fillCircle(r - 4, 9, 4, v.cap == 1 ? kGood : v.cap == 2 ? kWarn : v.cap == 3 ? kCrit : kFaint);
  g.drawFastHLine(0, 18, 240, kFaint);
}

// Verdict bar: status colour + icon + words (never colour alone, UX-1).
// kind 0 neutral, 1 good, 2 warning, 3 critical
void bar(M5Canvas& g, int kind, const char* text) {
  const uint16_t fills[4] = {kNeutral, kGood, kWarn, kCrit};
  const uint16_t fill = fills[kind];
  g.fillRoundRect(2, 21, 236, 32, 6, fill);
  g.fillCircle(19, 37, 11, kBg);
  if (kind == 1) {
    g.drawWideLine(13, 37, 17, 42, 2, kGood);
    g.drawWideLine(17, 42, 25, 31, 2, kGood);
  } else if (kind == 2 || kind == 3) {
    g.fillRect(17, 29, 4, 10, fill);
    g.fillRect(17, 42, 4, 4, fill);
  } else {
    g.fillCircle(19, 37, 3, kInk);
  }
  g.setFont(&fonts::FreeSansBold12pt7b);
  g.setTextDatum(baseline_left);
  g.setTextColor(kind == 1 || kind == 2 ? kBg : kInk);
  g.drawString(text, 36, 45);
}

void plusMinus(M5Canvas& g, int x, int y, uint16_t c) {  // ± drawn as lines (not in the fonts)
  g.drawFastHLine(x, y + 4, 9, c);
  g.drawFastVLine(x + 4, y, 9, c);
  g.drawFastHLine(x, y + 10, 9, c);
}
void degree(M5Canvas& g, int x, int y, uint16_t c) { g.drawCircle(x + 2, y + 2, 2, c); }

// value in Font4 + unit in Font2 on the same baseline; returns the end x
int valueUnit(M5Canvas& g, const char* val, const char* unit, int x, int y, uint16_t cv) {
  g.setFont(&fonts::Font4);
  g.setTextDatum(top_left);
  g.setTextColor(cv);
  g.drawString(val, x, y);
  int e = x + g.textWidth(val);
  if (unit) {
    g.setFont(&fonts::Font2);
    g.setTextColor(kDim);
    g.drawString(unit, e + 3, y + 6);
    e += 3 + g.textWidth(unit);
  }
  return e;
}

void face(M5Canvas& g, double deg, int x, int y, uint16_t cv) {  // "1.2° open"
  char s[16];
  g.setFont(&fonts::Font4);
  g.setTextDatum(top_left);
  g.setTextColor(cv);
  snprintf(s, sizeof s, "%.1f", std::fabs(deg));
  g.drawString(s, x, y);
  const int e = x + g.textWidth(s);
  degree(g, e + 1, y + 2, cv);
  g.setFont(&fonts::Font2);
  g.setTextColor(kDim);
  g.drawString(deg >= 0 ? "open" : "closed", e + 11, y + 6);
}

// zone gauge: band = tempo zone, earlier swings small dots, this swing a big dot
void gauge(M5Canvas& g, const View& v, const double* values, int n, const double* current) {
  const double T = v.putt ? 2 : 3, span = v.putt ? 0.45 : 0.7;
  const int x0 = 6, x1 = 188, y = 117;
  auto X = [&](double r) {
    return x0 + static_cast<int>(std::lround((std::fmin(T + span, std::fmax(T - span, r)) - (T - span)) /
                                             (2 * span) * (x1 - x0)));
  };
  g.drawFastHLine(x0, y, x1 - x0, kAxis);
  g.fillRoundRect(X(T - v.tw), y - 8, X(T + v.tw) - X(T - v.tw), 17, 4, kBand);
  g.drawFastVLine(X(T), y - 9, 19, kAxis);
  for (int i = 0; i < n; ++i) {
    g.fillCircle(X(values[i]), y, 4, kBg);
    g.fillCircle(X(values[i]), y, 3, kDim);
  }
  if (current) {
    g.fillCircle(X(*current), y, 6, kBg);
    g.fillCircle(X(*current), y, 5, kInk);
  }
}

void tempo(M5Canvas& g, double ratio) {
  char s[16];
  g.setFont(&fonts::Font7);
  g.setTextDatum(top_left);
  g.setTextColor(kInk);
  snprintf(s, sizeof s, "%.1f", std::fmin(9.9, ratio));
  g.drawString(s, 4, 57);
  const int e = 4 + g.textWidth(s);
  g.setFont(&fonts::Font4);
  g.drawString(": 1", e + 3, 85);
}

// "1.1° ± 2.3°" in Font4 at (x, y)
void faceSpread(M5Canvas& g, double mean, double sd, int x, int y) {
  char s[16], s2[16];
  g.setFont(&fonts::Font4);
  g.setTextColor(kInk);
  snprintf(s, sizeof s, "%.1f", mean);
  g.drawString(s, x, y);
  const int e = x + g.textWidth(s);
  degree(g, e + 1, y + 2, kInk);
  plusMinus(g, e + 10, y + 5, kDim);
  snprintf(s2, sizeof s2, "%.1f", sd);
  g.drawString(s2, e + 24, y);
  degree(g, e + 24 + g.textWidth(s2) + 1, y + 2, kInk);
}

void live(M5Canvas& g, const View& v) {
  char s[32], s2[16];
  if (v.lc && v.cap == 3) {  // manual recording (docs/09 §5 B)
    bar(g, 0, "Recording");
    g.setFont(&fonts::Font7);
    g.setTextDatum(top_center);
    g.setTextColor(kInk);
    snprintf(s, sizeof s, "%d", v.recs);
    g.drawString(s, 120, 60);
    g.setFont(&fonts::Font2);
    g.setTextColor(kDim);
    g.drawString("seconds left", 120, 114);
    return;
  }
  if (v.rej) {  // the last motion was not a swing, and why (docs/09 §5 A)
    bar(g, 2, "No swing");
    g.setFont(&fonts::Font4);
    g.setTextDatum(top_left);
    g.setTextColor(kInk);
    g.drawString(v.note, 6, 60);
    g.setFont(&fonts::Font2);
    g.setTextColor(kDim);
    if (v.why1[0]) g.drawString(v.why1, 6, 92);
    if (v.why2[0]) g.drawString(v.why2, 6, 110);
    return;
  }
  if (!v.has) {
    if (v.lc) bar(g, 0, v.cap == 2 ? "Swinging" : v.cap == 4 ? "Hold still" : "Ready");
    else bar(g, 0, v.cap == 1 ? "Ready" : v.cap == 2 ? "Swinging" : "Hold still");
    g.setFont(&fonts::Font4);
    g.setTextDatum(top_center);
    g.setTextColor(kInk);
    g.drawString("GolfSense", 120, 62);
    g.setFont(&fonts::Font2);
    g.setTextColor(kDim);
    g.drawString(v.lc ? "Address the ball and swing." : "Address the ball, hold still 1 s.", 120, 94);
    g.drawString(v.lc ? "A short pause first helps." : "Every swing is recorded.", 120, 110);
    return;
  }
  if (v.part) {  // partial swing: no verdict, not in the statistics (docs/09 §5 D)
    bar(g, 0, "Partial swing");
    if (v.fb != 1) tempo(g, v.ratio);  // learning mode: no per-swing numbers (L1)
    g.setFont(&fonts::Font2);
    g.setTextDatum(top_left);
    g.setTextColor(kDim);
    g.drawString("not counted in", 128, 64);
    g.drawString("zones or session", 128, 82);
    return;
  }
  if (v.prompt) {  // self-check: feel first (L3)
    bar(g, 0, "How did it feel?");
    g.setFont(&fonts::Font2);
    g.setTextDatum(top_left);
    g.setTextColor(kDim);
    g.drawString("front key", 10, 66);
    g.drawString("side key", 10, 100);
    g.setFont(&fonts::Font4);
    g.setTextColor(kGood);
    g.drawString("good", 84, 60);
    g.setTextColor(kWarn);
    g.drawString("off", 84, 94);
    g.setTextDatum(top_right);
    g.setTextColor(kDim);
    snprintf(s, sizeof s, "%d", v.left);
    g.drawString(s, 222, 76);
    g.setFont(&fonts::Font2);
    g.drawString("s", 234, 82);
    return;
  }
  if (v.fb == 1 && v.setk > 0 && v.setk < 5) {  // learning: no per-swing result (L1)
    snprintf(s, sizeof s, "Swing %d of 5", v.setk);
    bar(g, 0, s);
    g.setFont(&fonts::Font4);
    g.setTextDatum(top_center);
    g.setTextColor(kInk);
    g.drawString("Feel the swing", 120, 62);
    g.setFont(&fonts::Font2);
    g.setTextColor(kDim);
    g.drawString("summary after 5 swings", 120, 92);
    for (int i = 0; i < 5; ++i) {
      const int cx = 84 + i * 18;
      if (i < v.setk) g.fillCircle(cx, 120, 5, kDim);
      else g.drawCircle(cx, 120, 5, kFaint);
    }
    return;
  }
  if (v.fb == 1 && v.setk == 5) {  // learning: set summary
    snprintf(s, sizeof s, "%d of 5 in zone", v.seth);
    bar(g, v.seth >= 3 ? 1 : 2, s);
    g.setFont(&fonts::Font2);
    g.setTextDatum(top_left);
    g.setTextColor(kDim);
    g.drawString("tempo", 6, 64);
    g.drawString("face", 6, 90);
    snprintf(s, sizeof s, "%.2f", v.setm);
    const int e = valueUnit(g, s, nullptr, 56, 58, kInk);
    plusMinus(g, e + 5, 63, kDim);
    snprintf(s2, sizeof s2, "%.2f", v.sets);
    valueUnit(g, s2, nullptr, e + 19, 58, kInk);
    if (v.impact) faceSpread(g, v.setfm, v.setfs, 56, 84);
    gauge(g, v, v.rec, v.nrec, nullptr);
    return;
  }
  // every swing, or self-check after the answer
  bar(g, v.inz ? 1 : 2, kShort[v.cue < 5 ? v.cue : 0]);
  tempo(g, v.ratio);
  const uint16_t cv = v.conf >= 2 ? kDim : kInk;
  if (v.fb == 2 && v.feel >= 0) {
    g.setFont(&fonts::Font2);
    g.setTextDatum(top_left);
    g.setTextColor(kDim);
    g.drawString("feel", 128, 64);
    g.setFont(&fonts::Font4);
    g.setTextColor(v.feel ? kGood : kWarn);
    g.drawString(v.feel ? "match" : "differs", 158, 58);
  } else if (!v.putt && v.impact) {
    snprintf(s, sizeof s, "%s%ld", v.conf >= 2 ? "~" : "", std::lround(v.mph));
    valueUnit(g, s, "mph", 128, 58, cv);
  } else if (!v.impact) {
    g.setFont(&fonts::Font2);
    g.setTextDatum(top_left);
    g.setTextColor(kDim);
    g.drawString("practice swing", 128, 64);
  }
  if (v.impact) {
    face(g, v.face, 128, 84, cv);
  } else {
    g.setFont(&fonts::Font2);
    g.setTextDatum(top_left);
    g.setTextColor(kDim);
    g.drawString("tempo only", 128, 90);
  }
  gauge(g, v, v.rec, v.nrec, &v.ratio);
  g.setFont(&fonts::Font4);
  g.setTextDatum(top_left);
  g.setTextColor(kInk);
  snprintf(s, sizeof s, "%d", v.hits);
  g.drawString(s, 202, 104);
  const int e = 202 + g.textWidth(s);  // measured in Font4, before the font changes
  g.setFont(&fonts::Font2);
  g.setTextColor(kDim);
  snprintf(s2, sizeof s2, "/%d", v.n10);
  g.drawString(s2, e + 1, 110);
}

void session(M5Canvas& g, const View& v) {
  char s[32], s2[16];
  g.setFont(&fonts::Font4);
  g.setTextDatum(top_left);
  g.setTextColor(kInk);
  g.drawString("Session", 6, 23);
  g.setFont(&fonts::Font2);
  g.setTextColor(kDim);
  snprintf(s, sizeof s, "%d swings", v.n);
  g.drawString(s, 100, 29);
  if (!v.n) {
    g.drawString("No swings with this club yet.", 6, 64);
    return;
  }
  g.drawString("in zone", 6, 60);
  g.drawString("tempo", 6, 86);
  g.drawString(v.putt ? "face" : "speed", 6, 112);
  snprintf(s, sizeof s, "%d/%d", v.nin, v.n);
  int e = valueUnit(g, s, nullptr, 64, 54, kInk);
  if (v.best >= 2) {
    g.setFont(&fonts::Font2);
    g.setTextColor(kDim);
    snprintf(s, sizeof s, "best run %d", v.best);
    g.drawString(s, e + 8, 60);
  }
  snprintf(s, sizeof s, "%.2f", v.rm);
  e = valueUnit(g, s, nullptr, 64, 80, kInk);
  plusMinus(g, e + 5, 85, kDim);
  snprintf(s2, sizeof s2, "%.2f", v.rs);
  valueUnit(g, s2, nullptr, e + 19, 80, kInk);
  if (v.putt) {
    faceSpread(g, v.fm, v.fs, 64, 106);
  } else {
    snprintf(s, sizeof s, "%ld", std::lround(v.sm));
    e = valueUnit(g, s, nullptr, 64, 106, kInk);
    plusMinus(g, e + 5, 111, kDim);
    snprintf(s2, sizeof s2, "%.1f", v.ss);
    valueUnit(g, s2, "mph", e + 19, 106, kInk);
  }
}

void message(M5Canvas& g, const View& v, int kind, const char* title) {
  bar(g, kind, title);
  g.setFont(&fonts::Font2);
  g.setTextDatum(top_left);
  g.setTextColor(kInk);
  g.drawString(v.l1, 6, 64);
  g.drawString(v.l2, 6, 86);
}
}  // namespace

void begin() {
  gsDisplay().setRotation(1);
  gsDisplay().fillScreen(kBg);
  g_canvas = new M5Canvas(&gsDisplay());
  g_canvas->setPsram(true);
  g_canvas->createSprite(gsDisplay().width(), gsDisplay().height());
}

void draw(const View& v) {
  if (!g_canvas) return;
  M5Canvas& g = *g_canvas;
  g.fillScreen(kBg);
  header(g, v);
  switch (v.screen) {
    case Screen::Live: live(g, v); break;
    case Screen::Session: session(g, v); break;
    case Screen::Calib: message(g, v, 0, "Calibration"); break;
    default: message(g, v, 3, "Error"); break;
  }
  g.pushSprite(0, 0);
}

}  // namespace ui

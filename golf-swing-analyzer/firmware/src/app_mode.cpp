// StickS3 mode switch (app_mode.h, docs/03 §6.1): Arduino setup()/loop() for the StickS3 build.
#if !defined(GS_BOARD_P3)
#include "app_mode.h"

#include <Arduino.h>
#include <M5Unified.h>
#include <Preferences.h>
#include <esp_system.h>

namespace appmode {
namespace {
constexpr const char* kNs = "gsmode";  // NVS namespace
Mode g_mode = Mode::Swing;

Mode load() {
  Preferences p;
  uint8_t v = 0;
  if (p.begin(kNs, true)) {  // read-only; fails (default: swing) before the first switch
    v = p.getUChar("mode", 0);
    p.end();
  }
  return v == static_cast<uint8_t>(Mode::Experiment) ? Mode::Experiment : Mode::Swing;
}

bool save(Mode m) {
  Preferences p;
  if (!p.begin(kNs, false)) return false;
  const bool ok = p.putUChar("mode", static_cast<uint8_t>(m)) == 1;
  p.end();
  return ok;
}
}  // namespace

Mode current() { return g_mode; }

const char* name(Mode m) { return m == Mode::Experiment ? "experiment" : "swing"; }

bool parse(const char* s, Mode* m) {
  if (!strcmp(s, "swing")) *m = Mode::Swing;
  else if (!strcmp(s, "experiment") || !strcmp(s, "exp")) *m = Mode::Experiment;
  else return false;
  return true;
}

void splash(const char* title, const char* line, bool warn) {
  auto& d = M5.Display;
  d.startWrite();
  d.fillScreen(TFT_BLACK);
  d.setTextColor(warn ? TFT_ORANGE : TFT_WHITE, TFT_BLACK);
  d.setTextDatum(middle_center);
  d.setFont(&fonts::FreeSansBold12pt7b);
  d.drawString(title, d.width() / 2, 52);
  d.setFont(&fonts::FreeSans9pt7b);
  d.drawString(line, d.width() / 2, 90);
  d.endWrite();
}

void switchTo(Mode m) {
  const bool ok = save(m);
  Serial.printf("mode: switching to %s%s; restarting\n", name(m), ok ? "" : " (NOT SAVED: NVS write failed)");
  Serial.flush();
  splash(m == Mode::Experiment ? "Experiment mode" : "Swing mode", ok ? "Starting..." : "Could not save the mode", !ok);
  delay(ok ? 600 : 2000);
  esp_restart();
}

}  // namespace appmode

void setup() {
  appmode::g_mode = appmode::load();
  if (appmode::g_mode == appmode::Mode::Experiment) experimentSetup();
  else swingSetup();
  Serial.printf("mode: %s (double-press the side key to switch)\n", appmode::name(appmode::g_mode));
}

void loop() {
  if (appmode::g_mode == appmode::Mode::Experiment) experimentLoop();
  else swingLoop();
}
#endif

// Host runner for src/ui.cpp (check D-5): draws every scenario of
// web/dev/device_scenarios.txt through the fake M5 canvas (fake_m5/M5Unified.h) and
// prints the draw-call log, one "== name" block per scenario.
//   ui_host web/dev/device_scenarios.txt > web/dev/device_cpp_log.txt
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <fstream>
#include <sstream>
#include <string>
#include <vector>

#include "M5Unified.h"
#include "ui.h"

int main(int argc, char** argv) {
  if (argc < 2) {
    std::fprintf(stderr, "usage: %s device_scenarios.txt\n", argv[0]);
    return 2;
  }
  std::ifstream in(argv[1]);
  if (!in) return 2;
  ui::begin();
  std::string line;
  while (std::getline(in, line)) {
    if (line.empty() || line[0] == '#') continue;
    std::istringstream ss(line);
    std::string name, kv;
    if (!(ss >> name)) continue;
    ui::View v;
    std::string club = "Driver", l1, l2;
    while (ss >> kv) {
      const size_t eq = kv.find('=');
      if (eq == std::string::npos) continue;
      const std::string k = kv.substr(0, eq);
      std::string val = kv.substr(eq + 1);
      for (char& c : val) if (c == '_') c = ' ';
      const double d = std::atof(val.c_str());
      if (k == "screen") v.screen = val == "session" ? ui::Screen::Session : val == "calib" ? ui::Screen::Calib
                                    : val == "error" ? ui::Screen::Error : ui::Screen::Live;
      else if (k == "club") club = val;
      else if (k == "l1") l1 = val;
      else if (k == "l2") l2 = val;
      else if (k == "putt") v.putt = d != 0;
      else if (k == "ble") v.ble = d != 0;
      else if (k == "batt") v.batt = static_cast<int>(d);
      else if (k == "cap") v.cap = static_cast<uint8_t>(d);
      else if (k == "fb") v.fb = static_cast<uint8_t>(d);
      else if (k == "has") v.has = d != 0;
      else if (k == "ratio") v.ratio = d;
      else if (k == "mph") v.mph = d;
      else if (k == "face") v.face = d;
      else if (k == "impact") v.impact = d != 0;
      else if (k == "conf") v.conf = static_cast<uint8_t>(d);
      else if (k == "inz") v.inz = d != 0;
      else if (k == "cue") v.cue = static_cast<uint8_t>(d);
      else if (k == "tw") v.tw = d;
      else if (k == "hits") v.hits = static_cast<uint8_t>(d);
      else if (k == "n10") v.n10 = static_cast<uint8_t>(d);
      else if (k == "setk") v.setk = static_cast<uint8_t>(d);
      else if (k == "seth") v.seth = static_cast<uint8_t>(d);
      else if (k == "setm") v.setm = d;
      else if (k == "sets") v.sets = d;
      else if (k == "setfm") v.setfm = d;
      else if (k == "setfs") v.setfs = d;
      else if (k == "prompt") v.prompt = d != 0;
      else if (k == "left") v.left = static_cast<int>(d);
      else if (k == "feel") v.feel = static_cast<int8_t>(d);
      else if (k == "n") v.n = static_cast<int>(d);
      else if (k == "nin") v.nin = static_cast<int>(d);
      else if (k == "best") v.best = static_cast<int>(d);
      else if (k == "rm") v.rm = d;
      else if (k == "rs") v.rs = d;
      else if (k == "sm") v.sm = d;
      else if (k == "ss") v.ss = d;
      else if (k == "fm") v.fm = d;
      else if (k == "fs") v.fs = d;
      else if (k == "lc") v.lc = d != 0;
      else if (k == "recs") v.recs = static_cast<int>(d);
      else if (k == "part") v.part = d != 0;
      else if (k == "rej") v.rej = d != 0;
      else if (k == "note") std::snprintf(v.note, sizeof v.note, "%s", val.c_str());
      else if (k == "why1") std::snprintf(v.why1, sizeof v.why1, "%s", val.c_str());
      else if (k == "why2") std::snprintf(v.why2, sizeof v.why2, "%s", val.c_str());
      else if (k == "rec") {
        std::istringstream rs(val);
        std::string item;
        while (std::getline(rs, item, ',') && v.nrec < 10) v.rec[v.nrec++] = std::atof(item.c_str());
      } else {
        std::fprintf(stderr, "%s: unknown key %s\n", name.c_str(), k.c_str());
        return 1;
      }
    }
    v.club = club.c_str();
    v.l1 = l1.c_str();
    v.l2 = l2.c_str();
    fakeLog().clear();
    ui::draw(v);
    std::printf("== %s\n", name.c_str());
    for (const std::string& s : fakeLog()) std::printf("%s\n", s.c_str());
  }
  return 0;
}

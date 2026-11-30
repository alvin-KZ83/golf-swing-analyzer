// Persistent storage on LittleFS: settings and the swing log (DR-2).
#pragma once

#include <cstddef>
#include <cstdint>

#include "app_config.h"
#include "feedback.h"

namespace store {

struct Settings {
  int club = 0;              // index into app::kClubs
  char hand = 'R';
  bool putt_mode = false;    // forced on for the putter
  uint32_t next_id = 1;
  bool mount_cal[app::kNumClubs] = {false};
  double R_cs[app::kNumClubs][3][3] = {};   // calibrated mount per club (SR-9)
  double lever[app::kNumClubs] = {};        // 0 = use the default (FR-11 re-fit)
  // Part 2 feedback (docs/04 section 4)
  uint8_t fb = 0;            // feedback mode: 0 every swing, 1 learning, 2 self-check
  bool zone_auto = true;     // false: zones fixed at their current widths
  swing::ZoneState zone[app::kNumClubs];    // per club; putt mode on any club uses the putter's
  Settings();                // zones initialised for each club's kind
};

bool begin();
bool load(Settings& s);
bool save(const Settings& s);
// Append one swing record (one JSON line). Rotates the log above ~512 KB.
bool appendSwing(const char* json);
// Calls fn(json_line) for every stored swing with id > after_id. Returns the count.
size_t forEachSwingAfter(uint32_t after_id, void (*fn)(const char* line, void* ctx), void* ctx);

}  // namespace store

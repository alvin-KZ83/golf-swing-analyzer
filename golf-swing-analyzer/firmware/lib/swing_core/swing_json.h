// swing_json — swing record (schema 1, docs/03_interfaces.md §5) as JSON text, and the
// lifecycle record (schema 2: "swing" or "reject", StickS3) built from a WindowRecord.
#pragma once

#include <cstddef>
#include <cstdint>

#include "lifecycle.h"
#include "swing_core.h"

namespace swing {

struct RecordMeta {
  uint32_t id = 0;
  uint32_t ts = 0;           // unix seconds (0 = clock not set)
  const char* club = "driver";
  const char* mode = "full"; // "full" | "putt"
  char hand = 'R';           // 'R' | 'L' (face signs are mirrored for 'L')
  // zone verdict (feedback.h), judged on the recorded (rounded) values below
  bool zone = false;         // false: no "zone" object (e.g. replayed records)
  bool zone_in = false;
  const char* zone_cue = "in_zone";
  double zone_tw = 0, zone_fw = 0;  // half-widths the swing was judged with
};

// The values as written in the record (ratio 0.01, face 0.1 deg, mirrored for 'L'),
// parsed back: the phone's JSON parser yields exactly these doubles, so a verdict
// computed from them on the device is reproduced on the phone (UX-11).
double recordedRatio(const Result& r);
double recordedFace(const Result& r, char hand);

// Writes the record into buf (NUL-terminated). Returns the length, or 0 if the
// buffer is too small. 700 bytes is always enough.
size_t formatSwingJson(const Result& r, const RecordMeta& m, char* buf, size_t len);

// Schema 2 (StickS3 lifecycle): {"t":"swing",...} for full swings, partial swings and putts,
// with every schema-1 field kept; {"t":"reject",...} for every other class. Both carry the
// class, events with confidence or the reason they are missing, metrics with a status,
// follow-through, total duration, clipping by phase and sample loss. Returns the length, or 0
// if the buffer is too small (kWindowJsonMax is always enough).
constexpr size_t kWindowJsonMax = 2048;
size_t formatWindowJson(const WindowRecord& w, const RecordMeta& m, double fs, char* buf, size_t len);

}  // namespace swing

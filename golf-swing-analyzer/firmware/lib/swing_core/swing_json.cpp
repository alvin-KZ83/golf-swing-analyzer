#include "swing_json.h"

#include <cstdio>
#include <cstdlib>

namespace swing {

namespace {
double asWritten(const char* fmt, double v) {
  char b[32];
  std::snprintf(b, sizeof b, fmt, v);
  return std::strtod(b, nullptr);
}
}  // namespace

double recordedRatio(const Result& r) { return asWritten("%.2f", r.tempo_ratio); }
double recordedFace(const Result& r, char hand) {
  return asWritten("%.1f", (hand == 'L' ? -1.0 : 1.0) * r.face_angle_open_deg);
}

size_t formatSwingJson(const Result& r, const RecordMeta& m, char* buf, size_t len) {
  const double mirror = m.hand == 'L' ? -1.0 : 1.0;  // "open" always means open
  int n = std::snprintf(
      buf, len,
      "{\"t\":\"swing\",\"schema\":1,\"id\":%lu,\"ts\":%lu,\"club\":\"%s\",\"mode\":\"%s\",\"hand\":\"%c\","
      "\"tempo\":{\"back_s\":%.3f,\"down_s\":%.3f,\"ratio\":%.2f},"
      "\"backswing_deg\":%.1f,"
      "\"speed\":{\"head_mph\":%.1f,\"head_omega_mph\":%.1f,\"club_impact_dps\":%.0f,"
      "\"club_peak_dps\":%.0f,\"peak_before_ms\":%.0f},"
      "\"face\":{\"angle_deg\":%.1f,\"twist_deg\":%.1f,\"closure_dps\":%.0f},"
      "\"address\":{\"shaft_deg\":%.1f},"
      "\"impact\":%s,"
      "\"quality\":{\"gyro_sat_ms\":%.1f,\"gyro_unrec_ms\":%.1f,\"acc_sat_ms\":%.1f,"
      "\"gaps\":%d,\"still_s\":%.2f,\"conf\":\"%s\"}",
      static_cast<unsigned long>(m.id), static_cast<unsigned long>(m.ts), m.club, m.mode, m.hand,
      r.backswing_s, r.downswing_s, r.tempo_ratio, r.backswing_deg, r.head_speed_mph,
      r.head_speed_omega_mph, r.club_rate_impact_dps, r.club_rate_peak_dps,
      r.peak_before_impact_ms, mirror * r.face_angle_open_deg, mirror * r.face_twist_open_deg,
      mirror * r.roll_rate_impact_dps, r.shaft_angle_address_deg, r.impact ? "true" : "false",
      r.gyro_saturated_ms, r.gyro_unrecovered_ms, r.accel_saturated_ms, r.gaps, r.still_s,
      confidenceName(r.confidence));
  if (n < 0 || static_cast<size_t>(n) >= len) return 0;
  const int z = m.zone ? std::snprintf(buf + n, len - n, ",\"zone\":{\"in\":%s,\"cue\":\"%s\",\"tw\":%.4f,\"fw\":%.3f}}",
                                       m.zone_in ? "true" : "false", m.zone_cue, m.zone_tw, m.zone_fw)
                       : std::snprintf(buf + n, len - n, "}");
  if (z < 0 || static_cast<size_t>(n + z) >= len) return 0;
  return static_cast<size_t>(n + z);
}

}  // namespace swing

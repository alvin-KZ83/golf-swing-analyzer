// lifecycle_json — the schema-2 record (StickS3 lifecycle; docs/03_interfaces.md) built from a
// WindowRecord. Kept apart from swing_json.cpp so builds without the lifecycle (p3, the v0.3
// host tests) do not need lifecycle.cpp.
#include <cstdarg>
#include <cstdio>

#include "lifecycle.h"
#include "swing_json.h"

namespace swing {

namespace {
struct Writer {
  char* buf;
  size_t len;
  size_t n = 0;
  bool ok = true;
  void f(const char* fmt, ...) __attribute__((format(printf, 2, 3)));
  void str(const char* s) {  // a JSON string (our own texts; escape quotes and controls anyway)
    put('"');
    for (; s && *s; ++s) {
      const unsigned char c = static_cast<unsigned char>(*s);
      if (c == '"' || c == '\\') { put('\\'); put(static_cast<char>(c)); }
      else if (c < 0x20) f("\\u%04x", c);
      else put(static_cast<char>(c));
    }
    put('"');
  }
  void put(char c) {
    if (!ok || n + 1 >= len) { ok = false; return; }
    buf[n++] = c;
    buf[n] = 0;
  }
};

void Writer::f(const char* fmt, ...) {
  if (!ok) return;
  va_list ap;
  va_start(ap, fmt);
  const int w = std::vsnprintf(buf + n, len - n, fmt, ap);
  va_end(ap);
  if (w < 0 || n + static_cast<size_t>(w) >= len) { ok = false; return; }
  n += static_cast<size_t>(w);
}

void metric(Writer& o, bool& first, const char* name, const LcMetric& m, const char* fmt, double scale = 1.0,
            const char* endpoint = nullptr) {
  o.f("%s\"%s\":{\"v\":", first ? "" : ",", name);
  first = false;
  if (m.valid) o.f(fmt, scale * m.v);
  else o.f("null");
  o.f(",\"st\":\"%s\"", m.status);
  if (endpoint && m.valid) o.f(",\"end\":\"%s\"", endpoint);
  o.f("}");
}
}  // namespace

size_t formatWindowJson(const WindowRecord& w, const RecordMeta& m, double fs, char* buf, size_t len) {
  if (len == 0) return 0;
  buf[0] = 0;
  Writer o{buf, len};
  const bool swing = w.has_main && isSwingClass(w.cls);
  const double mirror = m.hand == 'L' ? -1.0 : 1.0;  // "open" always means open
  o.f("{\"t\":\"%s\",\"schema\":2,\"id\":%lu,\"ts\":%lu,\"club\":\"%s\",\"mode\":\"%s\",\"hand\":\"%c\"",
      swing ? "swing" : "reject", static_cast<unsigned long>(m.id), static_cast<unsigned long>(m.ts), m.club,
      m.mode, m.hand);
  if (swing) {  // every schema-1 field, same formats
    const Result& r = w.main;
    o.f(",\"tempo\":{\"back_s\":%.3f,\"down_s\":%.3f,\"ratio\":%.2f},"
        "\"backswing_deg\":%.1f,"
        "\"speed\":{\"head_mph\":%.1f,\"head_omega_mph\":%.1f,\"club_impact_dps\":%.0f,"
        "\"club_peak_dps\":%.0f,\"peak_before_ms\":%.0f},"
        "\"face\":{\"angle_deg\":%.1f,\"twist_deg\":%.1f,\"closure_dps\":%.0f},"
        "\"address\":{\"shaft_deg\":%.1f},"
        "\"impact\":%s,"
        "\"quality\":{\"gyro_sat_ms\":%.1f,\"gyro_unrec_ms\":%.1f,\"acc_sat_ms\":%.1f,"
        "\"gaps\":%d,\"still_s\":%.2f,\"conf\":\"%s\"}",
        r.backswing_s, r.downswing_s, r.tempo_ratio, r.backswing_deg, r.head_speed_mph,
        r.head_speed_omega_mph, r.club_rate_impact_dps, r.club_rate_peak_dps, r.peak_before_impact_ms,
        mirror * r.face_angle_open_deg, mirror * r.face_twist_open_deg, mirror * r.roll_rate_impact_dps,
        r.shaft_angle_address_deg, r.impact ? "true" : "false", r.gyro_saturated_ms, r.gyro_unrecovered_ms,
        r.accel_saturated_ms, r.gaps, r.still_s, confidenceName(r.confidence));
  }
  o.f(",\"alg\":\"lc-0.2\",\"cls\":\"%s\",\"cls_conf\":\"%s\",\"cls_reason\":", lcClassName(w.cls), w.cls_conf);
  if (w.cls_reason[0]) o.str(w.cls_reason);
  else o.f("null");
  o.f(",\"end\":\"%s\",\"addr\":", endReasonName(w.win.reason));
  if (w.address) o.f("\"%s\"", w.address);
  else o.f("null");
  o.f(",\"win\":{\"k0\":%ld,\"n\":%lu,\"fs\":%.3f}", static_cast<long>(w.win.k0),
      static_cast<unsigned long>(w.win.n), fs);
  static const char* const kEv[WindowRecord::kEvents] = {"onset", "top", "passage", "contact", "finish"};
  o.f(",\"ev\":{");
  for (int e = 0; e < WindowRecord::kEvents; ++e) {
    const LcEvent& x = w.ev[e];
    o.f("%s\"%s\":", e ? "," : "", kEv[e]);
    if (x.valid) {
      o.f("{\"t\":%.4f,\"c\":\"%s\"}", x.t, x.conf);
    } else {
      o.f("{\"t\":null,\"why\":");
      o.str(x.reason);
      o.f("}");
    }
  }
  o.f("},\"m\":{");
  bool first = true;
  metric(o, first, "back_s", w.backswing_s, "%.3f");
  metric(o, first, "down_s", w.downswing_s, "%.3f", 1.0, w.endpoint);
  metric(o, first, "ratio", w.tempo_ratio, "%.2f", 1.0, w.endpoint);
  metric(o, first, "follow_s", w.follow_through_s, "%.3f", 1.0, w.endpoint);
  metric(o, first, "total_s", w.total_s, "%.3f");
  metric(o, first, "backswing_deg", w.backswing_deg, "%.1f");
  metric(o, first, "speed_mph", w.speed_mph, "%.1f");
  metric(o, first, "face_deg", w.face_deg, "%.1f", mirror);
  metric(o, first, "peak_dps", w.peak_rate_dps, "%.0f");
  if (w.peak_axes_valid) {
    o.f(",\"peak_axes_dps\":[%.0f,%.0f,%.0f],\"peak_axes_clip\":[%s,%s,%s]", w.peak_axes_dps[0],
        w.peak_axes_dps[1], w.peak_axes_dps[2], w.peak_axes_clipped[0] ? "true" : "false",
        w.peak_axes_clipped[1] ? "true" : "false", w.peak_axes_clipped[2] ? "true" : "false");
  }
  o.f("},\"clip_ms\":{");
  for (int p = 0; p < w.n_phases; ++p) {
    o.f("%s\"%s\":[", p ? "," : "", w.phase_name[p]);
    for (int a = 0; a < 6; ++a) o.f("%s%.1f", a ? "," : "", w.phase_clip[p][a] * 1000.0 / fs);
    o.f("]");
  }
  o.f("},\"loss\":{\"gaps\":%d,\"lost\":%ld}", w.gaps, static_cast<long>(w.lost));
  if (swing && m.zone) {
    o.f(",\"zone\":{\"in\":%s,\"cue\":\"%s\",\"tw\":%.4f,\"fw\":%.3f}", m.zone_in ? "true" : "false",
        m.zone_cue, m.zone_tw, m.zone_fw);
  }
  o.f("}");
  return o.ok ? o.n : 0;
}

}  // namespace swing

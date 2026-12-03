// Host runner for lib/swing_core/lifecycle (docs/09 step C2).
// Usage: lifecycle_host <vector.txt>  -> a JSON array, one object per captured window.
// sim/compare_lifecycle.py writes the vectors (same format as sim/export_vectors.py, plus
// "# lc <putter 0|1>" and "# manual <sample position> <seconds>" lines), builds this program and
// compares its output with sim/swingsim/lifecycle.py (and the club trace with analysis.club_trace).
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <sstream>
#include <string>
#include <utility>
#include <vector>

#include "lifecycle.h"
#include "swing_core.h"
#include "swing_json.h"

using namespace swing;

namespace {
void num(const char* key, bool valid, double v, bool comma = true) {
  if (valid) std::printf("%s\"%s\":%.17g", comma ? "," : "", key, v);
  else std::printf("%s\"%s\":null", comma ? "," : "", key);
}
void text(const char* key, const char* s) {
  if (!s) { std::printf(",\"%s\":null", key); return; }
  std::printf(",\"%s\":\"", key);
  for (; *s; ++s) {
    if (*s == '"' || *s == '\\') std::putchar('\\');
    std::putchar(*s);
  }
  std::putchar('"');
}
}  // namespace

int main(int argc, char** argv) {
  if (argc < 2) {
    std::fprintf(stderr, "usage: %s vector.txt\n", argv[0]);
    return 2;
  }
  FILE* fh = std::fopen(argv[1], "r");
  if (!fh) {
    std::fprintf(stderr, "cannot open %s\n", argv[1]);
    return 2;
  }
  Input in;
  Config cfg;
  LifecycleConfig lc;
  bool putter_lc = false;
  std::vector<std::pair<size_t, double>> manual;
  std::vector<int32_t> k;
  std::vector<int16_t> s;
  char line[512];
  while (std::fgets(line, sizeof line, fh)) {
    if (line[0] == '#') {
      std::istringstream is(line + 1);
      std::string key;
      is >> key;
      if (key == "fs") is >> in.fs;
      else if (key == "lsb") is >> in.gyro_lsb_per_dps >> in.acc_lsb_per_g;
      else if (key == "range") is >> in.gyro_range_dps >> in.acc_range_g;
      else if (key == "R_cs") for (auto& r : cfg.R_cs) for (double& v : r) is >> v;
      else if (key == "mount") is >> cfg.mount.roll_deg >> cfg.mount.radial_offset_m >> cfg.mount.along_shaft_from_hands_m;
      else if (key == "club") { int p; is >> cfg.club.hands_to_head_m >> p; cfg.club.putter = p; }
      else if (key == "flags") { int a, b; is >> a >> b; cfg.sat_reconstruct = a; cfg.speed_rigid = b; }
      else if (key == "impact") is >> cfg.impact_jerk_g_per_ms >> cfg.impact_gyro_drop_dps_per_ms;
      else if (key == "lever") is >> cfg.hands_lever_m;
      else if (key == "lc") { int p; is >> p; putter_lc = p; }
      else if (key == "manual") { size_t at; double sec; is >> at >> sec; manual.emplace_back(at, sec); }
      continue;
    }
    long v[7];
    if (std::sscanf(line, "%ld %ld %ld %ld %ld %ld %ld", &v[0], &v[1], &v[2], &v[3], &v[4], &v[5], &v[6]) == 7) {
      k.push_back(static_cast<int32_t>(v[0]));
      for (int i = 1; i < 7; ++i) s.push_back(static_cast<int16_t>(v[i]));
    }
  }
  std::fclose(fh);
  if (cfg.club.putter) cfg.applyPuttDefaults();
  lc.fs = in.fs;
  lc.gyro_lsb_per_dps = in.gyro_lsb_per_dps;
  lc.acc_lsb_per_g = in.acc_lsb_per_g;
  if (putter_lc) lc.applyPutterDefaults();

  LifecycleCapture cap(0, lc);
  Analyzer an(cap.capacity());
  std::vector<int16_t> ws;
  std::vector<int32_t> wk;
  std::vector<Gap> wg;
  WindowInfo info;
  static WindowRecord rec;
  static char json[kWindowJsonMax];
  size_t max_json = 0;
  int count = 0;
  std::printf("[");
  for (size_t i = 0; i < k.size(); ++i) {
    for (const auto& m : manual)
      if (m.first == i) cap.armManual(m.second);
    if (!cap.push(k[i], s.data() + 6 * i)) continue;
    const size_t n = cap.takeWindow(ws, wk, wg, info);
    if (n == 0) continue;
    Input wi = in;
    wi.samples = ws.data();
    wi.k = wk.data();
    wi.n = n;
    wi.gaps = wg.data();
    wi.n_gaps = wg.size();
    analyzeWindow(an, wi, cfg, lc, info, rec);
    RecordMeta meta;
    meta.id = static_cast<uint32_t>(count + 1);
    meta.club = cfg.club.putter ? "putter" : "driver";
    meta.mode = cfg.putt_mode ? "putt" : "full";
    const size_t jl = formatWindowJson(rec, meta, in.fs, json, sizeof json);
    if (jl > max_json) max_json = jl;

    std::printf("%s{\"k0\":%ld,\"n\":%lu,\"onset\":%ld,\"finish\":%ld", count ? "," : "", static_cast<long>(info.k0),
                static_cast<unsigned long>(info.n), static_cast<long>(info.onset), static_cast<long>(info.finish));
    text("end", endReasonName(info.reason));
    num("peak_dps", true, info.peak_dps);
    std::printf(",\"downswing\":%s", info.downswing ? "true" : "false");
    text("cls", lcClassName(rec.cls));
    text("cls_conf", rec.cls_conf);
    text("cls_reason", rec.cls_reason[0] ? rec.cls_reason : nullptr);
    text("address", rec.address);
    text("endpoint", rec.endpoint);
    static const char* const kEv[] = {"onset", "top", "passage", "contact", "finish"};
    std::printf(",\"events\":{");
    for (int e = 0; e < WindowRecord::kEvents; ++e) {
      const LcEvent& x = rec.ev[e];
      std::printf("%s\"%s\":{", e ? "," : "", kEv[e]);
      num("t", x.valid, x.t, false);
      text("conf", x.valid ? x.conf : nullptr);
      text("reason", x.valid ? nullptr : x.reason);
      std::printf("}");
    }
    std::printf("},\"metrics\":{");
    const std::pair<const char*, const LcMetric*> ms[] = {
        {"backswing_s", &rec.backswing_s}, {"downswing_s", &rec.downswing_s}, {"tempo_ratio", &rec.tempo_ratio},
        {"follow_through_s", &rec.follow_through_s}, {"total_s", &rec.total_s},
        {"backswing_deg", &rec.backswing_deg}, {"speed_mph", &rec.speed_mph}, {"face_deg", &rec.face_deg},
        {"peak_rate_dps", &rec.peak_rate_dps}};
    bool first = true;
    for (const auto& m : ms) {
      std::printf("%s\"%s\":{", first ? "" : ",", m.first);
      first = false;
      num("v", m.second->valid, m.second->v, false);
      text("status", m.second->status);
      std::printf("}");
    }
    std::printf("},\"peak_axes\":");
    if (rec.peak_axes_valid)
      std::printf("[%.17g,%.17g,%.17g],\"peak_axes_clipped\":[%s,%s,%s]", rec.peak_axes_dps[0], rec.peak_axes_dps[1],
                  rec.peak_axes_dps[2], rec.peak_axes_clipped[0] ? "true" : "false",
                  rec.peak_axes_clipped[1] ? "true" : "false", rec.peak_axes_clipped[2] ? "true" : "false");
    else
      std::printf("null,\"peak_axes_clipped\":null");
    std::printf(",\"clip\":{");
    for (int p = 0; p < rec.n_phases; ++p) {
      std::printf("%s\"%s\":[", p ? "," : "", rec.phase_name[p]);
      for (int a = 0; a < 6; ++a) std::printf("%s%d", a ? "," : "", static_cast<int>(rec.phase_clip[p][a]));
      std::printf("]");
    }
    std::printf("},\"loss\":{\"gaps\":%d,\"lost\":%ld}", rec.gaps, static_cast<long>(rec.lost));
    std::printf(",\"record\":%s", jl ? json : "null");
    // club trace for the 3D view (docs/09 step F), swings only, as the stick sends it
    static ClubTrace trace;
    if (rec.has_main && isSwingClass(rec.cls) && an.clubTrace(wi, cfg, rec.main, trace)) {
      std::printf(",\"trace\":{\"t0\":%.17g,\"dt\":%.17g,\"step\":%d,\"n\":%lu,\"q\":[", trace.t0, trace.dt,
                  trace.step, static_cast<unsigned long>(trace.n));
      for (size_t j = 0; j < trace.n; ++j)
        std::printf("%s%d,%d,%d,%d", j ? "," : "", trace.q[j][0], trace.q[j][1], trace.q[j][2], trace.q[j][3]);
      std::printf("]}");
    } else {
      std::printf(",\"trace\":null");
    }
    std::printf("}");
    ++count;
  }
  std::printf("]\n");
  std::fprintf(stderr, "windows %d, longest record %lu bytes, overwritten %lu\n", count,
               static_cast<unsigned long>(max_json), static_cast<unsigned long>(cap.windowsOverwritten()));
  return 0;
}

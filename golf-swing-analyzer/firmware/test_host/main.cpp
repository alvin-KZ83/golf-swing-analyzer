// Host test runner for lib/swing_core (SR-8).
// Usage: swing_host <vector.txt>  -> prints a JSON array of results to stdout.
// Vectors are produced by sim/export_vectors.py; sim/compare_cpp.py builds this
// program, runs it on every vector and compares with the Python reference.
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <sstream>
#include <string>
#include <vector>

#include "swing_capture.h"
#include "swing_core.h"
#include "swing_json.h"

using namespace swing;

int main(int argc, char** argv) {
  bool capture_mode = false;
  const char* path = nullptr;
  for (int a = 1; a < argc; ++a) {
    if (std::strcmp(argv[a], "--capture") == 0) capture_mode = true;
    else path = argv[a];
  }
  if (!path) {
    std::fprintf(stderr, "usage: %s [--capture] vector.txt\n", argv[0]);
    return 2;
  }
  FILE* fh = std::fopen(path, "r");
  if (!fh) {
    std::fprintf(stderr, "cannot open %s\n", path);
    return 2;
  }
  Input in;
  Config cfg;
  std::vector<Gap> gaps;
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
      else if (key == "gaps") { Gap g; while (is >> g.index >> g.lost) gaps.push_back(g); }
      else if (key == "impact") is >> cfg.impact_jerk_g_per_ms >> cfg.impact_gyro_drop_dps_per_ms;
      else if (key == "lever") is >> cfg.hands_lever_m;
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
  in.samples = s.data();
  in.k = k.data();
  in.n = k.size();
  in.gaps = gaps.data();
  in.n_gaps = gaps.size();

  Analyzer an(in.n);
  Result res[16];
  double t_offset[16] = {0};
  size_t m = 0;
  if (!capture_mode) {
    m = an.analyze(in, cfg, res, 16);
  } else {
    // stream the recording through the online capture, analyse each window
    CaptureConfig cc;
    cc.fs = in.fs;
    cc.gyro_lsb_per_dps = in.gyro_lsb_per_dps;
    cc.acc_lsb_per_g = in.acc_lsb_per_g;
    SwingCapture cap(static_cast<size_t>(8.5 * in.fs), cc);
    std::vector<int16_t> ws;
    std::vector<int32_t> wk;
    std::vector<Gap> wg;
    for (size_t i = 0; i < in.n && m < 16; ++i) {
      if (!cap.push(in.k[i], in.samples + 6 * i)) continue;
      const size_t wn = cap.takeWindow(ws, wk, wg);
      if (wn == 0) continue;
      // absolute index of the window's first sample
      const int32_t k0 = in.k[i] - wk[wn - 1];
      Input wi = in;
      wi.samples = ws.data();
      wi.k = wk.data();
      wi.n = wn;
      wi.gaps = wg.data();
      wi.n_gaps = wg.size();
      Result wr[4];
      const size_t got = an.analyze(wi, cfg, wr, 4);
      for (size_t g = 0; g < got && m < 16; ++g) {
        res[m] = wr[g];
        t_offset[m] = k0 / in.fs;
        ++m;
      }
    }
  }
  std::printf("[");
  for (size_t i = 0; i < m; ++i) {
    Result& r = res[i];
    r.t_start += t_offset[i];
    r.t_top += t_offset[i];
    r.t_impact += t_offset[i];
    r.t_return += t_offset[i];
    r.t_finish += t_offset[i];
    std::printf("%s{\"ok\":%s,\"reason\":\"%s\"", i ? "," : "", r.ok ? "true" : "false", r.reason);
    if (r.ok) {
      RecordMeta meta;
      meta.id = static_cast<uint32_t>(i + 1);
      meta.club = cfg.club.putter ? "putter" : "driver";
      meta.mode = cfg.putt_mode ? "putt" : "full";
      char rec[700];
      const size_t rl = formatSwingJson(r, meta, rec, sizeof rec);
      std::printf(",\"record\":%s", rl ? rec : "null");
      std::printf(",\"events\":{\"t_start\":%.9g,\"t_top\":%.9g,\"t_impact\":%.9g,\"t_return\":%.9g,\"t_finish\":%.9g}",
                  r.t_start, r.t_top, r.t_impact, r.t_return, r.t_finish);
      std::printf(",\"metrics\":{\"backswing_s\":%.9g,\"downswing_s\":%.9g,\"tempo_ratio\":%.9g,"
                  "\"backswing_deg\":%.9g,\"head_speed_mph\":%.9g,\"head_speed_omega_mph\":%.9g,"
                  "\"head_speed_rigid_mph\":%.9g,\"hand_speed_mps\":%.9g,\"club_rate_impact_dps\":%.9g,"
                  "\"club_rate_peak_dps\":%.9g,\"peak_before_impact_ms\":%.9g,\"roll_rate_impact_dps\":%.9g,"
                  "\"face_twist_open_deg\":%.9g,\"face_angle_open_deg\":%.9g,\"shaft_angle_address_deg\":%.9g,"
                  "\"impact\":%s}",
                  r.backswing_s, r.downswing_s, r.tempo_ratio, r.backswing_deg, r.head_speed_mph,
                  r.head_speed_omega_mph, r.head_speed_rigid_mph, r.hand_speed_mps, r.club_rate_impact_dps,
                  r.club_rate_peak_dps, r.peak_before_impact_ms, r.roll_rate_impact_dps,
                  r.face_twist_open_deg, r.face_angle_open_deg, r.shaft_angle_address_deg,
                  r.impact ? "true" : "false");
      std::printf(",\"quality\":{\"gyro_saturated_ms\":%.9g,\"gyro_unrecovered_ms\":%.9g,"
                  "\"accel_saturated_ms\":%.9g,\"gaps\":%d,\"still_s\":%.9g,\"confidence\":\"%s\"}",
                  r.gyro_saturated_ms, r.gyro_unrecovered_ms, r.accel_saturated_ms, r.gaps, r.still_s,
                  confidenceName(r.confidence));
    }
    std::printf("}");
  }
  std::printf("]\n");
  return 0;
}

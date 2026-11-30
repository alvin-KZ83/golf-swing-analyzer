// GolfSense firmware v0.4 — M5Stack StickS3 or the GolfSense product board (GS_BOARD_P3),
// clamped on the shaft below the grip. Board differences live in board.h / app_config.h.
//
// Tasks (design doc section 6):
//   imuTask      core 1, high priority: IMU FIFO every 4 ms -> SwingCapture;
//                also keys + battery (on the StickS3 they share the internal I2C
//                bus with the IMU, so all that traffic stays on one task).
//   analysisTask core 0: swing::Analyzer on each captured window -> record ->
//                flash log + BLE + screen.
//   loop()       core 1, low priority: buttons, BLE commands, calibration, screen.
#include <Arduino.h>
#include <ArduinoJson.h>

#include <atomic>
#include <cmath>
#include <vector>

#include "app_config.h"
#include "ble_link.h"
#include "board.h"
#include "store.h"
#include "swing_capture.h"
#include "swing_core.h"
#include "swing_json.h"
#include "ui.h"

namespace {

ImuDriver g_imu;
std::atomic<uint32_t> g_activity_ms{0};  // last swing or key press (auto power-off)
swing::SwingCapture* g_cap = nullptr;
swing::Analyzer* g_an = nullptr;

// window handed from imuTask to analysisTask
std::vector<int16_t> g_win_s;
std::vector<int32_t> g_win_k;
std::vector<swing::Gap> g_win_g;
std::atomic<bool> g_win_busy{false};
SemaphoreHandle_t g_win_ready = nullptr;
std::atomic<uint32_t> g_windows_dropped{0};

// last analysed raw window, for {"c":"raw"}
std::vector<int16_t> g_last_s;
std::atomic<uint32_t> g_last_id{0};
double g_last_fs = app::kOdrNominal;
SemaphoreHandle_t g_last_mtx = nullptr;

// settings + shared state
store::Settings g_set;
SemaphoreHandle_t g_set_mtx = nullptr;
std::atomic<int> g_batt{-1};
uint32_t g_epoch_base = 0, g_epoch_ms = 0;  // set by {"c":"time"}
char g_name[24] = "GolfSense";

// buttons (read in imuTask, handled in loop)
std::atomic<uint8_t> g_btn{0};
constexpr uint8_t BTN_A_CLICK = 1, BTN_A_HOLD = 2, BTN_B_CLICK = 4, BTN_B_HOLD = 8;

// mount calibration (SR-9): 0 idle, 1 pose-1 collecting, 2 pose-1 done,
// 3 pose-2 collecting, 4 both done (loop computes and stores)
std::atomic<int> g_cal{0};
double g_cal_sum[3] = {0, 0, 0};
uint32_t g_cal_n = 0;
double g_cal_up1[3], g_cal_up2[3];

// session statistics (Welford)
struct Stat {
  int n = 0;
  double mean = 0, m2 = 0;
  void add(double x) {
    ++n;
    const double d = x - mean;
    mean += d / n;
    m2 += d * (x - mean);
  }
  double sd() const { return n > 1 ? std::sqrt(m2 / (n - 1)) : 0.0; }
};

// This power-on session, per zone key (club, or the putter for putt mode).
// Guarded by g_view_mtx (it only feeds the screen).
struct ClubSession {
  double ratio[10] = {}, face[10] = {};   // last 10 swings (recorded values), ring
  bool in[10] = {}, imp[10] = {};
  uint8_t n = 0, head = 0;
  Stat r, v, f;                           // tempo, speed (full swings with impact), face (impact)
  int n_sw = 0, n_in = 0, streak = 0, best = 0;
  // i-th of the last k entries, oldest first (k <= n)
  int idx(int i, int k) const { return (head + 10 - k + i) % 10; }
};
ClubSession g_sess[app::kNumClubs];
int g_set_count = 0;  // learning mode: swings since the mode was chosen (any club)

// self-check (L3): the feel question after a swing; answered by a key or by the phone
struct Prompt {
  bool active = false;
  uint32_t id = 0, until_ms = 0;
  bool in_zone = false;
};
Prompt g_prompt;                    // guarded by g_view_mtx
std::atomic<int> g_feel_cmd{-1};    // answer from the phone: 1 good, 0 off (id in g_feel_id)
std::atomic<uint32_t> g_feel_id{0};
constexpr uint32_t kPromptMs = 8000;

// screen
ui::View g_view;
SemaphoreHandle_t g_view_mtx = nullptr;
std::atomic<bool> g_view_dirty{true};

// ------------------------------------------------------------------ helpers
uint32_t nowEpoch() { return g_epoch_base ? g_epoch_base + (millis() - g_epoch_ms) / 1000 : 0; }

bool isQuiet(const int16_t s[6]) {
  const double gx = s[0] / app::kGyroLsbPerDps, gy = s[1] / app::kGyroLsbPerDps,
               gz = s[2] / app::kGyroLsbPerDps;
  const double ax = s[3] / app::kAccLsbPerG, ay = s[4] / app::kAccLsbPerG, az = s[5] / app::kAccLsbPerG;
  return std::sqrt(gx * gx + gy * gy + gz * gz) < 8.0 &&
         std::fabs(std::sqrt(ax * ax + ay * ay + az * az) - 1.0) < 0.08;
}

const app::ClubProfile& club() { return app::kClubs[g_set.club]; }
bool puttMode() { return club().putter || g_set.putt_mode; }
// zones and session statistics are kept per club; putts on any club count as the putter's
int zoneKey() {
  if (!puttMode()) return g_set.club;
  for (int i = 0; i < app::kNumClubs; ++i)
    if (app::kClubs[i].putter) return i;
  return g_set.club;
}
const char* fbName(uint8_t fb) { return fb == 1 ? "learning" : fb == 2 ? "self" : "every"; }

void buildConfig(swing::Config& cfg) {
  xSemaphoreTake(g_set_mtx, portMAX_DELAY);
  const int c = g_set.club;
  const app::ClubProfile& cp = app::kClubs[c];
  cfg.club.hands_to_head_m = cp.length_m - app::kGripCentreFromButtM;
  cfg.club.putter = cp.putter;
  cfg.mount.roll_deg = app::kMountRollDeg;
  cfg.mount.radial_offset_m = app::kMountRadialM;
  cfg.mount.along_shaft_from_hands_m = app::kMountAlongM;
  if (g_set.mount_cal[c]) memcpy(cfg.R_cs, g_set.R_cs[c], sizeof(cfg.R_cs));
  else swing::nominalMount(app::kMountRollDeg, cfg.R_cs);
  cfg.hands_lever_m = g_set.lever[c] > 0 ? g_set.lever[c] : cp.lever_m;
  cfg.speed_rigid = app::kSpeedRigid;  // StickS3: accel clips on the shaft (SR-12) -> gyro model
  const bool putt = cp.putter || g_set.putt_mode;
  xSemaphoreGive(g_set_mtx);
  if (putt) cfg.applyPuttDefaults();
}

void sendStatus() {
  const char* st = "idle";
  if (g_cal.load() != 0) st = "calib";
  else if (g_cap->state() == swing::SwingCapture::State::Address) st = "address";
  else if (g_cap->state() == swing::SwingCapture::State::Motion) st = "swing";
  int n_sw = 0;
  xSemaphoreTake(g_view_mtx, portMAX_DELAY);
  for (const ClubSession& cs : g_sess) n_sw += cs.n_sw;
  xSemaphoreGive(g_view_mtx);
  char b[400];
  xSemaphoreTake(g_set_mtx, portMAX_DELAY);
  const swing::ZoneState& z = g_set.zone[zoneKey()];
  const int n = snprintf(b, sizeof b,
                         "{\"t\":\"status\",\"state\":\"%s\",\"club\":\"%s\",\"mode\":\"%s\",\"hand\":\"%c\","
                         "\"batt\":%d,\"odr_meas\":%.1f,\"mount_cal\":%s,\"n_swings\":%d,\"skipped\":%lu,"
                         "\"last_id\":%lu,\"lever\":%.3f,\"fb\":\"%s\",\"zone\":\"%s\",\"tw\":%.4f,\"fw\":%.3f}",
                         st, club().name, puttMode() ? "putt" : "full", g_set.hand, g_batt.load(),
                         g_imu.measuredOdr(), g_set.mount_cal[g_set.club] ? "true" : "false", n_sw,
                         static_cast<unsigned long>(g_imu.skippedFrames()),
                         static_cast<unsigned long>(g_set.next_id - 1),
                         g_set.lever[g_set.club] > 0 ? g_set.lever[g_set.club] : club().lever_m,
                         fbName(g_set.fb), g_set.zone_auto ? "auto" : "fixed", z.tempo_w, z.face_w);
  xSemaphoreGive(g_set_mtx);
  if (n > 0) ble::sendJson(b, n);
}

void sendHello() {
  char b[200];
  const int n = snprintf(b, sizeof b,
                         "{\"t\":\"hello\",\"fw\":\"%s\",\"proto\":%d,\"imu\":\"%s\",\"odr\":%.0f,"
                         "\"name\":\"%s\",\"mount\":\"shaft clamp, %.0f deg roll\"}",
                         app::kFwVersion, app::kProtoVersion, app::kImuName, app::kOdrNominal, g_name,
                         app::kMountRollDeg);
  if (n > 0) ble::sendJson(b, n);
}

void sendLog(const char* msg) {
  char b[200];
  const int n = snprintf(b, sizeof b, "{\"t\":\"log\",\"msg\":\"%s\"}", msg);
  if (n > 0) ble::sendJson(b, n);
  Serial.println(msg);
}

void updateHeader() {
  xSemaphoreTake(g_view_mtx, portMAX_DELAY);
  g_view.club = club().label;
  g_view.putt = puttMode();
  g_view.fb = g_set.fb;
  g_view.ble = ble::connected();
  g_view.batt = g_batt.load();
  xSemaphoreGive(g_view_mtx);
  g_view_dirty = true;
}

// Session numbers of the current club for the session screen. Call with g_view_mtx held.
void fillSessionView(int key) {
  const ClubSession& cs = g_sess[key];
  g_view.n = cs.n_sw;
  g_view.nin = cs.n_in;
  g_view.best = cs.best;
  g_view.rm = cs.r.mean;
  g_view.rs = cs.r.sd();
  g_view.sm = cs.v.mean;
  g_view.ss = cs.v.sd();
  g_view.fm = cs.f.mean;
  g_view.fs = cs.f.sd();
}

// Self-check answer (1 good, 0 off; -1 timed out). Call with g_view_mtx held.
void finishPrompt(int answer, bool from_device) {
  if (!g_prompt.active) return;
  g_prompt.active = false;
  g_view.prompt = false;
  g_view.feel = answer < 0 ? -1 : ((answer == 1) == g_prompt.in_zone ? 1 : 0);
  g_view_dirty = true;
  if (from_device && answer >= 0) {  // tell the phone (it shows its own question too)
    char b[96];
    const int n = snprintf(b, sizeof b, "{\"t\":\"feel\",\"id\":%lu,\"feel\":\"%s\",\"match\":%s}",
                           static_cast<unsigned long>(g_prompt.id), answer ? "good" : "off",
                           g_view.feel == 1 ? "true" : "false");
    if (n > 0) ble::sendJson(b, n);
  }
}

// ------------------------------------------------------------------ IMU task
void onSample(int32_t k, const int16_t s[6], void*) {
  const int cal = g_cal.load(std::memory_order_relaxed);
  if (cal == 1 || cal == 3) {  // collect 2 s of stillness for the calibration pose
    if (isQuiet(s)) {
      for (int a = 0; a < 3; ++a) g_cal_sum[a] += s[3 + a] / app::kAccLsbPerG * swing::kG;
      ++g_cal_n;
    } else {
      g_cal_sum[0] = g_cal_sum[1] = g_cal_sum[2] = 0;
      g_cal_n = 0;
    }
    if (g_cal_n >= 2 * app::kOdrNominal) {
      double* up = cal == 1 ? g_cal_up1 : g_cal_up2;
      for (int a = 0; a < 3; ++a) up[a] = g_cal_sum[a] / g_cal_n;
      g_cal = cal + 1;
      g_view_dirty = true;
    }
    return;  // no swing capture while calibrating
  }
  if (!g_cap->push(k, s)) return;
  if (g_win_busy.load()) {
    g_cap->dropWindow();
    ++g_windows_dropped;
    return;
  }
  if (g_cap->takeWindow(g_win_s, g_win_k, g_win_g) > 0) {
    g_win_busy = true;
    xSemaphoreGive(g_win_ready);
  }
}

void imuTask(void*) {
  TickType_t last = xTaskGetTickCount();
  uint32_t tick = 0;
  swing::SwingCapture::State prev = swing::SwingCapture::State::Idle;
  for (;;) {
    g_imu.poll(onSample, nullptr);
    if ((++tick % 4) == 0) {  // ~60 Hz: keys (StickS3: shares the I2C bus with the IMU)
      const board::Keys k = board::pollKeys();
      uint8_t b = 0;
      if (k.a_click) b |= BTN_A_CLICK;
      if (k.a_hold) b |= BTN_A_HOLD;
      if (k.b_click) b |= BTN_B_CLICK;
      if (k.b_hold) b |= BTN_B_HOLD;
      if (b) {
        g_btn |= b;
        g_activity_ms = millis();
      }
    }
    if ((tick % 2500) == 1) g_batt = board::batteryPercent();  // every ~10 s
    if (g_cap->state() != prev) {
      prev = g_cap->state();
      g_view_dirty = true;
    }
    vTaskDelayUntil(&last, pdMS_TO_TICKS(app::kImuPollMs));
  }
}

// ------------------------------------------------------------------ analysis task
void handleResult(const swing::Result& r, double fs) {
  g_activity_ms = millis();
  swing::RecordMeta meta;
  xSemaphoreTake(g_set_mtx, portMAX_DELAY);
  meta.id = g_set.next_id++;
  meta.club = club().name;
  meta.mode = puttMode() ? "putt" : "full";
  meta.hand = g_set.hand;
  // zone verdict (docs/04 section 4), judged on the values as recorded (UX-11)
  const int key = zoneKey();
  const bool putt = puttMode();
  swing::ZoneState& z = g_set.zone[key];
  const double ratio = swing::recordedRatio(r), face = swing::recordedFace(r, meta.hand);
  const swing::Verdict v = swing::judge(z, ratio, face, r.impact);
  meta.zone = true;
  meta.zone_in = v.in_zone;
  meta.zone_cue = swing::cueCode(v.cue);
  meta.zone_tw = z.tempo_w;
  meta.zone_fw = z.face_w;
  if (g_set.zone_auto) swing::zonesUpdate(z, v);
  const uint8_t fb = g_set.fb;
  store::save(g_set);
  xSemaphoreGive(g_set_mtx);
  meta.ts = nowEpoch();

  char rec[700];
  const size_t n = swing::formatSwingJson(r, meta, rec, sizeof rec);
  if (n == 0) return;
  store::appendSwing(rec);
  Serial.println(rec);

  xSemaphoreTake(g_last_mtx, portMAX_DELAY);
  g_last_s.assign(g_win_s.begin(), g_win_s.end());
  g_last_fs = fs;
  g_last_id = meta.id;
  xSemaphoreGive(g_last_mtx);

  xSemaphoreTake(g_view_mtx, portMAX_DELAY);
  ClubSession& cs = g_sess[key];
  // gauge: the earlier swings of this club (before adding this one)
  g_view.nrec = 0;
  for (int i = 0; i < cs.n; ++i) g_view.rec[g_view.nrec++] = cs.ratio[cs.idx(i, cs.n)];
  cs.ratio[cs.head] = ratio;
  cs.face[cs.head] = face;
  cs.in[cs.head] = v.in_zone;
  cs.imp[cs.head] = r.impact;
  cs.head = (cs.head + 1) % 10;
  if (cs.n < 10) ++cs.n;
  cs.r.add(ratio);
  if (r.impact && !putt) cs.v.add(r.head_speed_mph);
  if (r.impact) cs.f.add(face);
  ++cs.n_sw;
  if (v.in_zone) {
    ++cs.n_in;
    if (++cs.streak > cs.best) cs.best = cs.streak;
  } else {
    cs.streak = 0;
  }
  int hits = 0;
  for (int i = 0; i < cs.n; ++i) hits += cs.in[i];
  g_view.screen = ui::Screen::Live;
  g_view.has = true;
  g_view.ratio = ratio;
  g_view.mph = r.head_speed_mph;
  g_view.face = face;
  g_view.impact = r.impact;
  g_view.conf = static_cast<uint8_t>(r.confidence);
  g_view.inz = v.in_zone;
  g_view.cue = static_cast<uint8_t>(v.cue);
  g_view.tw = meta.zone_tw;
  g_view.hits = static_cast<uint8_t>(hits);
  g_view.n10 = cs.n;
  g_view.fb = fb;
  // learning mode (L1): no per-swing result; a summary of the last 5 at the end of a set
  g_view.setk = 0;
  if (fb == 1) {
    ++g_set_count;
    g_view.setk = static_cast<uint8_t>((g_set_count - 1) % 5 + 1);
    if (g_view.setk == 5) {
      const int k = cs.n < 5 ? cs.n : 5;
      Stat sr, sf;
      int sh = 0;
      g_view.nrec = 0;
      for (int i = 0; i < k; ++i) {
        const int j = cs.idx(i, k);
        sr.add(cs.ratio[j]);
        if (cs.imp[j]) sf.add(cs.face[j]);
        sh += cs.in[j];
        g_view.rec[g_view.nrec++] = cs.ratio[j];
      }
      g_view.seth = static_cast<uint8_t>(sh);
      g_view.setm = sr.mean;
      g_view.sets = sr.sd();
      g_view.setfm = sf.mean;
      g_view.setfs = sf.sd();
      g_view.impact = sf.n > 0;  // show the face line if any swing in the set had impact
    }
  }
  // self-check (L3): ask first, then show the result
  g_view.feel = -1;
  g_prompt.active = fb == 2;
  g_view.prompt = g_prompt.active;
  if (g_prompt.active) {
    g_prompt.id = meta.id;
    g_prompt.until_ms = millis() + kPromptMs;
    g_prompt.in_zone = v.in_zone;
    g_view.left = kPromptMs / 1000;
  }
  fillSessionView(key);
  xSemaphoreGive(g_view_mtx);
  g_view_dirty = true;

  ble::sendJson(rec, n);  // after the swing has finished (SR-7)
}

void analysisTask(void*) {
  swing::Result res[4];
  for (;;) {
    xSemaphoreTake(g_win_ready, portMAX_DELAY);
    swing::Input in;
    in.samples = g_win_s.data();
    in.k = g_win_k.data();
    in.n = g_win_k.size();
    in.fs = g_imu.measuredOdr();
    in.gyro_lsb_per_dps = app::kGyroLsbPerDps;
    in.acc_lsb_per_g = app::kAccLsbPerG;
    in.gyro_range_dps = app::kGyroRangeDps;
    in.acc_range_g = app::kAccRangeG;
    in.gaps = g_win_g.data();
    in.n_gaps = g_win_g.size();
    swing::Config cfg;
    buildConfig(cfg);
    const uint32_t t0 = millis();
    const size_t m = g_an->analyze(in, cfg, res, 4);
    const uint32_t dt = millis() - t0;
    for (size_t i = 0; i < m; ++i) {
      if (res[i].ok) handleResult(res[i], in.fs);
      else Serial.printf("motion rejected: %s\n", res[i].reason);
    }
    Serial.printf("analysis %u ms (SR-6 <= 200 ms), %u samples\n", static_cast<unsigned>(dt),
                  static_cast<unsigned>(in.n));
    g_win_busy = false;
  }
}

// ------------------------------------------------------------------ commands
void sendLine(const char* line, void*) { ble::sendJson(line, strlen(line)); }

void startCalibration(int step) {
  g_cal_sum[0] = g_cal_sum[1] = g_cal_sum[2] = 0;
  g_cal_n = 0;
  g_cal = step == 1 ? 1 : 3;
  g_view_dirty = true;
}

void handleCommand(const char* text) {
  JsonDocument d;
  if (deserializeJson(d, text)) {
    sendLog("bad command");
    return;
  }
  const char* c = d["c"] | "";
  if (!strcmp(c, "status")) {
    sendStatus();
  } else if (!strcmp(c, "set")) {
    xSemaphoreTake(g_set_mtx, portMAX_DELAY);
    if (d["club"].is<const char*>())
      for (int i = 0; i < app::kNumClubs; ++i)
        if (!strcmp(d["club"], app::kClubs[i].name)) g_set.club = i;
    if (d["hand"].is<const char*>()) g_set.hand = (d["hand"].as<const char*>()[0] == 'L') ? 'L' : 'R';
    if (d["mode"].is<const char*>()) g_set.putt_mode = !strcmp(d["mode"], "putt");
    bool fb_changed = false;
    if (d["fb"].is<const char*>()) {  // feedback mode (docs/04 section 4.3)
      const uint8_t fb = !strcmp(d["fb"], "learning") ? 1 : !strcmp(d["fb"], "self") ? 2 : 0;
      fb_changed = fb != g_set.fb;
      g_set.fb = fb;
    }
    if (d["zone"].is<const char*>()) g_set.zone_auto = strcmp(d["zone"], "fixed") != 0;
    store::save(g_set);
    xSemaphoreGive(g_set_mtx);
    if (fb_changed) {
      xSemaphoreTake(g_view_mtx, portMAX_DELAY);
      g_set_count = 0;
      g_prompt.active = false;
      g_view.prompt = false;
      g_view.setk = 0;
      g_view.feel = -1;
      xSemaphoreGive(g_view_mtx);
    }
    updateHeader();
    sendStatus();
  } else if (!strcmp(c, "zone")) {  // {"c":"zone","reset":true}: current club back to the start
    if (d["reset"] | false) {
      xSemaphoreTake(g_set_mtx, portMAX_DELAY);
      const int key = zoneKey();
      swing::zonesInit(g_set.zone[key], app::kClubs[key].putter);
      store::save(g_set);
      xSemaphoreGive(g_set_mtx);
    }
    sendStatus();
  } else if (!strcmp(c, "feel")) {  // the phone answered the self-check question
    g_feel_id = d["id"] | 0u;
    g_feel_cmd = strcmp(d["feel"] | "", "good") == 0 ? 1 : 0;
  } else if (!strcmp(c, "lever")) {  // FR-11: the app re-fits the speed lever
    const double v = d["value"] | 0.0;
    xSemaphoreTake(g_set_mtx, portMAX_DELAY);
    if (v >= 0 && v < 0.5) g_set.lever[g_set.club] = v;  // 0 = back to default
    store::save(g_set);
    xSemaphoreGive(g_set_mtx);
    sendStatus();
  } else if (!strcmp(c, "cal")) {
    const int step = d["step"] | 1;
    if (step == 2 && g_cal.load() != 2) sendLog("do calibration step 1 first");
    else startCalibration(step);
  } else if (!strcmp(c, "sync")) {
    store::forEachSwingAfter(d["after"] | 0u, sendLine, nullptr);
  } else if (!strcmp(c, "raw")) {
    const uint32_t id = d["id"] | 0u;
    xSemaphoreTake(g_last_mtx, portMAX_DELAY);
    if (id == g_last_id && !g_last_s.empty()) {
      char b[200];
      const int n = snprintf(b, sizeof b,
                             "{\"t\":\"raw_begin\",\"id\":%lu,\"n\":%u,\"fs\":%.3f,\"lsb_g\":%.3f,"
                             "\"lsb_a\":%.1f,\"fmt\":\"i16x6\"}",
                             static_cast<unsigned long>(id), static_cast<unsigned>(g_last_s.size() / 6),
                             g_last_fs, app::kGyroLsbPerDps, app::kAccLsbPerG);
      ble::sendJson(b, n);
      ble::send(reinterpret_cast<const uint8_t*>(g_last_s.data()), g_last_s.size() * 2, 2);
      const int m = snprintf(b, sizeof b, "{\"t\":\"raw_end\",\"id\":%lu}", static_cast<unsigned long>(id));
      ble::sendJson(b, m);
    } else {
      sendLog("raw data only kept for the last swing");
    }
    xSemaphoreGive(g_last_mtx);
  } else if (!strcmp(c, "time")) {
    g_epoch_base = d["epoch"] | 0u;
    g_epoch_ms = millis();
  } else {
    sendLog("unknown command");
  }
}

void showError(const char* l1, const char* l2) {
  xSemaphoreTake(g_view_mtx, portMAX_DELAY);
  g_view.screen = ui::Screen::Error;
  g_view.l1 = l1;
  g_view.l2 = l2;
  xSemaphoreGive(g_view_mtx);
  ui::draw(g_view);
}

}  // namespace

// ------------------------------------------------------------------ Arduino
void setup() {
  board::begin();  // StickS3: M5.begin() (also uploads the BMI270 blob); P3: display, keys, ADC
  Serial.begin(115200);
  g_set_mtx = xSemaphoreCreateMutex();
  g_view_mtx = xSemaphoreCreateMutex();
  g_last_mtx = xSemaphoreCreateMutex();
  g_win_ready = xSemaphoreCreateBinary();
  ui::begin();

  if (!store::begin()) Serial.println("LittleFS mount failed");
  store::load(g_set);

  // large buffers: > 4 KB allocations go to PSRAM (StickS3 8 MB, product module 2 MB)
  swing::CaptureConfig ccfg;
  ccfg.fs = app::kOdrNominal;
  ccfg.gyro_lsb_per_dps = app::kGyroLsbPerDps;
  ccfg.acc_lsb_per_g = app::kAccLsbPerG;
  ccfg.max_motion_s = app::kMaxMotionS;
  g_cap = new swing::SwingCapture(app::kRingSamples, ccfg);
  g_an = new swing::Analyzer(app::kMaxWindow);
  g_win_s.reserve(6 * app::kMaxWindow);
  g_win_k.reserve(app::kMaxWindow);
  g_win_g.reserve(64);
  g_last_s.reserve(6 * app::kMaxWindow);
  Serial.printf("free PSRAM %u, free internal %u\n", static_cast<unsigned>(ESP.getFreePsram()),
                static_cast<unsigned>(heap_caps_get_free_size(MALLOC_CAP_INTERNAL)));

  Serial.printf("%s, IMU %s at %.0f Hz\n", app::kBoardName, app::kImuName, app::kOdrNominal);
  if (!g_imu.begin()) {
    showError("IMU init failed:", g_imu.lastError());
    return;  // stay on the error screen
  }

  const uint64_t mac = ESP.getEfuseMac();
  snprintf(g_name, sizeof g_name, "GolfSense-%02X%02X", static_cast<unsigned>((mac >> 32) & 0xFF),
           static_cast<unsigned>((mac >> 40) & 0xFF));
  ble::begin(g_name);

  xTaskCreatePinnedToCore(imuTask, "imu", 6144, nullptr, 5, nullptr, 1);
  xTaskCreatePinnedToCore(analysisTask, "analysis", 12288, nullptr, 3, nullptr, 0);
  updateHeader();
}

void loop() {
  if (!g_cap || g_view.screen == ui::Screen::Error) {
    delay(100);
    return;
  }
  // power (product board): battery cut-off (docs/05 §3.3 E11) and auto power-off when idle
#if defined(GS_BOARD_P3)
  static uint32_t last_pwr = 0;
  static int low_count = 0;
  if (millis() - last_pwr > 10000) {
    last_pwr = millis();
    const bool usb = board::usbPower();
    if (!usb && board::batteryVolts() < app::kBatteryCutoffV) {
      if (++low_count >= 3) {  // 30 s below the cut-off, so a swing's current dip does not trigger it
        showError("Battery empty.", "Charge with USB-C.");
        delay(3000);
        board::powerOff(false);  // KEY1 wakes it
      }
    } else {
      low_count = 0;
    }
    if (!usb && millis() - g_activity_ms.load() > 10UL * 60 * 1000) {
      g_imu.armWakeOnMotion();   // picking the club up wakes it
      board::powerOff(true);
    }
  }
#endif
  // buttons (docs/03_interfaces.md section 6)
  uint8_t b = g_btn.exchange(0);
  // self-check question open: front key = good, side key = off (not club / screen)
  xSemaphoreTake(g_view_mtx, portMAX_DELAY);
  if (g_prompt.active) {
    int answer = (b & BTN_A_CLICK) ? 1 : (b & BTN_B_CLICK) ? 0 : -1;
    const bool from_device = answer >= 0;
    b &= static_cast<uint8_t>(~(BTN_A_CLICK | BTN_B_CLICK));
    const int cmd = g_feel_cmd.exchange(-1);
    if (answer < 0 && cmd >= 0 && g_feel_id.load() == g_prompt.id) answer = cmd;
    if (answer >= 0) {
      finishPrompt(answer, from_device);
    } else if (static_cast<int32_t>(millis() - g_prompt.until_ms) >= 0) {
      finishPrompt(-1, false);  // no answer: show the result anyway
    } else {
      const int left = static_cast<int>((g_prompt.until_ms - millis() + 999) / 1000);
      if (left != g_view.left) {
        g_view.left = left;
        g_view_dirty = true;
      }
    }
  } else {
    g_feel_cmd = -1;
  }
  xSemaphoreGive(g_view_mtx);
  if (b & BTN_A_CLICK) {
    xSemaphoreTake(g_set_mtx, portMAX_DELAY);
    g_set.club = (g_set.club + 1) % app::kNumClubs;
    store::save(g_set);
    xSemaphoreGive(g_set_mtx);
    xSemaphoreTake(g_view_mtx, portMAX_DELAY);
    g_view.has = false;  // new club: "Ready" until its first swing
    xSemaphoreGive(g_view_mtx);
    updateHeader();
    sendStatus();
  }
  if (b & BTN_A_HOLD) startCalibration(g_cal.load() == 2 ? 2 : 1);
  if (b & BTN_B_CLICK) {
    xSemaphoreTake(g_set_mtx, portMAX_DELAY);
    const int key = zoneKey();
    xSemaphoreGive(g_set_mtx);
    xSemaphoreTake(g_view_mtx, portMAX_DELAY);
    fillSessionView(key);
    g_view.screen = g_view.screen == ui::Screen::Session ? ui::Screen::Live : ui::Screen::Session;
    xSemaphoreGive(g_view_mtx);
    g_view_dirty = true;
  }
  if (b & BTN_B_HOLD) {
    xSemaphoreTake(g_set_mtx, portMAX_DELAY);
    g_set.putt_mode = !g_set.putt_mode;
    store::save(g_set);
    xSemaphoreGive(g_set_mtx);
    updateHeader();
    sendStatus();
  }

  // BLE
  static bool was_connected = false;
  if (ble::takeJustConnected()) {
    delay(300);  // let the app subscribe to notifications
    sendHello();
    sendStatus();
  }
  if (ble::connected() != was_connected) {
    was_connected = ble::connected();
    updateHeader();
  }
  char cmd[256];
  while (ble::popCommand(cmd, sizeof cmd)) handleCommand(cmd);

  // calibration flow
  const int cal = g_cal.load();
  if (cal == 4) {
    double R[3][3];
    if (swing::calibratedMount(g_cal_up1, g_cal_up2, R)) {
      xSemaphoreTake(g_set_mtx, portMAX_DELAY);
      memcpy(g_set.R_cs[g_set.club], R, sizeof(R));
      g_set.mount_cal[g_set.club] = true;
      store::save(g_set);
      xSemaphoreGive(g_set_mtx);
      sendLog("mount calibrated");
    } else {
      sendLog("calibration failed: poses not about 90 deg apart");
    }
    g_cal = 0;
    g_cap->reset();
    xSemaphoreTake(g_view_mtx, portMAX_DELAY);
    g_view.screen = ui::Screen::Live;
    xSemaphoreGive(g_view_mtx);
    g_view_dirty = true;
    sendStatus();
  } else if (cal != 0) {
    xSemaphoreTake(g_view_mtx, portMAX_DELAY);
    g_view.screen = ui::Screen::Calib;
    g_view.l1 = cal <= 2 ? "1) Hold the club vertical," : "2) Lay the club flat,";
    g_view.l2 = cal == 1 ? "grip up, still for 2 s..."
                : cal == 2 ? "Done. Hold the front key: step 2."
                           : "face pointing up, still 2 s...";
    xSemaphoreGive(g_view_mtx);
  }

  // screen
  static uint32_t last_draw = 0;
  if (g_view_dirty.exchange(false) || millis() - last_draw > 1000) {
    using St = swing::SwingCapture::State;
    const St st = g_cap->state();
    xSemaphoreTake(g_view_mtx, portMAX_DELAY);
    g_view.ble = ble::connected();
    g_view.batt = g_batt.load();
    g_view.cap = st == St::Address ? 1 : st == St::Motion ? 2 : 0;
    ui::View v = g_view;
    xSemaphoreGive(g_view_mtx);
    ui::draw(v);
    last_draw = millis();
  }
  delay(20);
}

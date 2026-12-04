// GolfSense firmware v0.4 — M5Stack StickS3 or the GolfSense product board (GS_BOARD_P3),
// clamped on the shaft below the grip. Board differences live in board.h / app_config.h.
//
// Tasks (design doc section 6):
//   imuTask      core 1, high priority: IMU FIFO every 4 ms -> SwingCapture (p3) or the
//                lifecycle detector (StickS3, docs/09 §5); also keys + battery (on the
//                StickS3 they share the internal I2C bus with the IMU, so all that traffic
//                stays on one task).
//   analysisTask core 0: swing::Analyzer on each captured window -> record ->
//                flash log + BLE + screen. StickS3: every window gets a schema-2 record;
//                windows without a swing are sent as {"t":"reject"} with the reason.
//   loop()       core 1, low priority: buttons, BLE commands, calibration, screen.
// StickS3: this is the Swing mode of the two-mode firmware (app_mode.h): app_mode.cpp calls
// swingSetup() / swingLoop(); a double press of KEY2 switches to the Experiment mode.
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

#if !defined(GS_BOARD_P3)
// P0 capture tooling (docs/06_benchmark.md §6): bench runs, IMU diagnostics, raw export with
// k0 and gaps. StickS3 only; the p3 build is unchanged.
#include <esp_heap_caps.h>
#include <esp_system.h>
#include <esp_timer.h>

#include "app_mode.h"
#include "bench_dump.h"
#include "lifecycle.h"
#define GS_P0 1
#else
#define GS_P0 0
#endif

namespace {

ImuDriver g_imu;
std::atomic<uint32_t> g_activity_ms{0};  // last swing or key press (auto power-off)
#if GS_P0
// StickS3: the lifecycle detector (docs/09 §5 C). Only imuTask touches it; loop() and the
// command handler send it requests.
swing::LifecycleCapture* g_lc = nullptr;
swing::WindowInfo g_win_info;          // the window handed to analysisTask
std::atomic<bool> g_lc_reset{false};
std::atomic<int> g_lc_mode{-1};        // -1 no change, 0 full-swing, 1 putter thresholds
std::atomic<int> g_rec_req{0};         // manual recording: seconds (0 none)
std::atomic<uint32_t> g_rec_until{0};  // millis() when it ends (screen countdown)
std::atomic<uint8_t> g_lc_view{0};     // ui::View::cap, set by imuTask
bool g_lc_putt = false;                // putter thresholds requested (loop task only)
uint32_t g_reject_id = 0;              // rejects are numbered per power-on (not stored)
#else
swing::SwingCapture* g_cap = nullptr;
#endif
swing::Analyzer* g_an = nullptr;

// window handed from imuTask to analysisTask
std::vector<int16_t> g_win_s;
std::vector<int32_t> g_win_k;
std::vector<swing::Gap> g_win_g;
std::atomic<bool> g_win_busy{false};
SemaphoreHandle_t g_win_ready = nullptr;
std::atomic<uint32_t> g_windows_dropped{0};

// last analysed raw window, for {"c":"raw"}
SemaphoreHandle_t g_last_mtx = nullptr;
#if GS_P0
// StickS3: the last swing and the last rejected motion are both kept (docs/09 §5 A), so
// handling the club after a swing does not lose the swing's raw data.
struct LastWindow {
  std::vector<int16_t> s;
  std::vector<swing::Gap> g;         // gaps (never a k array: memory)
  uint32_t id = 0;                   // swing id, or reject number
  bool swing = false;
  const char* cls = "";
  const char* end = "";
  int32_t k0 = 0;
  double fs = app::kOdrNominal;
  double R[3][3] = {};
  double lever = 0;
  bool mcal = false, putt = false;
};
LastWindow g_lw[2];                  // [0] the last swing, [1] the last reject
int g_lw_latest = -1;                // which of the two came last
int32_t g_win_k0 = 0;                // absolute sample index of the window's first sample
// club trace of the last window for the 3D view (docs/09 step F; set by analysisTask, sent after
// the swing record)
swing::ClubTrace g_trace;
bool g_trace_ok = false;
// mount and speed lever the analysis used (set by analysisTask)
double g_cur_R[3][3];
double g_cur_lever = 0;
bool g_cur_mcal = false, g_cur_putt = false;
// bench run state (P0 step b); the steps are in benchrun::step() above imuTask
namespace benchrun {
enum : int { Idle = 0, Requested, Running, Done, Resume };
std::atomic<int> state{Idle};
int hz = 0;
double secs = 0;
int64_t t_end_us = 0;
int16_t* s = nullptr;            // n x 6 raw counts
int32_t* k = nullptr;
size_t n = 0, cap = 0;
bmi270::PollInfo* p = nullptr;
size_t np = 0, pcap = 0;
bench::Summary sum;
uint32_t skipped0 = 0, i2c0 = 0, junk0 = 0;
bool restored = true;
}  // namespace benchrun
#else
std::vector<int16_t> g_last_s;
std::atomic<uint32_t> g_last_id{0};
double g_last_fs = app::kOdrNominal;
#endif

// settings + shared state
store::Settings g_set;
SemaphoreHandle_t g_set_mtx = nullptr;
std::atomic<int> g_batt{-1};
uint32_t g_epoch_base = 0, g_epoch_ms = 0;  // set by {"c":"time"}
char g_name[24] = "GolfSense";

// buttons (read in imuTask, handled in loop)
std::atomic<uint8_t> g_btn{0};
constexpr uint8_t BTN_A_CLICK = 1, BTN_A_HOLD = 2, BTN_B_CLICK = 4, BTN_B_HOLD = 8, BTN_B_DOUBLE = 16;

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
#if GS_P0
  // StickS3 (docs/09 §5 A'): M5Stack's IMU X runs along the stick toward the USB end, which
  // the cradle puts toward the grip; nominalMount assumes Y there. Turn the sensor frame
  // 90 deg about Z (the screen normal): x_new = y_old, y_new = -x_old. Calibration (SR-9)
  // still measures the real mount.
  if (!g_set.mount_cal[c])
    for (auto& row : cfg.R_cs) {
      const double x = row[0];
      row[0] = row[1];
      row[1] = -x;
    }
#endif
  cfg.hands_lever_m = g_set.lever[c] > 0 ? g_set.lever[c] : cp.lever_m;
  cfg.speed_rigid = app::kSpeedRigid;  // StickS3: accel clips on the shaft (SR-12) -> gyro model
  const bool putt = cp.putter || g_set.putt_mode;
#if GS_P0
  g_cur_mcal = g_set.mount_cal[c];
  g_cur_putt = putt;
#endif
  xSemaphoreGive(g_set_mtx);
  if (putt) cfg.applyPuttDefaults();
#if GS_P0
  memcpy(g_cur_R, cfg.R_cs, sizeof g_cur_R);
  g_cur_lever = cfg.hands_lever_m;
#endif
}

#if GS_P0
swing::LifecycleConfig lcConfig(bool putter, double fs) {
  swing::LifecycleConfig c;
  c.fs = fs;
  c.gyro_lsb_per_dps = app::kGyroLsbPerDps;
  c.acc_lsb_per_g = app::kAccLsbPerG;
  if (putter) c.applyPutterDefaults();
  return c;
}
// loop task: after a club or mode change, ask imuTask for the matching thresholds
void lcSyncMode() {
  const bool p = puttMode();
  if (p != g_lc_putt) {
    g_lc_putt = p;
    g_lc_mode = p ? 1 : 0;
  }
}
void captureReset() { g_lc_reset = true; }  // imuTask resets before its next poll
#else
inline void lcSyncMode() {}
void captureReset() { g_cap->reset(); }
#endif

void sendStatus() {
  const char* st = "idle";
#if GS_P0
  static const char* const kLcState[5] = {"idle", "ready", "swing", "rec", "cooldown"};
  const uint8_t cv = g_lc_view.load();
  if (g_cal.load() != 0) st = "calib";
  else st = kLcState[cv < 5 ? cv : 0];
#else
  if (g_cal.load() != 0) st = "calib";
  else if (g_cap->state() == swing::SwingCapture::State::Address) st = "address";
  else if (g_cap->state() == swing::SwingCapture::State::Motion) st = "swing";
#endif
  int n_sw = 0;
  xSemaphoreTake(g_view_mtx, portMAX_DELAY);
  for (const ClubSession& cs : g_sess) n_sw += cs.n_sw;
  xSemaphoreGive(g_view_mtx);
  char b[GS_P0 ? 600 : 400];
  xSemaphoreTake(g_set_mtx, portMAX_DELAY);
  const swing::ZoneState& z = g_set.zone[zoneKey()];
  int n = snprintf(b, sizeof b,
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
#if GS_P0
  // [P0] IMU diagnostics (docs/03 §3), inserted before the closing brace. Maxima are since
  // boot or the last bench run; the counters since boot.
  if (n > 1 && n < static_cast<int>(sizeof b)) {
    --n;
    const int m = snprintf(b + n, sizeof b - n,
                           ",\"i2c_err\":%lu,\"junk\":%lu,\"fifo_hwm\":%u,\"poll_max_ms\":%.1f,"
                           "\"win_drop\":%lu,\"cfg_ok\":%s,\"imu_init\":%u,\"bench\":%s}",
                           static_cast<unsigned long>(g_imu.i2cFailures()),
                           static_cast<unsigned long>(g_imu.junkBytes()),
                           static_cast<unsigned>(g_imu.fifoHighWater()), g_imu.maxPollGapUs() / 1000.0,
                           static_cast<unsigned long>(g_windows_dropped.load()),
                           g_imu.configOk() ? "true" : "false", static_cast<unsigned>(g_imu.initStatus()),
                           benchrun::state.load() != benchrun::Idle ? "true" : "false");
    n = (m > 0 && n + m < static_cast<int>(sizeof b)) ? n + m : 0;
  }
#endif
  if (n > 0) ble::sendJson(b, n);
}

#if GS_P0
// Why the chip last started (StickS3 bring-up: a reset after each swing, 2026-12-03).
const char* resetReasonName() {
  switch (esp_reset_reason()) {
    case ESP_RST_POWERON: return "power_on";
    case ESP_RST_SW: return "software";
    case ESP_RST_PANIC: return "panic";
    case ESP_RST_INT_WDT: return "int_wdt";
    case ESP_RST_TASK_WDT: return "task_wdt";
    case ESP_RST_WDT: return "wdt";
    case ESP_RST_DEEPSLEEP: return "deep_sleep";
    case ESP_RST_BROWNOUT: return "brownout";
    default: return "other";
  }
}
#endif

void sendHello() {
  char b[240];
  int n = snprintf(b, sizeof b,
                   "{\"t\":\"hello\",\"fw\":\"%s\",\"proto\":%d,\"imu\":\"%s\",\"odr\":%.0f,"
                   "\"name\":\"%s\",\"mount\":\"shaft clamp, %.0f deg roll\"",
                   app::kFwVersion, app::kProtoVersion, app::kImuName, app::kOdrNominal, g_name,
                   app::kMountRollDeg);
#if GS_P0
  if (n > 0 && n < static_cast<int>(sizeof b))
    n += snprintf(b + n, sizeof b - n, ",\"rst\":\"%s\"", resetReasonName());
#endif
  if (n > 0 && n + 1 < static_cast<int>(sizeof b)) {
    b[n++] = '}';
    b[n] = 0;
    ble::sendJson(b, n);
  }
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
#if GS_P0
  if (!g_lc->push(k, s)) return;
  if (g_win_busy.load()) {
    g_lc->dropWindow();
    ++g_windows_dropped;
    return;
  }
  if (g_lc->takeWindow(g_win_s, g_win_k, g_win_g, g_win_info) > 0) {
    g_win_k0 = g_win_info.k0;
    g_win_busy = true;
    xSemaphoreGive(g_win_ready);
  }
#else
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
#endif
}

#if GS_P0
// ------------------------------------------------------------------ bench run (P0 step b)
// "bench <hz> <seconds>" on the USB serial port (loop() parses it and allocates the PSRAM
// buffers). imuTask, the only owner of the internal I2C bus, then:
//   Requested: sets the bench ODR, reads the registers back, starts the clock -> Running
//   Running:   polls into the buffers (one PollInfo per poll); when the time is up or a
//              buffer is full, records the summary and restores 1600 Hz -> Done
//   Done:      keeps draining the FIFO (no swing capture) while loop() dumps the run
//   Resume:    loop() has dumped: swing capture restarts -> Idle
namespace benchrun {

void onSample(int32_t kk, const int16_t v[6], void*) {
  if (n >= cap) {
    sum.full = true;
    return;
  }
  for (int a = 0; a < 6; ++a) s[6 * n + a] = v[a];
  k[n++] = kk;
}
void discard(int32_t, const int16_t*, void*) {}

void freeBuffers() {
  heap_caps_free(s);
  heap_caps_free(k);
  heap_caps_free(p);
  s = nullptr;
  k = nullptr;
  p = nullptr;
  n = cap = np = pcap = 0;
}

// Called from imuTask instead of the normal poll. Returns false when no bench run is active.
bool step() {
  const int st = state.load();
  if (st == Idle) return false;
  if (st == Requested) {
    sum = bench::Summary{};
    sum.hz_req = hz;
    sum.seconds = secs;
    sum.set_ok = g_imu.setOdr(hz);
    g_imu.resetStats();
    sum.cfg_ok = g_imu.readConfig();
    sum.init_status = g_imu.initStatus();
    g_imu.configString(sum.regs, sizeof sum.regs);
    skipped0 = g_imu.skippedFrames();
    i2c0 = g_imu.i2cFailures();
    junk0 = g_imu.junkBytes();
    t_end_us = esp_timer_get_time() + static_cast<int64_t>(secs * 1e6);
    state = Running;
    return true;
  }
  if (st == Running) {
    g_imu.poll(onSample, nullptr);
    if (np < pcap) p[np++] = g_imu.lastPoll();
    else sum.full = true;
    if (esp_timer_get_time() >= t_end_us || sum.full) {
      sum.odr_meas = g_imu.measuredOdr();
      sum.skipped = g_imu.skippedFrames() - skipped0;
      sum.i2c_fail = g_imu.i2cFailures() - i2c0;
      sum.junk = g_imu.junkBytes() - junk0;
      sum.fifo_hwm = g_imu.fifoHighWater();
      sum.poll_gap_max_us = g_imu.maxPollGapUs();
      sum.n_frames = static_cast<uint32_t>(n);
      sum.n_polls = static_cast<uint32_t>(np);
      restored = g_imu.setOdr(static_cast<int>(app::kOdrNominal)) && g_imu.readConfig();
      g_imu.resetStats();
      state = Done;
    }
    return true;
  }
  if (st == Done) {
    g_imu.poll(discard, nullptr);
    return true;
  }
  // Resume
  g_lc->reset();
  state = Idle;
  return false;
}
}  // namespace benchrun
#endif

#if GS_P0
// imuTask: apply the requests from loop() (the capture is only touched from this task)
void lcRequests() {
  const int mode = g_lc_mode.exchange(-1);
  const bool reset = g_lc_reset.exchange(false);
  if (mode >= 0) g_lc->configure(lcConfig(mode == 1, app::kOdrNominal));  // also resets
  else if (reset) g_lc->reset();
  const int secs = g_rec_req.exchange(0);
  if (secs > 0) g_lc->armManual(secs);
}
// capture state for the screen and the status message (ui::View::cap)
uint8_t lcView() {
  using St = swing::LifecycleCapture::State;
  if (g_lc->recordingManual()) return 3;
  switch (g_lc->state()) {
    case St::Idle: return g_lc->isReady() ? 1 : 0;
    case St::Cooldown: return 4;
    default: return 2;
  }
}
#endif

void imuTask(void*) {
  TickType_t last = xTaskGetTickCount();
  uint32_t tick = 0;
#if !GS_P0
  swing::SwingCapture::State prev = swing::SwingCapture::State::Idle;
#endif
  for (;;) {
#if GS_P0
    lcRequests();
    if (!benchrun::step())
#endif
      g_imu.poll(onSample, nullptr);
    if ((++tick % 4) == 0) {  // ~60 Hz: keys (StickS3: shares the I2C bus with the IMU)
      const board::Keys k = board::pollKeys();
      uint8_t b = 0;
      if (k.a_click) b |= BTN_A_CLICK;
      if (k.a_hold) b |= BTN_A_HOLD;
      if (k.b_click) b |= BTN_B_CLICK;
      if (k.b_hold) b |= BTN_B_HOLD;
#if GS_P0
      if (k.b_double) b |= BTN_B_DOUBLE;
#endif
      if (b) {
        g_btn |= b;
        g_activity_ms = millis();
      }
    }
    if ((tick % 2500) == 1) g_batt = board::batteryPercent();  // every ~10 s
#if GS_P0
    const uint8_t cv = lcView();
    if (cv != g_lc_view.load()) {
      g_lc_view = cv;
      g_view_dirty = true;
    }
#else
    if (g_cap->state() != prev) {
      prev = g_cap->state();
      g_view_dirty = true;
    }
#endif
    vTaskDelayUntil(&last, pdMS_TO_TICKS(app::kImuPollMs));
  }
}

// ------------------------------------------------------------------ analysis task
// A judged swing (full swing or putt): add it to this club's session and show it.
void showSwing(const swing::Result& r, const swing::Verdict& v, double ratio, double face, int key, bool putt,
               uint8_t fb, uint32_t id, double tw) {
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
  g_view.part = false;
  g_view.rej = false;
  g_view.ratio = ratio;
  g_view.mph = r.head_speed_mph;
  g_view.face = face;
  g_view.impact = r.impact;
  g_view.conf = static_cast<uint8_t>(r.confidence);
  g_view.inz = v.in_zone;
  g_view.cue = static_cast<uint8_t>(v.cue);
  g_view.tw = tw;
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
    g_prompt.id = id;
    g_prompt.until_ms = millis() + kPromptMs;
    g_prompt.in_zone = v.in_zone;
    g_view.left = kPromptMs / 1000;
  }
  fillSessionView(key);
  xSemaphoreGive(g_view_mtx);
  g_view_dirty = true;

}

#if !GS_P0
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

  showSwing(r, v, ratio, face, key, putt, fb, meta.id, meta.zone_tw);
  ble::sendJson(rec, n);  // after the swing has finished (SR-7)
}
#else
// ---- StickS3: every captured window gets a schema-2 record (docs/09 §5 A, D)
const char* rejectTitle(swing::LcClass c) {
  switch (c) {
    case swing::LcClass::Aborted: return "Aborted swing";
    case swing::LcClass::Handling: return "Not a swing";
    case swing::LcClass::Timeout: return "Timed out";
    case swing::LcClass::NoMotion: return "No motion";
    default: return "Unclear motion";
  }
}

// The reason on two screen lines of at most 30 characters (Font2: about 200 px), split at
// "; " or a space; "..." if it does not fit.
void wrapWhy(const char* text, char (&l1)[40], char (&l2)[40]) {
  constexpr size_t kMax = 30;
  l1[0] = l2[0] = 0;
  const char* p = text ? text : "";
  const char* semi = strstr(p, "; ");
  size_t cut;
  if (strlen(p) <= kMax) {
    snprintf(l1, sizeof l1, "%s", p);
    return;
  }
  if (semi && static_cast<size_t>(semi - p) <= kMax) {
    cut = semi - p;
  } else {
    cut = kMax;
    while (cut > 0 && p[cut] != ' ') --cut;
    if (cut == 0) cut = kMax;
  }
  snprintf(l1, sizeof l1, "%.*s", static_cast<int>(cut), p);
  p += cut;
  while (*p == ';' || *p == ' ') ++p;
  if (strlen(p) <= kMax) {
    snprintf(l2, sizeof l2, "%s", p);
    return;
  }
  cut = kMax - 3;
  while (cut > 0 && p[cut] != ' ') --cut;
  if (cut == 0) cut = kMax - 3;
  while (cut > 0 && (p[cut - 1] == ';' || p[cut - 1] == ',')) --cut;
  snprintf(l2, sizeof l2, "%.*s...", static_cast<int>(cut), p);
}

// Keep the window for {"c":"raw"}: the last swing and the last reject separately.
void keepLast(bool swing_found, uint32_t id, const swing::WindowRecord& w, double fs) {
  xSemaphoreTake(g_last_mtx, portMAX_DELAY);
  const int i = swing_found ? 0 : 1;
  LastWindow& l = g_lw[i];
  l.s.assign(g_win_s.begin(), g_win_s.end());
  l.g.assign(g_win_g.begin(), g_win_g.end());
  l.id = id;
  l.swing = swing_found;
  l.cls = swing::lcClassName(w.cls);
  l.end = swing::endReasonName(w.win.reason);
  l.k0 = g_win_k0;
  l.fs = fs;
  memcpy(l.R, g_cur_R, sizeof l.R);
  l.lever = g_cur_lever;
  l.mcal = g_cur_mcal;
  l.putt = g_cur_putt;
  g_lw_latest = i;
  xSemaphoreGive(g_last_mtx);
}

// {"t":"trace"} (docs/03 §5.2): the club -> world quaternions of g_trace as base64 of int16 LE
// (w x y z per point, scale 32767), sent right after the swing record with the same id.
void sendTrace(uint32_t id) {
  static const char kB64[] = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/";
  static char b[128 + (sizeof g_trace.q + 2) / 3 * 4];
  const swing::ClubTrace& tr = g_trace;
  int n = snprintf(b, sizeof b, "{\"t\":\"trace\",\"id\":%lu,\"t0\":%.4f,\"dt\":%.6f,\"n\":%u,\"q\":\"",
                   static_cast<unsigned long>(id), tr.t0, tr.dt, static_cast<unsigned>(tr.n));
  if (n <= 0) return;
  const uint8_t* d = reinterpret_cast<const uint8_t*>(tr.q);  // the ESP32 is little endian
  const size_t len = tr.n * 8;
  for (size_t i = 0; i < len; i += 3) {
    const uint32_t v = (d[i] << 16) | ((i + 1 < len ? d[i + 1] : 0) << 8) | (i + 2 < len ? d[i + 2] : 0);
    b[n++] = kB64[(v >> 18) & 63];
    b[n++] = kB64[(v >> 12) & 63];
    b[n++] = i + 1 < len ? kB64[(v >> 6) & 63] : '=';
    b[n++] = i + 2 < len ? kB64[v & 63] : '=';
  }
  b[n++] = '"';
  b[n++] = '}';
  b[n] = 0;
  ble::sendJson(b, n);
}

void handleWindow(const swing::WindowRecord& w, double fs) {
  using swing::LcClass;
  static char rec[swing::kWindowJsonMax];
  const bool found = w.has_main && swing::isSwingClass(w.cls);
  const bool judged = found && w.cls != LcClass::PartialSwing;  // zones and session statistics
  const bool manual = w.win.reason == swing::EndReason::Manual;
  g_activity_ms = millis();
  swing::RecordMeta meta;
  swing::Verdict v{};
  double ratio = 0, face = 0;
  xSemaphoreTake(g_set_mtx, portMAX_DELAY);
  meta.club = club().name;
  meta.mode = puttMode() ? "putt" : "full";
  meta.hand = g_set.hand;
  const int key = zoneKey();
  const bool putt = puttMode();
  const uint8_t fb = g_set.fb;
  if (found) {
    meta.id = g_set.next_id++;
    if (judged) {  // zone verdict (docs/04 section 4), judged on the values as recorded (UX-11)
      swing::ZoneState& z = g_set.zone[key];
      ratio = swing::recordedRatio(w.main);
      face = swing::recordedFace(w.main, meta.hand);
      v = swing::judge(z, ratio, face, w.main.impact);
      meta.zone = true;
      meta.zone_in = v.in_zone;
      meta.zone_cue = swing::cueCode(v.cue);
      meta.zone_tw = z.tempo_w;
      meta.zone_fw = z.face_w;
      if (g_set.zone_auto) swing::zonesUpdate(z, v);
    }
    store::save(g_set);
  } else {
    meta.id = ++g_reject_id;  // rejects are not stored in flash
  }
  xSemaphoreGive(g_set_mtx);
  meta.ts = nowEpoch();

  const size_t n = swing::formatWindowJson(w, meta, fs, rec, sizeof rec);
  if (n == 0) {
    Serial.println("record too long");  // kWindowJsonMax holds the longest record
  } else {
    if (found) store::appendSwing(rec);
    Serial.println(rec);
  }
  if (!found) Serial.printf("no swing: %s (%s)\n", swing::lcClassName(w.cls), w.cls_reason);
  keepLast(found, meta.id, w, fs);

  if (judged) {
    showSwing(w.main, v, ratio, face, key, putt, fb, meta.id, meta.zone_tw);
  } else {
    xSemaphoreTake(g_view_mtx, portMAX_DELAY);
    if (found) {  // partial swing: tempo only, no verdict, not in the statistics
      g_view.screen = ui::Screen::Live;
      g_view.has = true;
      g_view.part = true;
      g_view.rej = false;
      g_view.ratio = swing::recordedRatio(w.main);
      g_view.fb = fb;
      g_view.setk = 0;
      g_view.feel = -1;
      g_prompt.active = false;
      g_view.prompt = false;
    } else if (manual || (!g_prompt.active && (!g_view.has || (w.cls != LcClass::Handling &&
                                                              w.cls != LcClass::NoMotion)))) {
      // Rejects (docs/09 §5 A): shown with the reason, but handling the club does not hide
      // the last swing's result, and nothing interrupts the self-check question.
      g_view.screen = ui::Screen::Live;
      g_view.rej = true;
      snprintf(g_view.note, sizeof g_view.note, "%s", rejectTitle(w.cls));
      wrapWhy(w.cls_reason, g_view.why1, g_view.why2);
    }
    xSemaphoreGive(g_view_mtx);
    g_view_dirty = true;
  }
  if (n > 0) ble::sendJson(rec, n);  // after the motion has finished (SR-7)
  if (found && g_trace_ok) {
    Serial.printf("trace: %u points every %.1f ms\n", static_cast<unsigned>(g_trace.n), g_trace.dt * 1000);
    sendTrace(meta.id);  // the 3D view; not stored in flash
  }
}
#endif

void analysisTask(void*) {
#if GS_P0
  static swing::WindowRecord rec;  // large: not on the task's stack
#else
  swing::Result res[4];
#endif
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
#if GS_P0
    const swing::LifecycleConfig lc = lcConfig(g_cur_putt, in.fs);
    swing::analyzeWindow(*g_an, in, cfg, lc, g_win_info, rec);
    g_trace_ok = rec.has_main && swing::isSwingClass(rec.cls) && g_an->clubTrace(in, cfg, rec.main, g_trace);
    const uint32_t dt = millis() - t0;
    handleWindow(rec, in.fs);
    Serial.printf("window %s, end %s, analysis %u ms (SR-6 <= 200 ms), %u samples, stack free %u\n",
                  swing::lcClassName(rec.cls), swing::endReasonName(rec.win.reason), static_cast<unsigned>(dt),
                  static_cast<unsigned>(in.n), static_cast<unsigned>(uxTaskGetStackHighWaterMark(nullptr)));
#else
    const size_t m = g_an->analyze(in, cfg, res, 4);
    const uint32_t dt = millis() - t0;
    for (size_t i = 0; i < m; ++i) {
      if (res[i].ok) handleResult(res[i], in.fs);
      else Serial.printf("motion rejected: %s\n", res[i].reason);
    }
    Serial.printf("analysis %u ms (SR-6 <= 200 ms), %u samples\n", static_cast<unsigned>(dt),
                  static_cast<unsigned>(in.n));
#endif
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

#if GS_P0
// raw_begin + the samples + raw_end for one kept window (docs/03 §3). Times survive gaps:
// the absolute index of the first sample and the window's gaps
// [[index of the first sample after the gap, samples lost], ...].
void sendRaw(const LastWindow& w) {
  char b[900];
  const unsigned long sid = w.swing ? w.id : 0;
  char regs[96];
  g_imu.configString(regs, sizeof regs);
  int n = snprintf(b, sizeof b,
                   "{\"t\":\"raw_begin\",\"id\":%lu,\"n\":%u,\"fs\":%.3f,\"lsb_g\":%.3f,\"lsb_a\":%.1f,"
                   "\"fmt\":\"i16x6\",\"kind\":\"%s\",\"cls\":\"%s\",\"end\":\"%s\"",
                   sid, static_cast<unsigned>(w.s.size() / 6), w.fs, app::kGyroLsbPerDps, app::kAccLsbPerG,
                   w.swing ? "swing" : "reject", w.cls, w.end);
  if (!w.swing) n += snprintf(b + n, sizeof b - n, ",\"rid\":%lu", static_cast<unsigned long>(w.id));
  n += snprintf(b + n, sizeof b - n,
                ",\"k0\":%ld,\"odr_req\":%.0f,\"rng_g\":%.0f,\"rng_a\":%.0f,\"fw\":\"%s\","
                "\"regs\":\"%s\",\"mount_cal\":%s,\"lever\":%.4f,\"putt\":%s,\"R_cs\":[",
                static_cast<long>(w.k0), app::kOdrNominal, app::kGyroRangeDps, app::kAccRangeG, app::kFwVersion,
                regs, w.mcal ? "true" : "false", w.lever, w.putt ? "true" : "false");
  // R_cs row-major: row i = club axis i (x face normal, y, z shaft to butt) in sensor axes
  for (int i = 0; i < 9; ++i) n += snprintf(b + n, sizeof b - n, "%s%.5f", i ? "," : "", w.R[i / 3][i % 3]);
  n += snprintf(b + n, sizeof b - n, "],\"gaps\":[");
  size_t shown = 0;
  for (const swing::Gap& g : w.g) {
    if (n + 40 >= static_cast<int>(sizeof b)) break;
    n += snprintf(b + n, sizeof b - n, "%s[%ld,%ld]", shown ? "," : "", static_cast<long>(g.index),
                  static_cast<long>(g.lost));
    ++shown;
  }
  n += snprintf(b + n, sizeof b - n, "],\"gaps_more\":%u}", static_cast<unsigned>(w.g.size() - shown));
  ble::sendJson(b, n);
  ble::send(reinterpret_cast<const uint8_t*>(w.s.data()), w.s.size() * 2, 2);
  int m = snprintf(b, sizeof b, "{\"t\":\"raw_end\",\"id\":%lu", sid);
  if (!w.swing) m += snprintf(b + m, sizeof b - m, ",\"rid\":%lu", static_cast<unsigned long>(w.id));
  m += snprintf(b + m, sizeof b - m, "}");
  ble::sendJson(b, m);
}

// {"c":"raw","id":N}: the last swing; {"c":"raw","rid":N}: the last reject;
// {"c":"raw","last":true}: whichever came last.
void rawCommand(JsonDocument& d) {
  xSemaphoreTake(g_last_mtx, portMAX_DELAY);
  const LastWindow* w = nullptr;
  if (d["last"] | false) w = g_lw_latest >= 0 ? &g_lw[g_lw_latest] : nullptr;
  else if (!d["rid"].isNull()) w = g_lw[1].id == (d["rid"] | 0u) ? &g_lw[1] : nullptr;
  else w = g_lw[0].id == (d["id"] | 0u) ? &g_lw[0] : nullptr;
  if (w && !w->s.empty()) sendRaw(*w);
  else sendLog("raw data only kept for the last swing and the last rejected motion");
  xSemaphoreGive(g_last_mtx);
}

// Manual recording (docs/09 §5 B): the pre-roll plus `secs` seconds, whatever the motion.
void startRecording(int secs) {
  if (secs < 1 || secs > 8) {
    sendLog("rec: 1 to 8 seconds");
    return;
  }
  if (g_cal.load() != 0 || benchrun::state.load() != benchrun::Idle) {
    sendLog("rec: busy (calibration or bench run)");
    return;
  }
  g_rec_until = millis() + static_cast<uint32_t>(secs) * 1000;
  g_rec_req = secs;
  char m[64];
  snprintf(m, sizeof m, "recording %d s (plus 1.5 s before)", secs);
  sendLog(m);
}
#endif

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
    lcSyncMode();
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
#if GS_P0
    rawCommand(d);
  } else if (!strcmp(c, "rec")) {  // manual recording (docs/09 §5 B): {"c":"rec","s":5}
    startRecording(d["s"] | 5);
#else
    const uint32_t id = d["id"] | 0u;
    xSemaphoreTake(g_last_mtx, portMAX_DELAY);
    if (id == g_last_id && !g_last_s.empty()) {
      char b[200];
      int n = snprintf(b, sizeof b,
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
#endif
  } else if (!strcmp(c, "time")) {
    g_epoch_base = d["epoch"] | 0u;
    g_epoch_ms = millis();
  } else {
    sendLog("unknown command");
  }
}

#if GS_P0
// ------------------------------------------------------------------ USB serial (P0)
// Line commands on the USB serial port (docs/03_interfaces.md §7):
//   bench <hz> <seconds>   bench run at 200 / 400 / 800 / 1600 Hz for 1-60 s, then a dump
//   rec <seconds>          manual recording, 1-8 s plus the 1.5 s pre-roll (docs/09 §5 B)
//   regs                   the last register readback
//   mode experiment        switch to the Experiment mode (restarts; as a double press of KEY2)
//   exp ...                (the download page) -> {"t":"exp_mode"}: recordings need Experiment mode
void serialHelp() {
  Serial.println("commands: bench <hz 200|400|800|1600> <seconds 1-60> | rec <seconds 1-8> | regs |");
  Serial.println("          mode experiment | help   (swing mode; double-press the side key to switch)");
}

void startBench(int hz, double secs) {
  if (benchrun::state.load() != benchrun::Idle) {
    Serial.println("bench: a run is already active");
    return;
  }
  if (g_cal.load() != 0) {
    Serial.println("bench: finish the mount calibration first");
    return;
  }
  if (!bmi270::odrCode(hz) || !(secs >= 1.0 && secs <= bench::kMaxSeconds)) {
    serialHelp();
    return;
  }
  // room for the ODR tolerance (+-1.7 %) and a FIFO backlog; polls every kImuPollMs
  const size_t fcap = static_cast<size_t>(hz * secs * 1.05) + 256;
  const size_t pc = static_cast<size_t>(secs * 1000.0 / app::kImuPollMs * 1.25) + 64;
  benchrun::s = static_cast<int16_t*>(heap_caps_malloc(fcap * 6 * sizeof(int16_t), MALLOC_CAP_SPIRAM));
  benchrun::k = static_cast<int32_t*>(heap_caps_malloc(fcap * sizeof(int32_t), MALLOC_CAP_SPIRAM));
  benchrun::p = static_cast<bmi270::PollInfo*>(heap_caps_malloc(pc * sizeof(bmi270::PollInfo), MALLOC_CAP_SPIRAM));
  if (!benchrun::s || !benchrun::k || !benchrun::p) {
    benchrun::freeBuffers();
    Serial.println("bench: not enough PSRAM");
    return;
  }
  benchrun::n = 0;
  benchrun::cap = fcap;
  benchrun::np = 0;
  benchrun::pcap = pc;
  benchrun::hz = hz;
  benchrun::secs = secs;
  Serial.printf("bench: %d Hz for %.1f s; swing capture paused\n", hz, secs);
  benchrun::state = benchrun::Requested;  // imuTask takes it from here
}

// Called from loop() once imuTask has finished the run (state Done).
void benchDump() {
  auto out = [](const char* q, size_t len) { Serial.write(reinterpret_cast<const uint8_t*>(q), len); };
  const bench::Board d{app::kFwVersion, app::kBoardName,   app::kImuName,
                       app::kGyroLsbPerDps, app::kAccLsbPerG, app::kGyroRangeDps,
                       app::kAccRangeG};
  bench::Writer w;
  char b[700];
  w.line(out, b, bench::headerLine(b, sizeof b, benchrun::sum, d));
  for (size_t i = 0; i < benchrun::np; ++i) w.line(out, b, bench::pollLine(b, sizeof b, benchrun::p[i]));
  for (size_t i = 0; i < benchrun::n; ++i)
    w.line(out, b, bench::sampleLine(b, sizeof b, benchrun::k[i], benchrun::s + 6 * i));
  w.end(out);
  Serial.flush();
  benchrun::freeBuffers();
  if (!benchrun::restored) Serial.println("bench: WARNING: restoring 1600 Hz failed; check 'regs' or restart");
  Serial.println("bench: done; swing capture resumes");
  benchrun::state = benchrun::Resume;
}

void serialCommands() {
  static char line[64];
  static size_t len = 0;
  while (Serial.available() > 0) {
    const int c = Serial.read();
    if (c < 0) break;
    if (c == '\r') continue;
    if (c != '\n') {
      if (len + 1 < sizeof line) line[len++] = static_cast<char>(c);
      continue;
    }
    line[len] = 0;
    len = 0;
    int hz = 0;
    double secs = 0;
    int rs = 0;
    if (sscanf(line, "bench %d %lf", &hz, &secs) == 2) {
      startBench(hz, secs);
    } else if (sscanf(line, "rec %d", &rs) == 1) {
      startRecording(rs);
    } else if (!strcmp(line, "regs")) {
      char regs[96];
      g_imu.configString(regs, sizeof regs);
      Serial.printf("regs %s (%s, INTERNAL_STATUS %u, %d Hz)\n", regs, g_imu.configOk() ? "ok" : "MISMATCH",
                    static_cast<unsigned>(g_imu.initStatus()), g_imu.odrHz());
    } else if (!strncmp(line, "mode ", 5)) {
      appmode::Mode m;
      if (!appmode::parse(line + 5, &m)) Serial.println("mode: swing | experiment");
      else if (m == appmode::Mode::Swing) Serial.println("mode: already in swing mode");
      else appmode::switchTo(m);  // from loop(): the screen is free
    } else if (!strncmp(line, "exp ", 4) || !strcmp(line, "exp")) {
      // the download page (web/experiment.html): the recordings are served in Experiment mode
      Serial.println("{\"t\":\"exp_mode\",\"mode\":\"swing\",\"msg\":\"double-press the side key "
                     "(or send 'mode experiment') to switch to Experiment mode\"}");
    } else if (line[0]) {
      serialHelp();
    }
  }
}
#endif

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
// StickS3: app_mode.cpp's setup()/loop() call swingSetup()/swingLoop() in Swing mode. The product
// board has the swing mode only: these are its setup()/loop().
#if GS_P0
void swingSetup() {
#else
void setup() {
#endif
  board::begin();  // StickS3: M5.begin() (also uploads the BMI270 blob); P3: display, keys, ADC
  Serial.begin(115200);
  g_set_mtx = xSemaphoreCreateMutex();
  g_view_mtx = xSemaphoreCreateMutex();
  g_last_mtx = xSemaphoreCreateMutex();
  g_win_ready = xSemaphoreCreateBinary();
  ui::begin();

#if GS_P0
  appmode::splash("Swing mode", "Starting...");  // until the first frame (storage, IMU, BLE)
  Serial.printf("reset reason: %s\n", resetReasonName());
#endif
  if (!store::begin()) Serial.println("LittleFS mount failed");
  store::load(g_set);

  // large buffers: > 4 KB allocations go to PSRAM (StickS3 8 MB, product module 2 MB)
#if GS_P0
  g_lc_putt = puttMode();
  g_lc = new swing::LifecycleCapture(app::kRingSamples, lcConfig(g_lc_putt, app::kOdrNominal));
#else
  swing::CaptureConfig ccfg;
  ccfg.fs = app::kOdrNominal;
  ccfg.gyro_lsb_per_dps = app::kGyroLsbPerDps;
  ccfg.acc_lsb_per_g = app::kAccLsbPerG;
  ccfg.max_motion_s = app::kMaxMotionS;
  g_cap = new swing::SwingCapture(app::kRingSamples, ccfg);
#endif
  g_an = new swing::Analyzer(app::kMaxWindow);
  g_win_s.reserve(6 * app::kMaxWindow);
  g_win_k.reserve(app::kMaxWindow);
  g_win_g.reserve(64);
#if GS_P0
  for (LastWindow& l : g_lw) {
    l.s.reserve(6 * app::kMaxWindow);
    l.g.reserve(64);
  }
#else
  g_last_s.reserve(6 * app::kMaxWindow);
#endif
  Serial.printf("free PSRAM %u, free internal %u\n", static_cast<unsigned>(ESP.getFreePsram()),
                static_cast<unsigned>(heap_caps_get_free_size(MALLOC_CAP_INTERNAL)));

  Serial.printf("%s, IMU %s at %.0f Hz\n", app::kBoardName, app::kImuName, app::kOdrNominal);
  if (!g_imu.begin()) {
    showError("IMU init failed:", g_imu.lastError());
    return;  // stay on the error screen
  }
#if GS_P0
  {
    char regs[96];
    g_imu.configString(regs, sizeof regs);
    Serial.printf("BMI270 readback %s: %s (INTERNAL_STATUS %u)\n", g_imu.configOk() ? "ok" : "MISMATCH", regs,
                  static_cast<unsigned>(g_imu.initStatus()));
  }
#endif

  const uint64_t mac = ESP.getEfuseMac();
  snprintf(g_name, sizeof g_name, "GolfSense-%02X%02X", static_cast<unsigned>((mac >> 32) & 0xFF),
           static_cast<unsigned>((mac >> 40) & 0xFF));
  ble::begin(g_name);

  xTaskCreatePinnedToCore(imuTask, "imu", 6144, nullptr, 5, nullptr, 1);
  // StickS3: analyzeWindow keeps up to 8 results on the stack (2 passes); room to spare
  // StickS3: idle priority, so a long analysis never starves core 0's idle task (the task
  // watchdog resets the chip after 5 s; the BLE host task still runs above it).
  xTaskCreatePinnedToCore(analysisTask, "analysis", GS_P0 ? 16384 : 12288, nullptr, GS_P0 ? tskIDLE_PRIORITY : 3,
                          nullptr, 0);
  updateHeader();
}

#if GS_P0
void swingLoop() {
#else
void loop() {
#endif
  if (!g_an || g_view.screen == ui::Screen::Error) {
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
#if GS_P0
  if (b & BTN_B_DOUBLE) appmode::switchTo(appmode::Mode::Experiment);  // KEY2 twice (app_mode.h)
#endif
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
    g_view.rej = false;
    xSemaphoreGive(g_view_mtx);
    lcSyncMode();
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
    lcSyncMode();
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
#if GS_P0
  serialCommands();
  if (benchrun::state.load() == benchrun::Done) benchDump();
#endif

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
    captureReset();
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
#if GS_P0
  static int last_recs = -1;
  const uint8_t cap = g_lc_view.load();
  const int32_t rec_left = static_cast<int32_t>(g_rec_until.load() - millis());
  const int recs = cap == 3 && rec_left > 0 ? (rec_left + 999) / 1000 : 0;
  if (recs != last_recs) {  // the recording countdown
    last_recs = recs;
    g_view_dirty = true;
  }
#endif
  if (g_view_dirty.exchange(false) || millis() - last_draw > 1000) {
#if !GS_P0
    using St = swing::SwingCapture::State;
    const St st = g_cap->state();
    const uint8_t cap = st == St::Address ? 1 : st == St::Motion ? 2 : 0;
#endif
    xSemaphoreTake(g_view_mtx, portMAX_DELAY);
    g_view.ble = ble::connected();
    g_view.batt = g_batt.load();
    g_view.cap = cap;
#if GS_P0
    g_view.lc = true;
    g_view.recs = recs;
#endif
    ui::View v = g_view;
    xSemaphoreGive(g_view_mtx);
    ui::draw(v);
    last_draw = millis();
  }
  delay(20);
}

// GolfSense experiment recorder, Experiment step 1 (docs/10_experiment.md): the Experiment mode of
// the StickS3 firmware (app_mode.h; app_mode.cpp calls experimentSetup() / experimentLoop()). A
// double press of KEY2 (the side key) while idle switches to the Swing mode. Not in the p3 build.
//
// Button A: the screen shows red, red, green; swing after the green; button A again ends the
// recording (or the 20 s limit). No processing: every sensor reading is kept and saved to flash
// as a .gsx file (exp_format.h), downloaded later over USB (web/experiment.html).
//
// Recorded: BMI270 accelerometer + gyroscope (1600 Hz FIFO, every frame, with the FIFO read
// times), BMI270 temperature (10 Hz), microphone (ES8311, 16 kHz, with block times), battery and
// USB voltage, charging, battery % (2 Hz), ESP32-S3 chip temperature (1 Hz), the RTC date and
// time at the start, button presses and releases, the countdown lights.
// (Until 2026-12-04 a firmware of its own, env sticks3_exp, fw "0.4.0-exp1".)
//
// Tasks:
//   imuTask  core 1, priority 5: FIFO every 4 ms, keys, slow sensors, the sequence. It owns the
//            internal I2C bus (BMI270, PMIC, RTC, codec), so other tasks ask it for I2C work.
//   mic task M5Unified's capture task (core 0): onMicBlock() timestamps each block and queues
//            the next one, into the recording or into scratch buffers when idle.
//   loop()   core 1, low priority: screen, USB serial commands, saving.
#if !defined(GS_BOARD_P3)
#include <Arduino.h>
#include <ArduinoJson.h>
#include <LittleFS.h>
#include <M5Unified.h>
#include <Preferences.h>
#include <esp_heap_caps.h>
#include <esp_system.h>
#include <esp_timer.h>

#include <atomic>

#include "app_config.h"
#include "app_mode.h"
#include "double_click.h"
#include "exp/exp_format.h"
#include "imu_bmi270.h"

namespace {

constexpr const char* kFw = "0.4.0-exp2";  // exp2: the recorder inside the two-mode firmware
constexpr uint32_t kMaxSeconds = 20;
constexpr size_t kMaxFrames = 1600 * (kMaxSeconds + 1);
constexpr size_t kMaxGaps = 256;
constexpr size_t kMaxPolls = (kMaxSeconds + 1) * 1000 / app::kImuPollMs * 3 / 2;
constexpr uint32_t kMicRate = 16000;
constexpr size_t kMicBlock = 256;                      // 16 ms
constexpr size_t kMaxMic = kMicRate * (kMaxSeconds + 1);
constexpr size_t kMaxMicBlocks = kMaxMic / kMicBlock + 8;
constexpr size_t kMaxSlow = 1024;
constexpr size_t kMaxEvents = 512;
constexpr size_t kMetaCap = 8192;
constexpr uint8_t kCodecAddr = 0x18;                   // ES8311
constexpr uint8_t kMicVolDefault = 0xBF;               // ES8311 ADC volume: 0xBF = 0 dB, 0.5 dB steps
// worst case file: 21 s of everything, plus META
constexpr uint32_t kWorstBytes = 4 + 8 * 8 + kMetaCap + kMaxFrames * 12 + kMaxGaps * 16 + kMaxPolls * 16 +
                                 kMaxMic * 2 + kMaxMicBlocks * 16 + kMaxSlow * 16 + kMaxEvents * 16;

Bmi270Fifo g_imu;
gsx::Sequencer g_seq;  // imuTask only
Preferences g_prefs;

// ---- recording buffers (PSRAM), written by imuTask / the mic task, read by loop() after the stop
int16_t* g_frames = nullptr;     // kMaxFrames x 6
gsx::Gap* g_gaps = nullptr;
gsx::Poll* g_polls = nullptr;
int16_t* g_mic = nullptr;        // kMaxMic
gsx::MicChunk* g_blocks = nullptr;
gsx::Slow* g_slow = nullptr;
gsx::Event* g_events = nullptr;
std::atomic<uint32_t> g_nf{0}, g_ngap{0}, g_npoll{0}, g_nslow{0}, g_nev{0}, g_lost{0};
std::atomic<bool> g_imu_full{false};
int32_t g_last_k = 0;            // imuTask

// microphone
int16_t g_scratch[3][kMicBlock];             // where blocks go while not recording
std::atomic<bool> g_mic_rec{false};          // blocks go to g_mic
std::atomic<uint32_t> g_mic_next{0};         // samples of g_mic handed to the capture task
std::atomic<uint32_t> g_mic_done{0};         // samples of g_mic complete
std::atomic<uint32_t> g_nblock{0}, g_mic_lost{0}, g_mic_fail{0}, g_mic_total_blocks{0};
std::atomic<bool> g_mic_first{false};
std::atomic<bool> g_mic_full{false};
int g_scratch_i = 0;                         // mic task only
bool g_mic_ok = false;
uint8_t g_mic_vol = kMicVolDefault, g_mic_pga = 0x10;

// ---- shared state imuTask -> loop
std::atomic<uint8_t> g_state{0};   // gsx::Sequencer::State
std::atomic<uint8_t> g_light{0};   // gsx::Sequencer::Light
std::atomic<int64_t> g_t0{0}, g_tend{0};
std::atomic<uint32_t> g_endcode{0};
std::atomic<bool> g_save_req{false}, g_saved{false};
std::atomic<bool> g_switch_req{false};  // KEY2 pressed twice while idle: to the Swing mode
std::atomic<int> g_batt_pct{-1};
std::atomic<int> g_batt_mv{0};
char g_rtc_start[24] = "";         // imuTask writes at the press, loop reads after the stop
bool g_rtc_ok = false;

// ---- I2C requests from loop() (imuTask runs them)
enum Req : int { RNone, RSetTime, RMicVol, RRegs, RInfo };
std::atomic<int> g_req{RNone};
std::atomic<bool> g_req_done{false};
char g_req_arg[48];
char g_req_out[160];
bool g_req_ok = false;

// ---- storage
bool g_fs_ok = false;
int g_next_id = 1;
int g_last_saved = 0;
float g_last_dur = 0;
char g_err[48] = "";
std::atomic<bool> g_imu_ok{false};

gsx::SeqConfig g_cfg;

// ------------------------------------------------------------------ helpers
const char* resetReason() {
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

void addEvent(int64_t t, uint32_t code, int32_t arg) {
  const uint32_t n = g_nev.load();
  if (n < kMaxEvents) {
    g_events[n] = gsx::Event{t, code, arg};
    g_nev.store(n + 1);
  }
}

void addSlow(int64_t t, uint32_t kind, float v) {
  const uint32_t n = g_nslow.load();
  if (n < kMaxSlow) {
    g_slow[n] = gsx::Slow{t, kind, v};
    g_nslow.store(n + 1);
  }
}

// ------------------------------------------------------------------ microphone
// Called by M5Unified's capture task each time a block is complete; queues the next block.
// Two blocks are always queued, so the capture never pauses (and its timing stays steady).
void onMicBlock(void*, void* data, size_t len) {
  const int64_t t = esp_timer_get_time();
  g_mic_total_blocks.fetch_add(1);
  const int16_t* p = static_cast<const int16_t*>(data);
  if (g_mic && p >= g_mic && p < g_mic + kMaxMic) {
    const uint32_t n_end = static_cast<uint32_t>(p - g_mic) + static_cast<uint32_t>(len);
    const uint32_t nb = g_nblock.load();
    if (nb < kMaxMicBlocks) {
      g_blocks[nb] = gsx::MicChunk{t, n_end, (nb == 0) ? 1u : 0u};
      g_nblock.store(nb + 1);
    }
    g_mic_done.store(n_end);
  }
  int16_t* next = nullptr;
  if (g_mic_rec.load()) {
    const uint32_t at = g_mic_next.load();
    if (at + kMicBlock <= kMaxMic) {
      next = g_mic + at;
      g_mic_next.store(at + kMicBlock);
    } else {
      g_mic_full = true;
    }
  }
  if (!next) {
    g_scratch_i = (g_scratch_i + 1) % 3;   // never the block still queued
    next = g_scratch[g_scratch_i];
  }
  if (!M5.Mic.record(next, kMicBlock)) g_mic_fail.fetch_add(1);
}

bool micBegin() {
  M5.Speaker.end();  // the speaker shares the codec and the I2S clock pins
  auto c = M5.Mic.config();
  c.sample_rate = kMicRate;
  c.over_sampling = 2;      // M5Unified's default for this board
  c.magnification = 4;      // gain = magnification / (2 x over_sampling) = 1: the codec's own values
  c.noise_filter_level = 0;
  c.task_pinned_core = 0;
  c.task_priority = 3;
  M5.Mic.config(c);
  M5.Mic.setBufferReleaseCallback(nullptr, onMicBlock);
  if (!M5.Mic.begin()) return false;
  // M5Unified sets the ADC volume to its maximum (+32 dB) for speech; a ball strike would clip.
  M5.In_I2C.writeRegister8(kCodecAddr, 0x17, g_mic_vol, app::kI2cHz);
  g_mic_pga = M5.In_I2C.readRegister8(kCodecAddr, 0x14, app::kI2cHz);
  const bool ok = M5.Mic.record(g_scratch[0], kMicBlock) && M5.Mic.record(g_scratch[1], kMicBlock);
  g_scratch_i = 1;
  return ok;
}

// ------------------------------------------------------------------ IMU task
void onFrame(int32_t k, const int16_t s[6], void*) {
  if (!g_seq.capturing()) return;
  const uint32_t n = g_nf.load();
  if (n >= kMaxFrames) {
    g_imu_full = true;
    return;
  }
  if (n == 0 || k != g_last_k + 1) {
    const uint32_t ng = g_ngap.load();
    const int32_t lost = n == 0 ? 0 : k - g_last_k - 1;
    if (ng < kMaxGaps) {
      g_gaps[ng] = gsx::Gap{static_cast<int32_t>(n), k, lost, 0};
      g_ngap.store(ng + 1);
    }
    if (n) {
      g_lost.fetch_add(static_cast<uint32_t>(lost));
      addEvent(esp_timer_get_time(), gsx::kImuGap, lost);
    }
  }
  g_last_k = k;
  std::memcpy(g_frames + 6 * n, s, 6 * sizeof(int16_t));
  g_nf.store(n + 1);
}

void startCapture(int64_t t) {
  g_nf = 0;
  g_ngap = 0;
  g_npoll = 0;
  g_nslow = 0;
  g_nev = 0;
  g_lost = 0;
  g_imu_full = false;
  g_nblock = 0;
  g_mic_full = false;
  g_mic_lost = 0;
  g_mic_next = 0;
  g_mic_done = 0;
  g_mic_rec = true;
  // RTC date and time at the press (set from the download page: "exp time")
  m5::rtc_datetime_t dt;
  g_rtc_ok = M5.Rtc.isEnabled() && M5.Rtc.getDateTime(&dt) && dt.date.year >= 2025;
  if (g_rtc_ok)
    snprintf(g_rtc_start, sizeof g_rtc_start, "%04d-%02d-%02dT%02d:%02d:%02d", dt.date.year, dt.date.month,
             dt.date.date, dt.time.hours, dt.time.minutes, dt.time.seconds);
  else
    g_rtc_start[0] = 0;
  (void)t;
}

void emitEvent(int64_t t, uint32_t code, int32_t arg) {
  if (code == gsx::kStart) startCapture(t);
  addEvent(t, code, arg);
  if (code == gsx::kStop || code == gsx::kTimeout) {
    g_mic_rec = false;
    g_tend = t;
    g_endcode = code;
    g_save_req = true;
  }
}

void slowSensors(uint32_t tick, bool rec) {
  const int64_t t = esp_timer_get_time();
  if (tick % 25 == 0 && rec) {  // 10 Hz
    float c;
    if (g_imu.readTemperature(&c)) addSlow(t, gsx::kImuTempC, c);
  }
  if (tick % 125 == 3) {        // 2 Hz
    const int mv = M5.Power.getBatteryVoltage();
    const int pct = M5.Power.getBatteryLevel();
    g_batt_mv = mv;
    g_batt_pct = pct;
    if (rec) {
      addSlow(t, gsx::kBatteryMv, static_cast<float>(mv));
      addSlow(t, gsx::kVbusMv, static_cast<float>(M5.Power.getVBUSVoltage()));
      addSlow(t, gsx::kCharging, M5.Power.isCharging() ? 1.0f : 0.0f);
      addSlow(t, gsx::kBatteryPct, static_cast<float>(pct));
    }
  }
  if (tick % 250 == 7 && rec) addSlow(t, gsx::kChipTempC, temperatureRead());  // 1 Hz
}

void runRequest() {
  const int r = g_req.load();
  if (r == RNone) return;
  g_req_ok = false;
  g_req_out[0] = 0;
  if (r == RSetTime) {
    int y, mo, d, h, mi, s;
    if (sscanf(g_req_arg, "%d-%d-%dT%d:%d:%d", &y, &mo, &d, &h, &mi, &s) == 6 && M5.Rtc.isEnabled()) {
      m5::rtc_datetime_t dt;
      dt.date.year = y;
      dt.date.month = mo;
      dt.date.date = d;
      dt.time.hours = h;
      dt.time.minutes = mi;
      dt.time.seconds = s;
      // weekday from the date (Sakamoto), 0 = Sunday
      static const int tt[] = {0, 3, 2, 5, 0, 3, 5, 1, 4, 6, 2, 4};
      const int yy = mo < 3 ? y - 1 : y;
      dt.date.weekDay = (yy + yy / 4 - yy / 100 + yy / 400 + tt[(mo - 1) % 12] + d) % 7;
      g_req_ok = M5.Rtc.setDateTime(dt);
    }
  } else if (r == RMicVol) {
    const int v = atoi(g_req_arg);
    if (v >= 0 && v <= 255) {
      g_mic_vol = static_cast<uint8_t>(v);
      g_req_ok = M5.In_I2C.writeRegister8(kCodecAddr, 0x17, g_mic_vol, app::kI2cHz);
    }
  } else if (r == RRegs) {
    g_req_ok = g_imu.readConfig();
    g_imu.configString(g_req_out, sizeof g_req_out);
  } else if (r == RInfo) {
    m5::rtc_datetime_t dt;
    if (M5.Rtc.isEnabled() && M5.Rtc.getDateTime(&dt))
      snprintf(g_req_out, sizeof g_req_out, "%04d-%02d-%02dT%02d:%02d:%02d", dt.date.year, dt.date.month,
               dt.date.date, dt.time.hours, dt.time.minutes, dt.time.seconds);
    g_req_ok = true;
  }
  g_req = RNone;
  g_req_done = true;
}

void imuTask(void*) {
  TickType_t last = xTaskGetTickCount();
  uint32_t tick = 0;
  bool a_down = false, b_down = false;
  keys::DoubleClick b2;  // KEY2: a double press while idle switches to the Swing mode
  auto emit = [](int64_t t, uint32_t code, int32_t arg) { emitEvent(t, code, arg); };
  for (;;) {
    ++tick;
    const bool rec = g_seq.capturing();
    if (g_imu_ok) {
      g_imu.poll(onFrame, nullptr);
      if (rec) {
        const uint32_t np = g_npoll.load();
        if (np < kMaxPolls) {
          const bmi270::PollInfo& p = g_imu.lastPoll();
          g_polls[np] = gsx::Poll{p.t_us, p.k_end, p.fifo_bytes, p.frames};
          g_npoll.store(np + 1);
        }
      }
    }
    if (tick % 2 == 0) {  // keys every 8 ms (the power key is read from the PMIC over I2C)
      M5.update();
      const int64_t t = esp_timer_get_time();
      const bool a = M5.BtnA.isPressed(), b = M5.BtnB.isPressed();
      if (a != a_down) {
        a_down = a;
        if (g_seq.capturing()) addEvent(t, a ? gsx::kBtnADown : gsx::kBtnAUp, 0);
        if (a) {
          if (g_seq.state() == gsx::Sequencer::State::Idle && (!g_fs_ok || !g_imu_ok || g_err[0])) {
            // not ready (no storage, no IMU, storage full): the screen says why
          } else {
            g_seq.pressA(t, emit);
            if (g_seq.takeCancelled()) {
              g_mic_rec = false;
              Serial.println("exp: countdown cancelled");
            }
          }
        }
      }
      if (b != b_down) {
        b_down = b;
        if (g_seq.capturing()) addEvent(t, b ? gsx::kBtnBDown : gsx::kBtnBUp, 0);
      }
      if (b2.feed(millis(), M5.BtnB.wasClicked()) == keys::DoubleClick::Double &&
          g_seq.state() == gsx::Sequencer::State::Idle)
        g_switch_req = true;  // loop() switches (it owns the screen)
    }
    g_seq.tick(esp_timer_get_time(), emit);
    slowSensors(tick, g_seq.capturing());
    if (g_saved.exchange(false)) g_seq.saved();
    runRequest();
    g_state = static_cast<uint8_t>(g_seq.state());
    g_light = static_cast<uint8_t>(g_seq.light());
    g_t0 = g_seq.t0();
    vTaskDelayUntil(&last, pdMS_TO_TICKS(app::kImuPollMs));
  }
}

// ------------------------------------------------------------------ storage
bool request(Req r, const char* arg, uint32_t timeout_ms = 1000) {
  snprintf(g_req_arg, sizeof g_req_arg, "%s", arg ? arg : "");
  g_req_done = false;
  g_req = r;
  const uint32_t t0 = millis();
  while (!g_req_done && millis() - t0 < timeout_ms) delay(2);
  return g_req_done && g_req_ok;
}

void fileName(int id, char* out, size_t n) { snprintf(out, n, "/r%04d.gsx", id); }

uint32_t freeBytes() { return g_fs_ok ? LittleFS.totalBytes() - LittleFS.usedBytes() : 0; }

int countRecordings() {
  if (!g_fs_ok) return 0;
  int n = 0;
  File root = LittleFS.open("/");
  for (File f = root.openNextFile(); f; f = root.openNextFile()) {
    int id;
    if (sscanf(f.name(), "r%d.gsx", &id) == 1 && strstr(f.name(), ".tmp") == nullptr) ++n;
  }
  return n;
}

void checkSpace() {
  if (g_fs_ok && freeBytes() < kWorstBytes + 65536)
    snprintf(g_err, sizeof g_err, "Storage full");
  else if (strcmp(g_err, "Storage full") == 0)
    g_err[0] = 0;
}

size_t buildMeta(char* buf, size_t cap, int id) {
  const uint32_t nf = g_nf, ng = g_ngap, np = g_npoll, nm = g_mic_done, nb = g_nblock, ns = g_nslow, ne = g_nev;
  const int64_t t0 = g_t0, te = g_tend;
  char regs[96];
  g_imu.configString(regs, sizeof regs);
  gsx::Json j(buf, cap);
  j.beginObj();
  j.str("format", "gsx").i64("v", gsx::kVersion).i64("rec", id).str("fw", kFw).str("board", app::kBoardName);
  if (g_rtc_ok) j.str("rtc_start", g_rtc_start);
  else j.null("rtc_start");
  j.str("clock", "esp_timer microseconds since boot");
  j.i64("t0_us", t0).i64("t_end_us", te).num("dur_s", (te - t0) / 1e6, 6);
  j.str("end", g_endcode == gsx::kTimeout ? "timeout" : "stop");
  j.str("reset_reason", resetReason());
  j.beginObj("countdown")
      .i64("red_ms", g_cfg.red_ms)
      .i64("gap_ms", g_cfg.gap_ms)
      .i64("n_red", g_cfg.n_red)
      .i64("max_ms", g_cfg.max_ms)
      .endObj();
  j.beginObj("imu")
      .str("chip", app::kImuName)
      .num("odr_hz", app::kOdrNominal)
      .str("order", "gx,gy,gz,ax,ay,az")
      .num("lsb_per_dps", app::kGyroLsbPerDps)
      .num("lsb_per_g", app::kAccLsbPerG)
      .num("range_dps", 2000)
      .num("range_g", 16)
      .str("regs", regs)
      .boolean("cfg_ok", g_imu.configOk())
      .num("odr_meas", g_imu.measuredOdr(), 7)
      .i64("frames", nf)
      .i64("gap_records", ng)
      .i64("lost", g_lost)
      .i64("polls", np)
      .i64("poll_ms", app::kImuPollMs)
      .i64("fifo_hwm", g_imu.fifoHighWater())
      .i64("poll_gap_max_us", g_imu.maxPollGapUs())
      .i64("i2c_fail", g_imu.i2cFailures())
      .i64("junk", g_imu.junkBytes())
      .boolean("full", g_imu_full)
      .endObj();
  j.beginObj("mic")
      .boolean("ok", g_mic_ok)
      .str("codec", "ES8311")
      .i64("rate_hz", kMicRate)
      .i64("samples", nm)
      .i64("block", kMicBlock)
      .i64("blocks", nb)
      .i64("over_sampling", 2)
      .i64("magnification", 4)
      .num("gain", 1.0)
      .i64("noise_filter", 0)
      .i64("adc_vol_reg", g_mic_vol)
      .num("adc_vol_db", (g_mic_vol - 0xBF) * 0.5)
      .i64("pga_reg", g_mic_pga)
      .str("dc_block", "M5Unified running offset (about 40 Hz high-pass)")
      .i64("clip_hi", 32751)
      .i64("clip_lo", -32752)
      .i64("fail", g_mic_fail)
      .boolean("full", g_mic_full)
      .endObj();
  j.beginObj("slow").rawValue("kinds", gsx::kSlowNames).i64("n", ns).endObj();
  j.beginObj("events").rawValue("codes", gsx::kEventNames).i64("n", ne).endObj();
  j.beginArr("sections");
  for (const char* s : {"META", "IMUS", "IMUK", "POLL", "MICS", "MICT", "SLOW", "EVNT"}) j.str(nullptr, s);
  j.endArr();
  j.endObj();
  return j.overflow() ? 0 : j.size();
}

void drawSaving(int id, int pct);

bool saveRecording(int id, uint32_t* bytes_out) {
  // let the blocks still queued in the capture task finish (two blocks = 32 ms)
  const uint32_t w0 = millis();
  while (g_mic_done.load() < g_mic_next.load() && millis() - w0 < 300) delay(5);
  static char* meta = nullptr;
  if (!meta) meta = static_cast<char*>(heap_caps_malloc(kMetaCap, MALLOC_CAP_SPIRAM));
  const size_t ml = meta ? buildMeta(meta, kMetaCap, id) : 0;
  if (!ml) {
    snprintf(g_err, sizeof g_err, "META too large");
    return false;
  }
  const uint32_t nf = g_nf, ng = g_ngap, np = g_npoll, nm = g_mic_done, ns = g_nslow, ne = g_nev;
  uint32_t nb = g_nblock;
  while (nb > 0 && g_blocks[nb - 1].n_end > nm) --nb;
  struct Sec {
    const char (&tag)[5];
    const void* p;
    uint32_t len;
  };
  const Sec secs[] = {{"META", meta, static_cast<uint32_t>(ml)},
                      {"IMUS", g_frames, nf * 12},
                      {"IMUK", g_gaps, ng * 16},
                      {"POLL", g_polls, np * 16},
                      {"MICS", g_mic, nm * 2},
                      {"MICT", g_blocks, nb * 16},
                      {"SLOW", g_slow, ns * 16},
                      {"EVNT", g_events, ne * 16}};
  uint32_t total = 4;
  for (const Sec& s : secs) total += gsx::sectionBytes(s.len);
  if (freeBytes() < total + 16384) {
    snprintf(g_err, sizeof g_err, "Storage full");
    return false;
  }
  char tmp[32], name[24];
  fileName(id, name, sizeof name);
  snprintf(tmp, sizeof tmp, "%s.tmp", name);
  File f = LittleFS.open(tmp, "w");
  if (!f) {
    snprintf(g_err, sizeof g_err, "File open failed");
    return false;
  }
  uint32_t done = 0;
  int last_pct = -1;
  bool ok = true;
  auto out = [&](const void* p, size_t n) {
    const uint8_t* b = static_cast<const uint8_t*>(p);
    while (n && ok) {
      const size_t c = n > 16384 ? 16384 : n;
      if (f.write(b, c) != c) ok = false;
      b += c;
      n -= c;
      done += c;
      const int pct = static_cast<int>(100.0 * done / total);
      if (pct / 10 != last_pct / 10) {
        last_pct = pct;
        drawSaving(id, pct);
      }
    }
  };
  gsx::writeMagic(out);
  for (const Sec& s : secs) gsx::writeSection(out, s.tag, s.p, s.len);
  f.close();
  if (!ok) {
    LittleFS.remove(tmp);
    snprintf(g_err, sizeof g_err, "Write failed");
    return false;
  }
  LittleFS.remove(name);
  if (!LittleFS.rename(tmp, name)) {
    snprintf(g_err, sizeof g_err, "Rename failed");
    return false;
  }
  *bytes_out = total;
  return true;
}

// ------------------------------------------------------------------ screen (240 x 135)
M5Canvas* g_cv = nullptr;
uint8_t g_drawn_state = 255, g_drawn_light = 255;
uint32_t g_drawn_ms = 0;
uint32_t g_saved_until = 0;

void push() { g_cv->pushSprite(0, 0); }

void drawIdle() {
  auto& c = *g_cv;
  c.fillScreen(TFT_BLACK);
  c.setTextColor(TFT_WHITE);
  c.setTextDatum(top_left);
  c.setFont(&fonts::FreeSansBold12pt7b);
  c.drawString("Experiment", 8, 6);
  c.setFont(&fonts::FreeSans9pt7b);
  char b[64];
  snprintf(b, sizeof b, "%d %%", g_batt_pct.load());
  c.setTextDatum(top_right);
  c.drawString(b, 232, 10);
  c.setTextDatum(top_left);
  const int n = countRecordings();
  snprintf(b, sizeof b, "Saved: %d   Free: %.1f MB", n, freeBytes() / 1048576.0);
  c.drawString(b, 8, 40);
  if (g_err[0]) {
    c.setTextColor(TFT_ORANGE);
    c.drawString(g_err, 8, 64);
    c.setTextColor(TFT_WHITE);
    c.drawString(strcmp(g_err, "Storage full") == 0 ? "Download, then delete" : "See USB log", 8, 86);
  } else if (millis() < g_saved_until) {
    c.setTextColor(TFT_GREEN);
    snprintf(b, sizeof b, "Saved #%d: %.1f s", g_last_saved, g_last_dur);
    c.drawString(b, 8, 64);
    c.setTextColor(TFT_WHITE);
    c.drawString("A: next recording", 8, 86);
  } else {
    c.drawString("A: record (red, red, green)", 8, 64);
    c.drawString("A again: stop", 8, 86);
  }
  c.setTextColor(TFT_DARKGREY);
  c.setFont(&fonts::Font2);
  c.drawString("USB: download on a computer", 8, 104);
  c.drawString("Side key twice: Swing mode", 8, 119);
  push();
}

void drawLight(uint8_t light) {
  auto& c = *g_cv;
  const auto L = static_cast<gsx::Sequencer::Light>(light);
  char b[32];
  if (L == gsx::Sequencer::Light::Red) {
    c.fillScreen(TFT_RED);
  } else if (L == gsx::Sequencer::Light::Green) {
    c.fillScreen(0x07E0);
    c.setTextColor(TFT_BLACK);
    c.setTextDatum(middle_center);
    c.setFont(&fonts::FreeSansBold24pt7b);
    c.drawString("GO", 120, 52);
    c.setFont(&fonts::FreeSansBold12pt7b);
    snprintf(b, sizeof b, "#%d  %.1f s", g_next_id, (esp_timer_get_time() - g_t0.load()) / 1e6);
    c.drawString(b, 120, 100);
    c.setFont(&fonts::FreeSans9pt7b);
    c.drawString("A: stop", 120, 124);
  } else {
    c.fillScreen(TFT_BLACK);
  }
  push();
}

void drawSaving(int id, int pct) {
  auto& c = *g_cv;
  c.fillScreen(TFT_BLACK);
  c.setTextColor(TFT_WHITE);
  c.setTextDatum(top_left);
  c.setFont(&fonts::FreeSansBold12pt7b);
  char b[32];
  snprintf(b, sizeof b, "Saving #%d", id);
  c.drawString(b, 8, 30);
  c.drawRect(8, 70, 224, 18, TFT_WHITE);
  c.fillRect(10, 72, 220 * (pct < 0 ? 0 : pct > 100 ? 100 : pct) / 100, 14, TFT_GREEN);
  push();
}

void drawError(const char* l1, const char* l2) {
  auto& c = *g_cv;
  c.fillScreen(TFT_BLACK);
  c.setTextColor(TFT_ORANGE);
  c.setTextDatum(top_left);
  c.setFont(&fonts::FreeSansBold12pt7b);
  c.drawString(l1, 8, 30);
  c.setFont(&fonts::FreeSans9pt7b);
  c.setTextColor(TFT_WHITE);
  c.drawString(l2, 8, 70);
  push();
}

void updateScreen() {
  const uint8_t st = g_state.load(), li = g_light.load();
  const auto S = static_cast<gsx::Sequencer::State>(st);
  const uint32_t now = millis();
  if (S == gsx::Sequencer::State::Saving) return;  // saveRecording() draws its progress
  const bool changed = st != g_drawn_state || li != g_drawn_light;
  if (S == gsx::Sequencer::State::Idle) {
    if (changed || now - g_drawn_ms > 2000) drawIdle();
    else return;
  } else if (changed || (li == static_cast<uint8_t>(gsx::Sequencer::Light::Green) && now - g_drawn_ms > 100)) {
    drawLight(li);
  } else {
    return;
  }
  g_drawn_state = st;
  g_drawn_light = li;
  g_drawn_ms = now;
}

// ------------------------------------------------------------------ USB serial commands
void printInfo() {
  request(RInfo, nullptr);
  const auto S = static_cast<gsx::Sequencer::State>(g_state.load());
  const char* st = S == gsx::Sequencer::State::Idle ? "idle" : S == gsx::Sequencer::State::Saving ? "saving" : "recording";
  Serial.printf("{\"t\":\"exp_info\",\"fw\":\"%s\",\"board\":\"%s\",\"imu_ok\":%s,\"mic_ok\":%s,\"fs_ok\":%s,"
                "\"recs\":%d,\"next\":%d,\"free\":%lu,\"total\":%lu,\"rtc\":\"%s\",\"batt_mv\":%d,\"batt_pct\":%d,"
                "\"mic_vol\":%u,\"red_ms\":%lu,\"gap_ms\":%lu,\"max_s\":%lu,\"state\":\"%s\",\"err\":\"%s\","
                "\"reset\":\"%s\",\"mode\":\"experiment\"}\n",
                kFw, app::kBoardName, g_imu_ok ? "true" : "false", g_mic_ok ? "true" : "false",
                g_fs_ok ? "true" : "false", countRecordings(), g_next_id, static_cast<unsigned long>(freeBytes()),
                static_cast<unsigned long>(g_fs_ok ? LittleFS.totalBytes() : 0), g_req_out, g_batt_mv.load(),
                g_batt_pct.load(), static_cast<unsigned>(g_mic_vol), static_cast<unsigned long>(g_cfg.red_ms),
                static_cast<unsigned long>(g_cfg.gap_ms), static_cast<unsigned long>(g_cfg.max_ms / 1000), st, g_err,
                resetReason());
}

// Reads the first section (META) of a recording into buf; returns its length (0 on failure).
size_t readMeta(File& f, char* buf, size_t cap) {
  uint8_t h[12];
  if (f.read(h, 12) != 12 || memcmp(h, gsx::kMagic, 4) != 0 || memcmp(h + 4, "META", 4) != 0) return 0;
  const uint32_t len = h[8] | (h[9] << 8) | (h[10] << 16) | (uint32_t(h[11]) << 24);
  if (len + 1 > cap) return 0;
  if (f.read(reinterpret_cast<uint8_t*>(buf), len) != len) return 0;
  buf[len] = 0;
  return len;
}

void listRecordings() {
  Serial.print("{\"t\":\"exp_ls\",\"files\":[");
  bool first = true;
  if (g_fs_ok) {
    static char* meta = nullptr;
    if (!meta) meta = static_cast<char*>(heap_caps_malloc(kMetaCap + 1, MALLOC_CAP_SPIRAM));
    File root = LittleFS.open("/");
    for (File f = root.openNextFile(); f; f = root.openNextFile()) {
      int id;
      if (sscanf(f.name(), "r%d.gsx", &id) != 1 || strstr(f.name(), ".tmp")) continue;
      double dur = -1;
      const char* rtc = "";
      const char* end = "";
      JsonDocument d;
      if (meta && readMeta(f, meta, kMetaCap + 1) && !deserializeJson(d, meta)) {
        dur = d["dur_s"] | -1.0;
        rtc = d["rtc_start"] | "";
        end = d["end"] | "";
      }
      Serial.printf("%s{\"id\":%d,\"name\":\"%s\",\"bytes\":%lu,\"dur_s\":%.2f,\"rtc_start\":\"%s\",\"end\":\"%s\"}",
                    first ? "" : ",", id, f.name(), static_cast<unsigned long>(f.size()), dur, rtc, end);
      first = false;
    }
  }
  Serial.printf("],\"free\":%lu,\"total\":%lu}\n", static_cast<unsigned long>(freeBytes()),
                static_cast<unsigned long>(g_fs_ok ? LittleFS.totalBytes() : 0));
}

void sendRecording(int id) {
  char name[24];
  fileName(id, name, sizeof name);
  File f = g_fs_ok ? LittleFS.open(name, "r") : File();
  if (!f) {
    Serial.printf("{\"t\":\"exp_err\",\"cmd\":\"get\",\"id\":%d,\"msg\":\"no such recording\"}\n", id);
    return;
  }
  auto rd = [&](uint8_t* b, size_t n) -> size_t { return f.read(b, n); };
  auto out = [](const char* t, size_t n) { Serial.write(reinterpret_cast<const uint8_t*>(t), n); };
  gsx::sendFile(id, name + 1, static_cast<uint32_t>(f.size()), rd, out);
  Serial.flush();
  f.close();
}

void removeRecordings(const char* arg) {
  int n = 0;
  if (g_fs_ok) {
    if (!strcmp(arg, "all")) {
      File root = LittleFS.open("/");
      char names[64][24];
      int m = 0;
      for (File f = root.openNextFile(); f && m < 64; f = root.openNextFile()) {
        int id;
        if (sscanf(f.name(), "r%d.gsx", &id) == 1) snprintf(names[m++], 24, "/%s", f.name());
      }
      root.close();
      for (int i = 0; i < m; ++i) n += LittleFS.remove(names[i]) ? 1 : 0;
    } else {
      char name[24];
      fileName(atoi(arg), name, sizeof name);
      n = LittleFS.remove(name) ? 1 : 0;
    }
  }
  checkSpace();
  g_drawn_state = 255;  // redraw
  Serial.printf("{\"t\":\"exp_rm\",\"removed\":%d,\"free\":%lu}\n", n, static_cast<unsigned long>(freeBytes()));
}

void help() {
  Serial.println("exp: commands: exp info | exp ls | exp get <id> | exp rm <id|all> | exp time <YYYY-MM-DDTHH:MM:SS> |");
  Serial.println("exp:   exp mic <0-255> (ES8311 ADC volume, 191 = 0 dB) | exp cd <red_ms> <gap_ms> <max_s> | regs |");
  Serial.println("exp:   mode swing (experiment mode; double-press the side key to switch)");
}

void command(char* line) {
  const auto S = static_cast<gsx::Sequencer::State>(g_state.load());
  const bool idle = S == gsx::Sequencer::State::Idle;
  char a[48] = "";
  int id = 0, r = 0, gp = 0, mx = 0;
  if (!strcmp(line, "exp info")) {
    printInfo();
  } else if (!idle) {
    Serial.println("{\"t\":\"exp_busy\"}");
  } else if (!strcmp(line, "exp ls")) {
    listRecordings();
  } else if (sscanf(line, "exp get %d", &id) == 1) {
    sendRecording(id);
  } else if (sscanf(line, "exp rm %47s", a) == 1) {
    removeRecordings(a);
  } else if (sscanf(line, "exp time %47s", a) == 1) {
    const bool ok = request(RSetTime, a);
    request(RInfo, nullptr);
    Serial.printf("{\"t\":\"exp_time\",\"ok\":%s,\"rtc\":\"%s\"}\n", ok ? "true" : "false", g_req_out);
  } else if (sscanf(line, "exp mic %d", &r) == 1) {
    snprintf(a, sizeof a, "%d", r);
    const bool ok = request(RMicVol, a);
    if (ok) g_prefs.putUChar("mic_vol", g_mic_vol);
    Serial.printf("{\"t\":\"exp_mic\",\"ok\":%s,\"adc_vol_reg\":%u,\"adc_vol_db\":%.1f}\n", ok ? "true" : "false",
                  static_cast<unsigned>(g_mic_vol), (g_mic_vol - 0xBF) * 0.5);
  } else if (sscanf(line, "exp cd %d %d %d", &r, &gp, &mx) == 3 && r >= 200 && r <= 5000 && gp >= 0 && gp <= 3000 &&
             mx >= 3 && mx <= static_cast<int>(kMaxSeconds)) {
    g_cfg.red_ms = r;
    g_cfg.gap_ms = gp;
    g_cfg.max_ms = mx * 1000u;
    g_seq.config(g_cfg);  // idle: imuTask is not inside the sequence now
    g_prefs.putUInt("red_ms", g_cfg.red_ms);
    g_prefs.putUInt("gap_ms", g_cfg.gap_ms);
    g_prefs.putUInt("max_ms", g_cfg.max_ms);
    Serial.printf("{\"t\":\"exp_cd\",\"red_ms\":%d,\"gap_ms\":%d,\"max_s\":%d}\n", r, gp, mx);
  } else if (sscanf(line, "mode %15s", a) == 1) {
    appmode::Mode m;
    if (!appmode::parse(a, &m)) Serial.println("mode: swing | experiment");
    else if (m == appmode::Mode::Experiment) Serial.println("mode: already in experiment mode");
    else appmode::switchTo(m);  // idle, from loop()
  } else if (!strcmp(line, "regs")) {
    const bool ok = request(RRegs, nullptr);
    Serial.printf("regs %s (%s)\n", g_req_out, ok ? "ok" : "MISMATCH");
  } else if (line[0]) {
    help();
  }
}

void serialCommands() {
  static char line[96];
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
    command(line);
  }
}

template <typename T>
T* psram(size_t n) {
  return static_cast<T*>(heap_caps_malloc(n * sizeof(T), MALLOC_CAP_SPIRAM));
}

}  // namespace

// ------------------------------------------------------------------ Arduino (Experiment mode)
void experimentSetup() {
  auto cfg = M5.config();
  cfg.internal_mic = true;
  cfg.internal_spk = false;
  M5.begin(cfg);  // also uploads the BMI270 configuration blob
  Serial.setTxBufferSize(4096);  // before begin (HWCDC default 256 B): faster "exp get" transfers
  Serial.begin(115200);
  M5.Display.setRotation(1);
  M5.Display.setBrightness(120);
  g_cv = new M5Canvas(&M5.Display);
  g_cv->setPsram(true);
  g_cv->createSprite(240, 135);
  Serial.printf("exp: GolfSense experiment recorder %s, reset reason: %s\n", kFw, resetReason());

  g_prefs.begin("gsexp", false);
  g_next_id = g_prefs.getInt("next_id", 1);
  g_mic_vol = g_prefs.getUChar("mic_vol", kMicVolDefault);
  g_cfg.red_ms = g_prefs.getUInt("red_ms", g_cfg.red_ms);
  g_cfg.gap_ms = g_prefs.getUInt("gap_ms", g_cfg.gap_ms);
  g_cfg.max_ms = g_prefs.getUInt("max_ms", g_cfg.max_ms);
  g_seq.config(g_cfg);

  drawError("Preparing storage", "First start: up to a minute");
  g_fs_ok = LittleFS.begin(true, "/littlefs", 10, "spiffs");
  if (!g_fs_ok) snprintf(g_err, sizeof g_err, "Storage failed");
  // ids keep counting after deletes; never reuse one that is still on the stick
  if (g_fs_ok) {
    File root = LittleFS.open("/");
    for (File f = root.openNextFile(); f; f = root.openNextFile()) {
      int id;
      if (sscanf(f.name(), "r%d.gsx", &id) == 1 && id >= g_next_id) g_next_id = id + 1;
    }
  }
  checkSpace();

  g_frames = psram<int16_t>(kMaxFrames * 6);
  g_gaps = psram<gsx::Gap>(kMaxGaps);
  g_polls = psram<gsx::Poll>(kMaxPolls);
  g_mic = psram<int16_t>(kMaxMic);
  g_blocks = psram<gsx::MicChunk>(kMaxMicBlocks);
  g_slow = psram<gsx::Slow>(kMaxSlow);
  g_events = psram<gsx::Event>(kMaxEvents);
  if (!g_frames || !g_gaps || !g_polls || !g_mic || !g_blocks || !g_slow || !g_events) {
    drawError("Out of memory", "PSRAM buffers");
    Serial.println("exp: PSRAM allocation failed");
    for (;;) delay(1000);
  }

  g_imu_ok = g_imu.begin();
  if (!g_imu_ok) {
    snprintf(g_err, sizeof g_err, "IMU: %s", g_imu.lastError());
    Serial.printf("exp: IMU init failed: %s\n", g_imu.lastError());
  } else {
    g_imu.readConfig();
    char regs[96];
    g_imu.configString(regs, sizeof regs);
    Serial.printf("exp: BMI270 %s: %s\n", g_imu.configOk() ? "ok" : "MISMATCH", regs);
  }
  g_mic_ok = micBegin();
  Serial.printf("exp: microphone %s (ADC volume reg 0x%02X, PGA reg 0x%02X)\n", g_mic_ok ? "ok" : "FAILED", g_mic_vol,
                g_mic_pga);
  Serial.printf("exp: storage %s, %lu bytes free, next recording #%d; free PSRAM %u\n", g_fs_ok ? "ok" : "FAILED",
                static_cast<unsigned long>(freeBytes()), g_next_id, static_cast<unsigned>(ESP.getFreePsram()));
  help();

  xTaskCreatePinnedToCore(imuTask, "imu", 6144, nullptr, 5, nullptr, 1);
}

void experimentLoop() {
  serialCommands();
  if (g_switch_req.exchange(false) && g_state.load() == static_cast<uint8_t>(gsx::Sequencer::State::Idle) &&
      !g_save_req.load())
    appmode::switchTo(appmode::Mode::Swing);
  if (g_save_req.exchange(false)) {
    const int id = g_next_id;
    drawSaving(id, 0);
    uint32_t bytes = 0;
    const uint32_t t0 = millis();
    const bool ok = g_fs_ok && saveRecording(id, &bytes);
    if (ok) {
      g_last_saved = id;
      g_last_dur = (g_tend.load() - g_t0.load()) / 1e6f;
      g_next_id = id + 1;
      g_prefs.putInt("next_id", g_next_id);
      g_saved_until = millis() + 4000;
      Serial.printf("exp: saved #%d: %.2f s (%s), %lu IMU frames (%lu lost), %lu mic samples, %lu bytes in %lu ms\n",
                    id, g_last_dur, g_endcode == gsx::kTimeout ? "time limit" : "button", 
                    static_cast<unsigned long>(g_nf.load()), static_cast<unsigned long>(g_lost.load()),
                    static_cast<unsigned long>(g_mic_done.load()), static_cast<unsigned long>(bytes),
                    static_cast<unsigned long>(millis() - t0));
    } else {
      Serial.printf("exp: saving #%d FAILED: %s\n", id, g_err);
    }
    checkSpace();
    g_saved = true;
    g_drawn_state = 255;
  }
  updateScreen();
  delay(10);
}
#endif  // !GS_BOARD_P3

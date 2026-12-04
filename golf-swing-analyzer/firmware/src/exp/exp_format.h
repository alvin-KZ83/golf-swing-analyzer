// Experiment step 1 (docs/10_experiment.md): the .gsx recording file, the USB transfer framing
// and the button / countdown sequence. Pure C++ (no Arduino), header-only:
//   src/exp/exp_main.cpp        writes it (the StickS3 firmware's Experiment mode, env sticks3)
//   test_host/exp_test.cpp      checks it (built and run by sim/tests/test_experiment.py)
//   sim/swingsim/gsx.py         reads it (analysis, sim/exp_report.py)
//   web/experiment.js           reads it (the USB download page)
//
// File: "GSX1", then sections until the end of the file, each
//   tag (4 ASCII bytes) | u32 length (little endian) | payload
// in this order: META (UTF-8 JSON), IMUS, IMUK, POLL, MICS, MICT, SLOW, EVNT. Readers skip
// tags they do not know. All numbers little endian; times are esp_timer microseconds since boot.
//   IMUS  int16 x 6 per BMI270 frame, raw counts, sensor axes, order gx gy gz ax ay az
//   IMUK  Gap records: the first frame's sample index, then one per jump in the index (FIFO loss)
//   POLL  Poll records: one per FIFO read (when, how many frames, the last frame's index)
//   MICS  int16 mono PCM, the microphone
//   MICT  MicChunk records: when each block of samples was handed over (for the clock fit)
//   SLOW  Slow records: temperatures, battery, USB voltage, charging (kinds below)
//   EVNT  Event records: buttons, countdown lights, start and stop (codes below)
#pragma once

#include <cstddef>
#include <cstdint>
#include <cstdio>
#include <cstring>

namespace gsx {

constexpr char kMagic[5] = "GSX1";
constexpr int kVersion = 1;

#pragma pack(push, 1)
struct Gap {          // IMUK
  int32_t index;      // position in IMUS
  int32_t k;          // sample index of that frame
  int32_t lost;       // frames missing before it (0 for the first record)
  int32_t pad;
};
struct Poll {         // POLL
  int64_t t_us;       // after the FIFO read
  int32_t k_end;      // sample index of the last frame read (k_end of the previous poll if none)
  uint16_t fifo_bytes;
  uint16_t frames;
};
struct MicChunk {     // MICT
  int64_t t_us;       // when the block was complete (the capture task's release callback)
  uint32_t n_end;     // samples in MICS up to and including this block
  uint32_t flags;     // bit 0: first block after the capture (re)started
};
struct Slow {         // SLOW
  int64_t t_us;
  uint32_t kind;      // SlowKind
  float value;
};
struct Event {        // EVNT
  int64_t t_us;
  uint32_t code;      // EventCode
  int32_t arg;
};
#pragma pack(pop)
static_assert(sizeof(Gap) == 16 && sizeof(Poll) == 16 && sizeof(MicChunk) == 16 && sizeof(Slow) == 16 &&
                  sizeof(Event) == 16,
              "records are 16 bytes");

enum SlowKind : uint32_t {
  kImuTempC = 1,     // BMI270 temperature sensor (next to the gyro)
  kChipTempC = 2,    // ESP32-S3 internal sensor
  kBatteryMv = 3,    // M5PM1
  kVbusMv = 4,       // M5PM1: USB input voltage (0 = unplugged)
  kCharging = 5,     // 1 charging, 0 not
  kBatteryPct = 6,   // M5Unified's estimate
};

enum EventCode : uint32_t {
  kStart = 1,        // button A: recording starts (t0)
  kRedOn = 2,        // arg: 1, 2, ... which red
  kLightOff = 3,     // arg: after which red
  kGreenOn = 4,      // go
  kStop = 5,         // button A: recording ends
  kTimeout = 6,      // the time limit ended it
  kBtnADown = 10,
  kBtnAUp = 11,
  kBtnBDown = 12,
  kBtnBUp = 13,
  kMicLost = 20,     // arg: blocks the microphone could not deliver (buffer full)
  kImuGap = 21,      // arg: frames lost
};

// JSON names written into META, so a reader needs no table of its own.
constexpr const char* kSlowNames = "{\"1\":\"imu_temp_c\",\"2\":\"chip_temp_c\",\"3\":\"battery_mv\","
                                   "\"4\":\"vbus_mv\",\"5\":\"charging\",\"6\":\"battery_pct\"}";
constexpr const char* kEventNames = "{\"1\":\"start\",\"2\":\"red_on\",\"3\":\"light_off\",\"4\":\"green_on\","
                                    "\"5\":\"stop\",\"6\":\"timeout\",\"10\":\"btn_a_down\",\"11\":\"btn_a_up\","
                                    "\"12\":\"btn_b_down\",\"13\":\"btn_b_up\",\"20\":\"mic_lost\",\"21\":\"imu_gap\"}";

// ---------------------------------------------------------------- bytes
inline void putU32(uint8_t* p, uint32_t v) {
  p[0] = v & 0xFF;
  p[1] = (v >> 8) & 0xFF;
  p[2] = (v >> 16) & 0xFF;
  p[3] = (v >> 24) & 0xFF;
}

// out(const void* data, size_t len) receives the file in order.
template <typename Out>
void writeMagic(Out&& out) {
  out(kMagic, 4);
}
template <typename Out>
void writeSection(Out&& out, const char (&tag)[5], const void* data, uint32_t len) {
  uint8_t h[8];
  std::memcpy(h, tag, 4);
  putU32(h + 4, len);
  out(h, 8);
  if (len) out(data, len);
}
inline constexpr uint32_t sectionBytes(uint32_t len) { return 8 + len; }

// CRC-32 (IEEE 802.3, as zlib.crc32), table driven: a 1 MB file takes a few ms on the ESP32-S3.
class Crc32 {
 public:
  Crc32() {
    for (uint32_t i = 0; i < 256; ++i) {
      uint32_t c = i;
      for (int b = 0; b < 8; ++b) c = (c >> 1) ^ (0xEDB88320u & (0u - (c & 1u)));
      t_[i] = c;
    }
  }
  void add(const void* data, size_t n) {
    const uint8_t* p = static_cast<const uint8_t*>(data);
    for (size_t i = 0; i < n; ++i) c_ = t_[(c_ ^ p[i]) & 0xFF] ^ (c_ >> 8);
  }
  uint32_t value() const { return ~c_; }
  void reset() { c_ = 0xFFFFFFFFu; }

 private:
  uint32_t t_[256];
  uint32_t c_ = 0xFFFFFFFFu;
};

// Standard base64 (RFC 4648, with '=' padding). out needs 4 * ceil(n / 3) + 1 bytes.
inline size_t base64(const uint8_t* in, size_t n, char* out) {
  static const char* A = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/";
  size_t o = 0, i = 0;
  for (; i + 2 < n; i += 3) {
    const uint32_t v = (uint32_t(in[i]) << 16) | (uint32_t(in[i + 1]) << 8) | in[i + 2];
    out[o++] = A[(v >> 18) & 63];
    out[o++] = A[(v >> 12) & 63];
    out[o++] = A[(v >> 6) & 63];
    out[o++] = A[v & 63];
  }
  if (i < n) {
    const uint32_t v = (uint32_t(in[i]) << 16) | (i + 1 < n ? uint32_t(in[i + 1]) << 8 : 0);
    out[o++] = A[(v >> 18) & 63];
    out[o++] = A[(v >> 12) & 63];
    out[o++] = i + 1 < n ? A[(v >> 6) & 63] : '=';
    out[o++] = '=';
  }
  out[o] = 0;
  return o;
}

// ---------------------------------------------------------------- USB transfer ("exp get <id>")
//   exp_begin {"id":7,"name":"r0007.gsx","bytes":N}
//   d <base64 of up to kLineBytes bytes>           (one line per block, in order)
//   exp_end {"id":7,"bytes":N,"crc32":"xxxxxxxx","lines":L}
// The CRC covers the file's bytes. read(uint8_t* buf, size_t max) returns the bytes read (0 at
// the end); out(const char* text, size_t len) sends text. Returns the CRC.
constexpr size_t kLineBytes = 768;

template <typename Read, typename Out>
uint32_t sendFile(int id, const char* name, uint32_t bytes, Read&& read, Out&& out) {
  char line[4 * kLineBytes / 3 + 8];
  uint8_t buf[kLineBytes];
  int n = std::snprintf(line, sizeof line, "exp_begin {\"id\":%d,\"name\":\"%s\",\"bytes\":%lu}\n", id, name,
                        static_cast<unsigned long>(bytes));
  out(line, static_cast<size_t>(n));
  Crc32 crc;
  uint32_t sent = 0, lines = 0;
  for (;;) {
    const size_t got = read(buf, kLineBytes);
    if (got == 0) break;
    crc.add(buf, got);
    line[0] = 'd';
    line[1] = ' ';
    const size_t m = base64(buf, got, line + 2);
    line[2 + m] = '\n';
    out(line, 3 + m);
    sent += static_cast<uint32_t>(got);
    ++lines;
  }
  n = std::snprintf(line, sizeof line, "exp_end {\"id\":%d,\"bytes\":%lu,\"crc32\":\"%08lx\",\"lines\":%lu}\n", id,
                    static_cast<unsigned long>(sent), static_cast<unsigned long>(crc.value()),
                    static_cast<unsigned long>(lines));
  out(line, static_cast<size_t>(n));
  return crc.value();
}

// ---------------------------------------------------------------- META JSON
// A small appending writer into a fixed buffer: commas are placed automatically. Strings are
// escaped (quotes, backslashes, control characters). overflow() is true if anything was cut.
class Json {
 public:
  Json(char* buf, size_t cap) : b_(buf), cap_(cap) {
    if (cap_) b_[0] = 0;
  }
  Json& beginObj(const char* key = nullptr) { return open(key, '{'); }
  Json& endObj() { return close('}'); }
  Json& beginArr(const char* key = nullptr) { return open(key, '['); }
  Json& endArr() { return close(']'); }
  Json& str(const char* key, const char* v) {
    sep(key);
    if (!v) return lit("null");
    put('"');
    for (const char* p = v; *p; ++p) {
      const unsigned char c = static_cast<unsigned char>(*p);
      if (c == '"' || c == '\\') {
        put('\\');
        put(static_cast<char>(c));
      } else if (c < 0x20) {
        char e[8];
        std::snprintf(e, sizeof e, "\\u%04x", c);
        raw(e);
      } else {
        put(static_cast<char>(c));
      }
    }
    put('"');
    return *this;
  }
  Json& num(const char* key, double v, int digits = 6) {
    sep(key);
    if (!(v == v) || v > 1e300 || v < -1e300) return lit("null");  // NaN / inf
    char e[40];
    std::snprintf(e, sizeof e, "%.*g", digits, v);
    return lit(e);
  }
  Json& i64(const char* key, long long v) {
    sep(key);
    char e[24];
    std::snprintf(e, sizeof e, "%lld", v);
    return lit(e);
  }
  Json& boolean(const char* key, bool v) {
    sep(key);
    return lit(v ? "true" : "false");
  }
  Json& null(const char* key) {
    sep(key);
    return lit("null");
  }
  // a value that is already JSON (e.g. kSlowNames)
  Json& rawValue(const char* key, const char* json) {
    sep(key);
    return lit(json);
  }
  const char* c_str() const { return b_; }
  size_t size() const { return n_; }
  bool overflow() const { return over_; }

 private:
  Json& open(const char* key, char c) {
    sep(key);
    put(c);
    if (depth_ < kDepth) first_[depth_] = true;
    ++depth_;
    return *this;
  }
  Json& close(char c) {
    if (depth_ > 0) --depth_;
    put(c);
    return *this;
  }
  void sep(const char* key) {
    if (depth_ > 0 && depth_ <= kDepth) {
      if (!first_[depth_ - 1]) put(',');
      first_[depth_ - 1] = false;
    }
    if (key) {
      put('"');
      raw(key);
      put('"');
      put(':');
    }
  }
  Json& lit(const char* s) {
    raw(s);
    return *this;
  }
  void raw(const char* s) {
    while (*s) put(*s++);
  }
  void put(char c) {
    if (n_ + 1 < cap_) {
      b_[n_++] = c;
      b_[n_] = 0;
    } else {
      over_ = true;
    }
  }
  static constexpr int kDepth = 16;
  char* b_;
  size_t cap_, n_ = 0;
  int depth_ = 0;
  bool first_[kDepth] = {};
  bool over_ = false;
};

// ---------------------------------------------------------------- button / countdown sequence
// Idle --A--> Countdown: red, off, red, off, ... green --> Recording --A or time limit--> Saving
// --saved()--> Idle. A press during the countdown cancels (back to Idle, nothing kept).
// Recording starts at the press (t0): the countdown is part of the data (the club at address).
// tick() runs at least every few ms; events go to emit(t_us, code, arg).
struct SeqConfig {
  uint32_t red_ms = 1000;      // each red light
  uint32_t gap_ms = 300;       // dark between the lights
  int n_red = 2;
  uint32_t max_ms = 20000;     // recording limit from the press
};

class Sequencer {
 public:
  enum class State : uint8_t { Idle, Countdown, Recording, Saving };
  enum class Light : uint8_t { None, Red, Off, Green };

  explicit Sequencer(const SeqConfig& c = SeqConfig()) : c_(c) {}
  void config(const SeqConfig& c) { c_ = c; }
  const SeqConfig& config() const { return c_; }

  // Button A pressed at t_us.
  template <typename Emit>
  void pressA(int64_t t_us, Emit&& emit) {
    switch (st_) {
      case State::Idle:
        st_ = State::Countdown;
        t0_ = t_us;
        step_ = -1;
        end_code_ = 0;
        emit(t_us, kStart, 0);
        tick(t_us, emit);
        break;
      case State::Countdown:
        st_ = State::Idle;  // cancel
        light_ = Light::None;
        cancelled_ = true;
        break;
      case State::Recording:
        stop(t_us, kStop, emit);
        break;
      case State::Saving:
        break;
    }
  }

  template <typename Emit>
  void tick(int64_t t_us, Emit&& emit) {
    if (st_ == State::Countdown) {
      // steps: 2i = red i+1 on, 2i+1 = off after it; 2 * n_red = green
      const int64_t el = (t_us - t0_) / 1000;
      const int64_t per = static_cast<int64_t>(c_.red_ms) + c_.gap_ms;
      int want = static_cast<int>(2 * (el / per) + ((el % per) >= c_.red_ms ? 1 : 0));
      if (want > 2 * c_.n_red) want = 2 * c_.n_red;
      while (step_ < want) {
        ++step_;
        const int64_t ts = t0_ + 1000 * (static_cast<int64_t>(step_ / 2) * per + (step_ % 2 ? c_.red_ms : 0));
        if (step_ == 2 * c_.n_red) {
          light_ = Light::Green;
          st_ = State::Recording;
          emit(ts, kGreenOn, 0);
        } else if (step_ % 2 == 0) {
          light_ = Light::Red;
          emit(ts, kRedOn, step_ / 2 + 1);
        } else {
          light_ = Light::Off;
          emit(ts, kLightOff, step_ / 2 + 1);
        }
      }
    }
    if ((st_ == State::Countdown || st_ == State::Recording) && t_us - t0_ >= int64_t(c_.max_ms) * 1000)
      stop(t_us, kTimeout, emit);
  }

  void saved() {
    if (st_ == State::Saving) st_ = State::Idle;
    light_ = Light::None;
  }
  // Consume "the last countdown was cancelled" (the caller drops its buffers).
  bool takeCancelled() {
    const bool c = cancelled_;
    cancelled_ = false;
    return c;
  }

  State state() const { return st_; }
  Light light() const { return light_; }
  bool capturing() const { return st_ == State::Countdown || st_ == State::Recording; }
  int64_t t0() const { return t0_; }
  int64_t tEnd() const { return t_end_; }
  uint32_t endCode() const { return end_code_; }   // kStop or kTimeout

 private:
  template <typename Emit>
  void stop(int64_t t_us, uint32_t code, Emit&& emit) {
    st_ = State::Saving;
    light_ = Light::None;
    t_end_ = t_us;
    end_code_ = code;
    emit(t_us, code, 0);
  }
  SeqConfig c_;
  State st_ = State::Idle;
  Light light_ = Light::None;
  int64_t t0_ = 0, t_end_ = 0;
  int step_ = -1;
  uint32_t end_code_ = 0;
  bool cancelled_ = false;
};

}  // namespace gsx

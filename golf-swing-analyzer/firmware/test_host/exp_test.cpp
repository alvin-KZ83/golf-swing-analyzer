// Host test for src/exp/exp_format.h (Experiment step 1, docs/10_experiment.md): CRC32, base64,
// the META JSON writer, the countdown / recording sequence, and a synthetic .gsx file plus its
// USB transfer text for the readers (sim/swingsim/gsx.py, web/experiment.js).
//   exp_test <file.gsx> <transfer.txt>     built and run by sim/tests/test_experiment.py
// The synthetic values follow formulas the Python test repeats (see pattern() below).
#include <cstdio>
#include <cstring>
#include <string>
#include <vector>

#include "exp/exp_format.h"

static int g_fail = 0;
#define CHECK(cond, ...)                              \
  do {                                                \
    if (!(cond)) {                                    \
      ++g_fail;                                       \
      std::printf("FAIL %s:%d ", __FILE__, __LINE__); \
      std::printf(__VA_ARGS__);                       \
      std::printf("\n");                              \
    }                                                 \
  } while (0)

static std::string b64(const char* s) {
  char out[64];
  gsx::base64(reinterpret_cast<const uint8_t*>(s), std::strlen(s), out);
  return out;
}

static void testPrimitives() {
  gsx::Crc32 c;
  c.add("123456789", 9);
  CHECK(c.value() == 0xCBF43926u, "crc32 %08x", c.value());
  const char* in[] = {"", "f", "fo", "foo", "foob", "fooba", "foobar"};
  const char* want[] = {"", "Zg==", "Zm8=", "Zm9v", "Zm9vYg==", "Zm9vYmE=", "Zm9vYmFy"};
  for (int i = 0; i < 7; ++i) CHECK(b64(in[i]) == want[i], "base64(%s) = %s", in[i], b64(in[i]).c_str());

  char buf[256];
  gsx::Json j(buf, sizeof buf);
  j.beginObj().str("a", "x\"y\\z\n").i64("n", -5).num("f", 0.5).boolean("b", true).null("z");
  j.beginArr("arr").i64(nullptr, 1).i64(nullptr, 2).endArr();
  j.beginObj("o").rawValue("k", "{\"1\":\"x\"}").endObj().endObj();
  const char* jw = "{\"a\":\"x\\\"y\\\\z\\u000a\",\"n\":-5,\"f\":0.5,\"b\":true,\"z\":null,\"arr\":[1,2],\"o\":{\"k\":{\"1\":\"x\"}}}";
  CHECK(std::strcmp(buf, jw) == 0 && !j.overflow(), "json %s", buf);
  char small[16];
  gsx::Json k(small, sizeof small);
  k.beginObj().str("long", "0123456789abcdef").endObj();
  CHECK(k.overflow() && std::strlen(small) == 15, "json overflow %s", small);
}

struct Ev {
  int64_t t;
  uint32_t code;
  int32_t arg;
};

static void testSequence() {
  gsx::SeqConfig c;  // red 1000, gap 300, 2 reds, 20 s
  gsx::Sequencer s(c);
  std::vector<Ev> ev;
  auto emit = [&](int64_t t, uint32_t code, int32_t arg) { ev.push_back({t, code, arg}); };
  using St = gsx::Sequencer::State;
  using Li = gsx::Sequencer::Light;
  int64_t t = 1000000;
  s.pressA(t, emit);
  CHECK(s.state() == St::Countdown && s.light() == Li::Red && s.capturing(), "after press");
  bool seen_off = false;
  for (; t < 4000000; t += 4000) {
    s.tick(t, emit);
    if (t > 2010000 && t < 2290000) seen_off |= s.light() == Li::Off;
  }
  CHECK(seen_off, "dark gap between the reds");
  CHECK(s.state() == St::Recording && s.light() == Li::Green, "green after the countdown");
  const Ev want[] = {{1000000, gsx::kStart, 0},     {1000000, gsx::kRedOn, 1},    {2000000, gsx::kLightOff, 1},
                     {2300000, gsx::kRedOn, 2},     {3300000, gsx::kLightOff, 2}, {3600000, gsx::kGreenOn, 0}};
  CHECK(ev.size() == 6, "countdown events %zu", ev.size());
  for (size_t i = 0; i < 6 && i < ev.size(); ++i)
    CHECK(ev[i].t == want[i].t && ev[i].code == want[i].code && ev[i].arg == want[i].arg, "event %zu: %lld %u %d", i,
          static_cast<long long>(ev[i].t), ev[i].code, ev[i].arg);
  s.pressA(5000000, emit);
  CHECK(s.state() == St::Saving && s.endCode() == gsx::kStop && s.tEnd() == 5000000 && !s.capturing(), "stop");
  CHECK(ev.back().code == gsx::kStop, "stop event");
  s.pressA(5100000, emit);  // ignored while saving
  CHECK(s.state() == St::Saving && ev.size() == 7, "press while saving");
  s.saved();
  CHECK(s.state() == St::Idle && s.light() == Li::None, "idle after saving");

  // cancel during the countdown
  ev.clear();
  s.pressA(10000000, emit);
  s.tick(10500000, emit);
  s.pressA(10600000, emit);
  CHECK(s.state() == St::Idle && s.takeCancelled() && !s.takeCancelled() && ev.size() == 2, "cancel");

  // time limit
  ev.clear();
  gsx::SeqConfig c2;
  c2.max_ms = 5000;
  s.config(c2);
  s.pressA(20000000, emit);
  for (int64_t u = 20000000; u <= 26000000 && s.state() != St::Saving; u += 4000) s.tick(u, emit);
  CHECK(s.state() == St::Saving && s.endCode() == gsx::kTimeout && s.tEnd() >= 25000000 && s.tEnd() < 25004001,
        "timeout at %lld", static_cast<long long>(s.tEnd()));
}

// The synthetic recording: the Python test computes the same values.
static int16_t pattern(int i, int a) { return static_cast<int16_t>(((i * 37 + a * 4099) % 60001) - 30000); }

int main(int argc, char** argv) {
  testPrimitives();
  testSequence();

  // ---- a synthetic file: 2000 frames with one gap of 5 after frame 1200
  const int nf = 2000;
  std::vector<int16_t> imu(6 * nf);
  for (int i = 0; i < nf; ++i)
    for (int a = 0; a < 6; ++a) imu[6 * i + a] = pattern(i, a);
  std::vector<gsx::Gap> gaps = {{0, 1000, 0, 0}, {1200, 2205, 5, 0}};
  std::vector<gsx::Poll> polls;
  for (int p = 0; p < 300; ++p)
    polls.push_back(gsx::Poll{1000000 + 4000LL * p, 1000 + 7 * p, static_cast<uint16_t>(13 * (p % 9)),
                              static_cast<uint16_t>(p % 9)});
  const int nm = 16000;
  std::vector<int16_t> mic(nm);
  for (int i = 0; i < nm; ++i) mic[i] = static_cast<int16_t>((i * 113) % 65536 - 32768);
  std::vector<gsx::MicChunk> blocks;
  for (int b = 0; b < nm / 256; ++b)
    blocks.push_back(gsx::MicChunk{1020000 + 16000LL * b, static_cast<uint32_t>(256 * (b + 1)), b == 0 ? 1u : 0u});
  std::vector<gsx::Slow> slow = {{1000000, gsx::kImuTempC, 31.25f}, {1500000, gsx::kBatteryMv, 4012.0f},
                                 {1500000, gsx::kCharging, 0.0f}};
  std::vector<gsx::Event> events = {{1000000, gsx::kStart, 0}, {3600000, gsx::kGreenOn, 0}, {6000000, gsx::kStop, 0}};
  char meta[2048];
  gsx::Json j(meta, sizeof meta);
  j.beginObj().str("format", "gsx").i64("v", gsx::kVersion).i64("rec", 7).num("dur_s", 5.0);
  j.beginObj("imu").num("odr_hz", 1600).num("lsb_per_dps", 16.384).num("lsb_per_g", 2048).i64("frames", nf).endObj();
  j.beginObj("mic").i64("rate_hz", 16000).i64("samples", nm).endObj();
  j.beginObj("slow").rawValue("kinds", gsx::kSlowNames).endObj();
  j.beginObj("events").rawValue("codes", gsx::kEventNames).endObj().endObj();
  CHECK(!j.overflow(), "meta overflow");

  std::vector<uint8_t> file;
  auto out = [&](const void* p, size_t n) {
    const uint8_t* b = static_cast<const uint8_t*>(p);
    file.insert(file.end(), b, b + n);
  };
  gsx::writeMagic(out);
  gsx::writeSection(out, "META", meta, static_cast<uint32_t>(j.size()));
  gsx::writeSection(out, "IMUS", imu.data(), static_cast<uint32_t>(imu.size() * 2));
  gsx::writeSection(out, "IMUK", gaps.data(), static_cast<uint32_t>(gaps.size() * 16));
  gsx::writeSection(out, "POLL", polls.data(), static_cast<uint32_t>(polls.size() * 16));
  gsx::writeSection(out, "MICS", mic.data(), static_cast<uint32_t>(mic.size() * 2));
  gsx::writeSection(out, "MICT", blocks.data(), static_cast<uint32_t>(blocks.size() * 16));
  gsx::writeSection(out, "SLOW", slow.data(), static_cast<uint32_t>(slow.size() * 16));
  gsx::writeSection(out, "EVNT", events.data(), static_cast<uint32_t>(events.size() * 16));
  const char extra[] = "future";
  gsx::writeSection(out, "XTRA", extra, 6);  // readers must skip unknown sections

  std::string text;
  size_t pos = 0;
  auto rd = [&](uint8_t* b, size_t n) -> size_t {
    const size_t m = std::min(n, file.size() - pos);
    std::memcpy(b, file.data() + pos, m);
    pos += m;
    return m;
  };
  auto tx = [&](const char* t, size_t n) { text.append(t, n); };
  const uint32_t crc = gsx::sendFile(7, "r0007.gsx", static_cast<uint32_t>(file.size()), rd, tx);
  gsx::Crc32 c;
  c.add(file.data(), file.size());
  CHECK(crc == c.value(), "transfer crc");
  CHECK(text.rfind("exp_begin {\"id\":7,\"name\":\"r0007.gsx\",\"bytes\":", 0) == 0, "begin line");

  if (argc >= 3) {
    FILE* f = std::fopen(argv[1], "wb");
    if (f) {
      std::fwrite(file.data(), 1, file.size(), f);
      std::fclose(f);
    }
    f = std::fopen(argv[2], "wb");
    if (f) {
      std::fwrite(text.data(), 1, text.size(), f);
      std::fclose(f);
    }
  }
  std::printf("file %zu bytes, transfer %zu chars, crc %08x\n", file.size(), text.size(), crc);
  std::printf(g_fail ? "%d FAILED\n" : "ALL PASS\n", g_fail);
  return g_fail ? 1 : 0;
}

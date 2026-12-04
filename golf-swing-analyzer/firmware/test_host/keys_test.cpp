// Host test for src/double_click.h (StickS3 KEY2: single press vs double press, docs/03 §6).
//   built and run by sim/tests/test_firmware_host.py
#include <cstdio>
#include <vector>

#include "double_click.h"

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

struct Out {
  uint32_t t;
  int what;
};

// Polls every `step` ms from t = 0 to t_end; a click at each time in `clicks` (rounded up to the
// next poll, as the firmware sees it). Returns what feed() reported, with the poll time.
static std::vector<Out> run(std::vector<uint32_t> clicks, uint32_t t_end, uint32_t step = 16) {
  keys::DoubleClick d;
  std::vector<Out> out;
  size_t i = 0;
  for (uint32_t t = 0; t <= t_end; t += step) {
    bool c = false;
    while (i < clicks.size() && clicks[i] <= t) {
      c = true;
      ++i;
    }
    const int w = d.feed(t, c);
    if (w) out.push_back({t, w});
  }
  return out;
}

int main() {
  using keys::DoubleClick;
  {  // one press: reported once, about window_ms later
    auto o = run({100}, 2000);
    CHECK(o.size() == 1 && o[0].what == DoubleClick::Single, "single: %zu events", o.size());
    if (!o.empty()) CHECK(o[0].t > 600 && o[0].t <= 640, "single at %u ms", o[0].t);
  }
  {  // two presses 250 ms apart: one double press at the second, no single
    auto o = run({100, 350}, 2000);
    CHECK(o.size() == 1 && o[0].what == DoubleClick::Double, "double: %zu events", o.size());
    if (!o.empty()) CHECK(o[0].t >= 350 && o[0].t < 370, "double at %u ms", o[0].t);
  }
  {  // two presses 700 ms apart: two single presses
    auto o = run({100, 800}, 2500);
    CHECK(o.size() == 2 && o[0].what == DoubleClick::Single && o[1].what == DoubleClick::Single,
          "two singles: %zu events", o.size());
  }
  {  // three quick presses: a double, then the third waits and is a single
    auto o = run({100, 300, 500}, 2500);
    CHECK(o.size() == 2 && o[0].what == DoubleClick::Double && o[1].what == DoubleClick::Single,
          "triple: %zu events", o.size());
  }
  {  // four quick presses: two doubles
    auto o = run({100, 300, 500, 700}, 2500);
    CHECK(o.size() == 2 && o[0].what == DoubleClick::Double && o[1].what == DoubleClick::Double,
          "quadruple: %zu events", o.size());
  }
  {  // a late poll: the second click arrives after the window without a poll in between
    keys::DoubleClick d;
    CHECK(d.feed(0, true) == DoubleClick::None, "first click pending");
    CHECK(d.pending(), "pending");
    CHECK(d.feed(900, true) == DoubleClick::Single, "earlier click reported as single");
    CHECK(d.pending(), "the new click waits");
    CHECK(d.feed(1000, true) == DoubleClick::Double, "then a double");
  }
  {  // millis() wrap-around
    keys::DoubleClick d;
    const uint32_t t0 = 0xFFFFFF00u;
    CHECK(d.feed(t0, true) == DoubleClick::None, "wrap: first");
    CHECK(d.feed(t0 + 200, true) == DoubleClick::Double, "wrap: double across the wrap");
  }
  {  // reset() drops a pending press (mode switch, prompt)
    keys::DoubleClick d;
    d.feed(0, true);
    d.reset();
    CHECK(d.feed(1000, false) == DoubleClick::None, "reset: nothing reported");
  }
  std::printf(g_fail ? "%d FAILED\n" : "ALL PASS\n", g_fail);
  return g_fail ? 1 : 0;
}

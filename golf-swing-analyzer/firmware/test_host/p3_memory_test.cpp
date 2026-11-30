// Measures the heap the analysis and capture buffers take with the product-board settings
// (app_config.h, GS_BOARD_P3) and checks they fit the module's 2 MB PSRAM with margin (P3-7).
//   built and run by sim/tests/test_firmware_host.py
#include <cstdio>
#include <cstdlib>
#include <new>
#include <vector>

#define GS_BOARD_P3
#include "app_config.h"
#include "swing_capture.h"
#include "swing_core.h"

static size_t g_bytes = 0;
void* operator new(size_t n) {
  g_bytes += n;
  if (void* p = std::malloc(n)) return p;
  throw std::bad_alloc();
}
void operator delete(void* p) noexcept { std::free(p); }
void operator delete(void* p, size_t) noexcept { std::free(p); }

int main() {
  size_t before = g_bytes;
  auto* an = new swing::Analyzer(app::kMaxWindow);
  const size_t analyzer = g_bytes - before;
  before = g_bytes;
  swing::CaptureConfig cc;
  cc.fs = app::kOdrNominal;
  auto* cap = new swing::SwingCapture(app::kRingSamples, cc);
  const size_t ring = g_bytes - before;
  before = g_bytes;
  std::vector<int16_t> win_s, last_s;
  std::vector<int32_t> win_k;
  win_s.reserve(6 * app::kMaxWindow);
  last_s.reserve(6 * app::kMaxWindow);
  win_k.reserve(app::kMaxWindow);
  const size_t windows = g_bytes - before;
  const size_t total = analyzer + ring + windows;
  const size_t limit = 1700 * 1024;  // P3-7: <= 1.7 MB of the 2 MB PSRAM
  std::printf("analyzer %zu kB, capture ring %zu kB, window copies %zu kB, total %zu kB (limit %zu kB)\n",
              analyzer / 1024, ring / 1024, windows / 1024, total / 1024, limit / 1024);
  // the capture must never hand the analyzer a window longer than it was sized for
  const double max_window_s = cc.pre_s + app::kMaxMotionS + cc.end_still_s;
  const bool window_ok = max_window_s * app::kOdrNominal <= app::kMaxWindow &&
                         app::kMaxWindow <= app::kRingSamples;
  std::printf("longest window %.1f s = %.0f samples (analyzer %zu, ring %zu) %s\n", max_window_s,
              max_window_s * app::kOdrNominal, app::kMaxWindow, app::kRingSamples, window_ok ? "OK" : "TOO LONG");
  delete an;
  delete cap;
  const bool ok = total <= limit && window_ok;
  std::printf("%s\n", ok ? "ALL PASS" : "FAILED");
  return ok ? 0 : 1;
}

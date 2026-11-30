// Host stand-in for the part of M5Unified / LovyanGFX that src/ui.cpp uses.
// Nothing is drawn: every call is logged as one text line, in the same format as the
// JS mock (web/dev/device.html), which must produce the identical log (check D-5).
// textWidth() follows LGFXBase::text_width with the real glyph metrics (font_metrics.h).
#pragma once

#include <algorithm>
#include <cstdarg>
#include <cstdint>
#include <cstdio>
#include <string>
#include <vector>

#include "font_metrics.h"

enum textdatum_t : uint8_t { top_left = 0, top_center = 1, top_right = 2, baseline_left = 16 };

struct FakeFont {
  const char* name;
  const FakeGlyph* glyphs;
  int first, last;
};
namespace fonts {
inline const FakeFont Font2{"Font2", kFont2Glyphs, kFont2First, kFont2Last};
inline const FakeFont Font4{"Font4", kFont4Glyphs, kFont4First, kFont4Last};
inline const FakeFont Font7{"Font7", kFont7Glyphs, kFont7First, kFont7Last};
inline const FakeFont FreeSansBold9pt7b{"FreeSansBold9pt7b", kFreeSansBold9pt7bGlyphs, kFreeSansBold9pt7bFirst,
                                        kFreeSansBold9pt7bLast};
inline const FakeFont FreeSansBold12pt7b{"FreeSansBold12pt7b", kFreeSansBold12pt7bGlyphs, kFreeSansBold12pt7bFirst,
                                         kFreeSansBold12pt7bLast};
}  // namespace fonts

inline std::vector<std::string>& fakeLog() {
  static std::vector<std::string> log;
  return log;
}
inline void fakeL(const char* fmt, ...) __attribute__((format(printf, 1, 2)));
inline void fakeL(const char* fmt, ...) {
  char b[256];
  va_list ap;
  va_start(ap, fmt);
  vsnprintf(b, sizeof b, fmt, ap);
  va_end(ap);
  fakeLog().emplace_back(b);
}

class FakeDisplay {
 public:
  void setRotation(int) {}
  void fillScreen(uint16_t) {}
  int width() const { return 240; }
  int height() const { return 135; }
};
struct FakeM5 {
  FakeDisplay Display;
};
inline FakeM5 M5;

class M5Canvas {
 public:
  explicit M5Canvas(FakeDisplay*) {}
  void setPsram(bool) {}
  void createSprite(int, int) {}
  void pushSprite(int x, int y) { fakeL("pushSprite(%d,%d)", x, y); }
  void fillScreen(uint16_t c) { fakeL("fillScreen(%u)", c); }
  void fillRect(int x, int y, int w, int h, uint16_t c) { fakeL("fillRect(%d,%d,%d,%d,%u)", x, y, w, h, c); }
  void drawFastHLine(int x, int y, int w, uint16_t c) { fakeL("drawFastHLine(%d,%d,%d,%u)", x, y, w, c); }
  void drawFastVLine(int x, int y, int h, uint16_t c) { fakeL("drawFastVLine(%d,%d,%d,%u)", x, y, h, c); }
  void fillCircle(int x, int y, int r, uint16_t c) { fakeL("fillCircle(%d,%d,%d,%u)", x, y, r, c); }
  void drawCircle(int x, int y, int r, uint16_t c) { fakeL("drawCircle(%d,%d,%d,%u)", x, y, r, c); }
  void fillRoundRect(int x, int y, int w, int h, int r, uint16_t c) {
    fakeL("fillRoundRect(%d,%d,%d,%d,%d,%u)", x, y, w, h, r, c);
  }
  void drawWideLine(int x0, int y0, int x1, int y1, float r, uint16_t c) {
    fakeL("drawWideLine(%d,%d,%d,%d,%g,%u)", x0, y0, x1, y1, r, c);
  }
  void setFont(const FakeFont* f) {
    font_ = f;
    fakeL("setFont(%s)", f->name);
  }
  void setTextDatum(textdatum_t d) {
    static const char* n[] = {"top_left", "top_center", "top_right"};
    fakeL("setTextDatum(%s)", d == baseline_left ? "baseline_left" : n[d]);
  }
  void setTextColor(uint16_t c) { fakeL("setTextColor(%u)", c); }
  int textWidth(const char* s) const {  // LGFXBase::text_width
    int left = 0, right = 0;
    for (; *s; ++s) {
      const int c = static_cast<unsigned char>(*s);
      if (c < font_->first || c > font_->last) continue;
      const FakeGlyph& g = font_->glyphs[c - font_->first];
      if (left == 0 && right == 0 && g.xo < 0) left = right = -g.xo;
      right = left + std::max<int>(g.adv, g.w + g.xo);
      left += g.adv;
    }
    return right;
  }
  void drawString(const char* s, int x, int y) { fakeL("drawString(\"%s\",%d,%d)", s, x, y); }

 private:
  const FakeFont* font_ = &fonts::Font2;
};

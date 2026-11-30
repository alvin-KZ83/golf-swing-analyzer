// The display device ui.cpp draws on: M5Unified's on the StickS3, the product board's own
// ST7789 setup (board_p3.cpp) on GS_BOARD_P3. ui.cpp only needs gsDisplay() and M5Canvas.
#pragma once

#if defined(GS_BOARD_P3)
#include <M5GFX.h>
lgfx::LGFX_Device& gsDisplay();
#else
#include <M5Unified.h>
inline auto& gsDisplay() { return M5.Display; }
#endif

// StickS3: one firmware, two modes (docs/03 §6.1). StickS3 only; the product board (GS_BOARD_P3)
// has the swing mode alone and main.cpp's setup()/loop().
//   Swing       the GolfSense app: lifecycle capture, analysis, BLE (main.cpp)
//   Experiment  the raw recorder of Experiment step 1 (exp/exp_main.cpp, docs/10_experiment.md)
// The mode is kept in NVS. A double press of KEY2 (the side key) saves the other mode and restarts
// the chip, so each mode sets up the hardware (BLE, microphone, PSRAM buffers) on a clean start,
// exactly as it does when it runs alone.
#pragma once

#include <cstdint>

namespace appmode {

enum class Mode : uint8_t { Swing = 0, Experiment = 1 };

Mode current();                       // the mode this start runs in
const char* name(Mode m);             // "swing", "experiment"
bool parse(const char* s, Mode* m);   // "swing" / "experiment" (also "exp")
// Two centred lines on the whole screen (the mode at power-on, the switch); call from the task
// that draws (setup / loop).
void splash(const char* title, const char* line, bool warn = false);
// Saves m, shows "<Mode> mode / Starting..." on the screen and restarts. Call from loop() only
// (it draws on the display).
[[noreturn]] void switchTo(Mode m);

}  // namespace appmode

// each mode's Arduino entry points (app_mode.cpp calls the current mode's pair)
void swingSetup();
void swingLoop();
void experimentSetup();
void experimentLoop();

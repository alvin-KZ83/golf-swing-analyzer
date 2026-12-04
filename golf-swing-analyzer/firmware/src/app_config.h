// Firmware-wide constants (design v0.3; docs/01_design_requirements.md, docs/03_interfaces.md)
#pragma once

#include <cstddef>
#include <cstdint>

namespace app {

constexpr const char* kFwVersion = "0.4.0";
constexpr int kProtoVersion = 1;
constexpr uint32_t kImuPollMs = 4;

#if defined(GS_BOARD_P3)
// ---- GolfSense product board (docs/05_product_design.md v0.3) -------------------------
constexpr const char* kBoardName = "GolfSense P3";
constexpr const char* kImuName = "LSM6DSV320X";
constexpr double kOdrNominal = 1920.0;            // P3-6/P3-7: 1.92 kHz, float analysis
constexpr double kGyroLsbPerDps = 1.0 / 0.140;    // +-4000 dps, 140 mdps/LSB
constexpr double kAccLsbPerG = 100.0;             // merged low-g / high-g output (lsm6_fifo.h)
constexpr double kGyroRangeDps = 4000.0;
constexpr double kAccRangeG = 320.0;
// buffers sized for the 2 MB PSRAM (docs/05 §6 G): capture keeps motions <= 4 s
constexpr size_t kRingSamples = 12288;            // 6.4 s
constexpr size_t kMaxWindow = 11520;              // 6.0 s = 1.5 s address + 4 s motion + 0.4 s finish
constexpr double kMaxMotionS = 4.0;
// mount: clamp below the grip, screen facing the golfer; calibration measures the real roll
constexpr double kMountRollDeg = 90.0;
constexpr double kMountRadialM = 0.0183;          // IMU from the shaft axis (product_cad.py, 14.5 mm shaft)
constexpr double kMountAlongM = -0.206;
constexpr bool kSpeedRigid = true;                // no clipping: rigid-body speed (docs/05 §6 F)
constexpr double kBatteryCutoffV = 3.40;          // docs/05 §3.3 E11
#else
// ---- M5Stack StickS3 (BMI270 on the internal I2C bus, shared with the PMIC and audio codec)
constexpr const char* kBoardName = "M5Stack StickS3";
constexpr const char* kImuName = "BMI270";
constexpr uint8_t kImuAddr = 0x68;
constexpr uint32_t kI2cHz = 400000;      // 1600 Hz FIFO at 13 B/frame uses ~47 % of the bus
constexpr double kOdrNominal = 1600.0;   // SR-1
constexpr double kGyroLsbPerDps = 16.384;
constexpr double kAccLsbPerG = 2048.0;
constexpr double kGyroRangeDps = 2000.0;
constexpr double kAccRangeG = 16.0;
// lifecycle capture (docs/09 §5): 1.5 s pre-roll + 8 s timeout + 0.5 s post-roll = 16000
constexpr size_t kRingSamples = 16384;    // 10.2 s at 1600 Hz
constexpr size_t kMaxWindow = kRingSamples;
constexpr double kMaxMotionS = 6.0;       // v0.3 SwingCapture only (not used on the StickS3)
// mount: on the shaft directly below the grip. Roll 270 deg = the user's attachment as measured
// in Experiment step 1 (docs/10 §11: gravity at address and the takeaway's direction, right-
// handed); the v0.3 product design's 60 deg did not match it. Calibration (SR-9) still wins.
constexpr double kMountRollDeg = 270.0;
constexpr double kMountRadialM = 0.013;
constexpr double kMountAlongM = -0.205;   // + toward the butt end
constexpr bool kSpeedRigid = false;       // accelerometer clips on the shaft (SR-12): gyro model
constexpr double kBatteryCutoffV = 0.0;   // the StickS3's PMIC handles it
#endif
constexpr double kGripCentreFromButtM = 0.09;

// ---- clubs (lever = gyro speed model lever, simulator values [A], FR-11 re-fits it)
struct ClubProfile {
  const char* name;
  const char* label;
  double length_m;
  double lever_m;
  bool putter;
};
constexpr ClubProfile kClubs[] = {
    {"driver", "Driver", 1.156, 0.143, false},
    {"7iron", "7-iron", 0.940, 0.131, false},
    {"wedge", "Wedge", 0.902, 0.138, false},
    {"putter", "Putter", 0.864, 0.65, true},
};
constexpr int kNumClubs = sizeof(kClubs) / sizeof(kClubs[0]);

// ---- BLE (docs/03_interfaces.md)
constexpr const char* kSvcUuid = "b1f50001-8d5e-4c2a-9f6b-3a7c2e9d4f10";
constexpr const char* kTxUuid = "b1f50002-8d5e-4c2a-9f6b-3a7c2e9d4f10";
constexpr const char* kRxUuid = "b1f50003-8d5e-4c2a-9f6b-3a7c2e9d4f10";

}  // namespace app

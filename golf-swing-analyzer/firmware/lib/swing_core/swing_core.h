// swing_core — portable swing analysis (C++17, no Arduino dependencies).
//
// 1:1 port of sim/swingsim/analysis.py (the reference implementation).
// The same file builds for the StickS3 and on a PC (firmware/test_host), where
// it is checked against the Python results on simulator test vectors (SR-8).
//
// Real type: float on the device (fast FPU), double on the host by default.
// Fits and the 3x3 eigen solve always use double (they are small).
#pragma once

#include <cstddef>
#include <cstdint>
#include <vector>

namespace swing {

#if defined(SWING_REAL_DOUBLE)
using real = double;
#else
using real = float;
#endif

constexpr double kG = 9.80665;
constexpr double kDeg = 3.14159265358979323846 / 180.0;
constexpr double kMph = 0.44704;

// Defaults = v0.3 design: StickS3 clamped on the shaft directly below the grip,
// rotated 60 deg about the shaft (design doc 3.4).
struct Mount {
  double roll_deg = 60.0;                   // stick rotation about the shaft
  double radial_offset_m = 0.013;           // IMU distance from the shaft axis
  double along_shaft_from_hands_m = -0.205; // + toward the butt end (negative = below grip)
};

struct Club {
  double hands_to_head_m = 1.066;           // club length - 0.09 m (grip centre)
  bool putter = false;
};

enum class Confidence : uint8_t { High, Medium, Low };

struct Config {
  Club club;
  Mount mount;
  // Mount rotation, same matrix as R_cs in the Python reference:
  // R_cs[i][j] = component j (sensor axes) of club axis i, i.e. row i = club
  // axis i (x = face normal, y, z = shaft toward butt) in sensor coordinates;
  // v_sensor[j] = sum_i R_cs[i][j] * v_club[i]. Default = nominal mount, roll 0.
  double R_cs[3][3] = {{0, 0, 1}, {1, 0, 0}, {0, 1, 0}};
  bool putt_mode = false;
  double still_gyro_dps = 8.0;
  double still_acc_dev_g = 0.08;
  double still_win_s = 0.20;
  double still_min_s = 0.40;
  double min_backswing_deg = 45.0;
  double min_down_peak_dps = 300.0;
  double impact_jerk_g_per_ms = 6.0;        // v0.3 (accel jump)
  double impact_gyro_drop_dps_per_ms = 80.0;// v0.3 raw-gyro magnitude drop; 0 = off
  bool speed_rigid = false;                 // v0.3: omega model on the shaft clamp
                                            // (accel clips); rigid for a high-g IMU
  double hands_lever_m = 0.143;             // omega model lever (per club, [A])
  bool sat_reconstruct = true;              // v0.2: cross-axis gyro reconstruction
  bool sign_from_peak = false;              // lifecycle (StickS3): swing direction from the
                                            // fastest sample, not the first 0.35 s
  double max_bias_dps = 0.0;                // lifecycle (StickS3, lc-0.2): an address whose mean
                                            // rate exceeds this is moving: zero bias (0 = off)

  // Defaults for the putter (analysis.py AnalysisConfig.for_mode)
  void applyPuttDefaults();
};

// Nominal mount rotation for a stick turned `roll_deg` about the shaft
// (sensor Y = shaft toward butt; sensor Z = screen normal, facing the target at 0 deg).
void nominalMount(double roll_deg, double R_cs[3][3]);
// Mount from the 2-pose calibration (SR-9): gravity direction measured in sensor
// axes with (1) the club vertical, grip up and (2) the club lying face-up.
bool calibratedMount(const double up_pose1[3], const double up_pose2[3], double R_cs[3][3]);

struct Gap {
  int32_t index;  // index of the first sample after the gap
  int32_t lost;   // number of lost samples
};

struct Input {
  const int16_t* samples = nullptr;  // n x 6 raw counts: gx gy gz ax ay az
  const int32_t* k = nullptr;        // sample indices (nullptr -> 0..n-1)
  size_t n = 0;
  double fs = 1600.0;                // sample rate used for timestamps (SR-4)
  double gyro_lsb_per_dps = 16.384;
  double acc_lsb_per_g = 2048.0;
  double gyro_range_dps = 2000.0;
  double acc_range_g = 16.0;
  const Gap* gaps = nullptr;
  size_t n_gaps = 0;
};

struct Result {
  bool ok = false;
  char reason[64] = {0};
  // events, seconds on the input time base
  double t_start = 0, t_top = 0, t_impact = 0, t_return = 0, t_finish = 0;
  // metrics
  double backswing_s = 0, downswing_s = 0, tempo_ratio = 0, backswing_deg = 0;
  double head_speed_mph = 0, head_speed_omega_mph = 0, head_speed_rigid_mph = 0;
  double hand_speed_mps = 0, club_rate_impact_dps = 0, club_rate_peak_dps = 0;
  double peak_before_impact_ms = 0, roll_rate_impact_dps = 0;
  double face_twist_open_deg = 0, face_angle_open_deg = 0, shaft_angle_address_deg = 0;
  bool impact = false;
  // quality
  double gyro_saturated_ms = 0, gyro_unrecovered_ms = 0, accel_saturated_ms = 0;
  int gaps = 0;
  double still_s = 0;
  Confidence confidence = Confidence::High;
  double bias_dps[3] = {0, 0, 0};
  // sample indices for Analyzer::clubTrace(): address window a0..a1, integration end
  int32_t frame_a0 = -1, frame_a1 = -1, frame_end = -1;
  bool bias_zero = false;  // the address moved (max_bias_dps): zero gyro bias was used
};

// Club orientation for the 3D swing view (docs/09 step F): twin of club_trace() in
// analysis.py. From the address to the end of an analysed motion, on a grid of `step` samples
// (a grid point lost in a FIFO gap takes the first sample after it). Orientation only: the
// hands are not tracked. World frame: Z = up (gravity at address), X = toward the target (the
// face normal at address, made horizontal), Y = Z x X.
struct ClubTrace {
  static constexpr size_t kMaxPoints = 800;
  double t0 = 0;               // s, the first point (the address), on the input time base
  double dt = 0;               // s between points (step / fs)
  int step = 0;                // samples between points
  size_t n = 0;
  int16_t q[kMaxPoints][4];    // club -> world quaternion w x y z, scaled by 32767
};

class Analyzer {
 public:
  // Pre-allocates working buffers for windows up to max_samples (no allocation
  // inside analyze() for windows within that size).
  explicit Analyzer(size_t max_samples = 12000);

  // Analyse one recording window. Returns the number of results written
  // (every motion segment preceded by a still address gives one result;
  // results with ok=false carry the rejection reason).
  // onset >= 0 (lifecycle windows, StickS3): only the motion that starts at sample `onset`,
  // from the last still run ending by onset + 0.15 s to the end of the window (a pause at the
  // top stays part of the swing). At most one result.
  size_t analyze(const Input& in, const Config& cfg, Result* out, size_t max_out, long onset = -1);

  // Right after analyze() on the same input: the club trace of the ok result r (cfg: the
  // same mount and reconstruction setting). hz: points per second; a longer motion gets a
  // coarser step (doubled until at most max_points fit). False if r has no frame.
  bool clubTrace(const Input& in, const Config& cfg, const Result& r, ClubTrace& out,
                 double hz = 200.0, size_t max_points = ClubTrace::kMaxPoints) const;

 private:
  void reserve(size_t n);
  bool segment(const Input& in, const Config& cfg, size_t s0, size_t s1, size_t m1,
               Result& res);

  // per-sample buffers (whole window)
  std::vector<double> t_;
  std::vector<real> w_;      // n*3 rad/s (after reconstruction)
  std::vector<real> f_;      // n*3 m/s^2
  std::vector<uint8_t> gsat_, gbad_, asat_, quiet_, still_;
  // per-segment buffers
  std::vector<real> q_;      // n*4
  std::vector<real> wc_;     // n*3
  std::vector<real> rate_, theta_, roll_, wperp_, jerk_;
  std::vector<double> fitx_, fity_;
};

const char* confidenceName(Confidence c);

}  // namespace swing

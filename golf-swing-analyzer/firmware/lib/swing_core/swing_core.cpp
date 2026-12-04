// swing_core.cpp — port of sim/swingsim/analysis.py. Keep the two in step:
// any change here must be mirrored in Python and re-verified with test_host.
#include "swing_core.h"

#include <algorithm>
#include <cmath>
#include <cstdio>
#include <cstring>
#include <limits>

namespace swing {
namespace {

// ------------------------------------------------------------- small vectors
struct V3 {
  double x, y, z;
};
inline V3 operator+(V3 a, V3 b) { return {a.x + b.x, a.y + b.y, a.z + b.z}; }
inline V3 operator-(V3 a, V3 b) { return {a.x - b.x, a.y - b.y, a.z - b.z}; }
inline V3 operator*(V3 a, double s) { return {a.x * s, a.y * s, a.z * s}; }
inline double dot(V3 a, V3 b) { return a.x * b.x + a.y * b.y + a.z * b.z; }
inline V3 cross(V3 a, V3 b) {
  return {a.y * b.z - a.z * b.y, a.z * b.x - a.x * b.z, a.x * b.y - a.y * b.x};
}
inline double norm(V3 a) { return std::sqrt(dot(a, a)); }

struct Q {
  double w, x, y, z;
};
inline Q qmul(const Q& a, const Q& b) {
  return {a.w * b.w - a.x * b.x - a.y * b.y - a.z * b.z,
          a.w * b.x + a.x * b.w + a.y * b.z - a.z * b.y,
          a.w * b.y - a.x * b.z + a.y * b.w + a.z * b.x,
          a.w * b.z + a.x * b.y - a.y * b.x + a.z * b.w};
}
inline Q qexp(double wx, double wy, double wz, double dt) {
  const double th = std::sqrt(wx * wx + wy * wy + wz * wz) * dt;
  if (th < 1e-12) return {1.0, 0.5 * wx * dt, 0.5 * wy * dt, 0.5 * wz * dt};
  const double s = std::sin(0.5 * th) / th * dt;
  return {std::cos(0.5 * th), wx * s, wy * s, wz * s};
}
// R(q) v  (same matrix as _qrot_mats)
inline V3 qrot(const Q& q, V3 v) {
  const double w = q.w, x = q.x, y = q.y, z = q.z;
  return {(1 - 2 * (y * y + z * z)) * v.x + 2 * (x * y - w * z) * v.y + 2 * (x * z + w * y) * v.z,
          2 * (x * y + w * z) * v.x + (1 - 2 * (x * x + z * z)) * v.y + 2 * (y * z - w * x) * v.z,
          2 * (x * z - w * y) * v.x + 2 * (y * z + w * x) * v.y + (1 - 2 * (x * x + y * y)) * v.z};
}
// R(q)^T v
inline V3 qrotT(const Q& q, V3 v) { return qrot({q.w, -q.x, -q.y, -q.z}, v); }

inline V3 row(const double R[3][3], int i) { return {R[i][0], R[i][1], R[i][2]}; }
// v_sensor = R_cs^T v_club
inline V3 clubToSensor(const double R[3][3], V3 c) {
  return {R[0][0] * c.x + R[1][0] * c.y + R[2][0] * c.z,
          R[0][1] * c.x + R[1][1] * c.y + R[2][1] * c.z,
          R[0][2] * c.x + R[1][2] * c.y + R[2][2] * c.z};
}

// Rotation matrix -> unit quaternion with w >= 0 (Shepherd's method, as _mat_quat).
Q matQuat(const double M[3][3]) {
  const double m00 = M[0][0], m11 = M[1][1], m22 = M[2][2];
  const double tr = m00 + m11 + m22;
  Q q;
  if (tr >= m00 && tr >= m11 && tr >= m22) {
    const double s = 2.0 * std::sqrt(1.0 + tr);
    q = {0.25 * s, (M[2][1] - M[1][2]) / s, (M[0][2] - M[2][0]) / s, (M[1][0] - M[0][1]) / s};
  } else if (m00 >= m11 && m00 >= m22) {
    const double s = 2.0 * std::sqrt(1.0 + m00 - m11 - m22);
    q = {(M[2][1] - M[1][2]) / s, 0.25 * s, (M[0][1] + M[1][0]) / s, (M[0][2] + M[2][0]) / s};
  } else if (m11 >= m22) {
    const double s = 2.0 * std::sqrt(1.0 + m11 - m00 - m22);
    q = {(M[0][2] - M[2][0]) / s, (M[0][1] + M[1][0]) / s, 0.25 * s, (M[1][2] + M[2][1]) / s};
  } else {
    const double s = 2.0 * std::sqrt(1.0 + m22 - m00 - m11);
    q = {(M[1][0] - M[0][1]) / s, (M[0][2] + M[2][0]) / s, (M[1][2] + M[2][1]) / s, 0.25 * s};
  }
  if (q.w < 0) q = {-q.w, -q.x, -q.y, -q.z};
  const double nq = std::sqrt(q.w * q.w + q.x * q.x + q.y * q.y + q.z * q.z);
  return {q.w / nq, q.x / nq, q.y / nq, q.z / nq};
}

// Largest eigenvector of a symmetric 3x3 matrix (cyclic Jacobi).
V3 principalAxis(double A[3][3]) {
  double V[3][3] = {{1, 0, 0}, {0, 1, 0}, {0, 0, 1}};
  for (int sweep = 0; sweep < 50; ++sweep) {
    const double off = A[0][1] * A[0][1] + A[0][2] * A[0][2] + A[1][2] * A[1][2];
    if (off < 1e-30) break;
    for (int p = 0; p < 2; ++p) {
      for (int q = p + 1; q < 3; ++q) {
        if (std::fabs(A[p][q]) < 1e-300) continue;
        const double theta = (A[q][q] - A[p][p]) / (2 * A[p][q]);
        const double t = (theta >= 0 ? 1.0 : -1.0) /
                         (std::fabs(theta) + std::sqrt(theta * theta + 1));
        const double c = 1 / std::sqrt(t * t + 1), s = t * c;
        for (int k = 0; k < 3; ++k) {  // A = J^T A J
          const double akp = A[k][p], akq = A[k][q];
          A[k][p] = c * akp - s * akq;
          A[k][q] = s * akp + c * akq;
        }
        for (int k = 0; k < 3; ++k) {
          const double apk = A[p][k], aqk = A[q][k];
          A[p][k] = c * apk - s * aqk;
          A[q][k] = s * apk + c * aqk;
        }
        for (int k = 0; k < 3; ++k) {
          const double vkp = V[k][p], vkq = V[k][q];
          V[k][p] = c * vkp - s * vkq;
          V[k][q] = s * vkp + c * vkq;
        }
      }
    }
  }
  int best = 0;
  for (int i = 1; i < 3; ++i)
    if (A[i][i] > A[best][best]) best = i;
  return {V[0][best], V[1][best], V[2][best]};
}

inline int sgn(double v) { return (v > 0) - (v < 0); }

size_t searchsorted(const double* t, size_t n, double v) {
  return static_cast<size_t>(std::lower_bound(t, t + n, v) - t);
}

// x^p for a small integer p >= 1 by multiplication: pow() on doubles is slow on the
// ESP32-S3 (no double FPU), and the onset fits call it ~10^6 times per swing.
inline double ipow(double x, int p) {
  double r = x;
  for (int i = 1; i < p; ++i) r *= x;
  return r;
}

// y(t) = c1 (t-t0)^p1 + c2 (t-t0)^p2, 1-D search over t0 (analysis.py _onset_fit)
double onsetResid(const double* t, const double* y, size_t m, int p1, int p2, double t0) {
  double s11 = 0, s12 = 0, s22 = 0, b1 = 0, b2 = 0;
  for (size_t i = 0; i < m; ++i) {
    const double x = t[i] - t0;
    const double a = ipow(x, p1), b = ipow(x, p2);
    s11 += a * a;
    s12 += a * b;
    s22 += b * b;
    b1 += a * y[i];
    b2 += b * y[i];
  }
  const double det = s11 * s22 - s12 * s12;
  if (!(std::fabs(det) > 0)) return std::numeric_limits<double>::infinity();
  const double c1 = (s22 * b1 - s12 * b2) / det;
  const double c2 = (s11 * b2 - s12 * b1) / det;
  if (!(c1 > 0)) return std::numeric_limits<double>::infinity();
  double r = 0;
  for (size_t i = 0; i < m; ++i) {
    const double x = t[i] - t0;
    const double e = c1 * ipow(x, p1) + c2 * ipow(x, p2) - y[i];
    r += e * e;
  }
  return r;
}

double onsetFit(const double* t, const double* y, size_t m, int p1, int p2, double lo, double hi) {
  double best_r = std::numeric_limits<double>::infinity(), best = lo;
  const double step = (hi - lo) / 240.0;
  for (int i = 0; i <= 240; ++i) {
    const double g = lo + i * step;
    const double r = onsetResid(t, y, m, p1, p2, g);
    if (r < best_r) best_r = r, best = g;
  }
  const double flo = best - step, fhi = best + step;
  double best_r2 = std::numeric_limits<double>::infinity(), best2 = flo;
  for (int i = 0; i <= 40; ++i) {
    const double g = flo + i * (fhi - flo) / 40.0;
    const double r = onsetResid(t, y, m, p1, p2, g);
    if (r < best_r2) best_r2 = r, best2 = g;
  }
  return best2;
}

}  // namespace

// ------------------------------------------------------------- config helpers
void Config::applyPuttDefaults() {
  putt_mode = true;
  min_backswing_deg = 3.0;
  min_down_peak_dps = 15.0;
  impact_jerk_g_per_ms = 0.6;
  if (impact_gyro_drop_dps_per_ms > 0) impact_gyro_drop_dps_per_ms = 3.0;
  hands_lever_m = 0.65;
}

void nominalMount(double roll_deg, double R[3][3]) {
  const double g = roll_deg * kDeg;
  const double xs[3] = {-std::sin(g), std::cos(g), 0};
  const double ys[3] = {0, 0, 1};
  const double zs[3] = {std::cos(g), std::sin(g), 0};
  for (int i = 0; i < 3; ++i) {
    R[i][0] = xs[i];
    R[i][1] = ys[i];
    R[i][2] = zs[i];
  }
}

bool calibratedMount(const double up1[3], const double up2[3], double R[3][3]) {
  V3 s{up1[0], up1[1], up1[2]};
  const double ns = norm(s);
  if (ns < 0.5 * kG) return false;
  s = s * (1.0 / ns);
  V3 nf{up2[0], up2[1], up2[2]};
  nf = nf - s * dot(nf, s);
  const double nn = norm(nf);
  if (nn < 0.5 * kG) return false;  // poses not ~perpendicular
  nf = nf * (1.0 / nn);
  const V3 y = cross(s, nf);
  const V3 rows[3] = {nf, y, s};
  for (int i = 0; i < 3; ++i) {
    R[i][0] = rows[i].x;
    R[i][1] = rows[i].y;
    R[i][2] = rows[i].z;
  }
  return true;
}

const char* confidenceName(Confidence c) {
  switch (c) {
    case Confidence::High: return "high";
    case Confidence::Medium: return "medium";
    default: return "low";
  }
}

// ------------------------------------------------------------- analyzer
Analyzer::Analyzer(size_t max_samples) { reserve(max_samples); }

void Analyzer::reserve(size_t n) {
  if (t_.size() >= n) return;
  t_.resize(n);
  w_.resize(3 * n);
  f_.resize(3 * n);
  gsat_.resize(n);
  gbad_.resize(n);
  asat_.resize(n);
  quiet_.resize(n);
  still_.resize(n);
  q_.resize(4 * n);
  wc_.resize(3 * n);
  rate_.resize(n);
  theta_.resize(n);
  roll_.resize(n);
  wperp_.resize(n);
  jerk_.resize(n);
  fitx_.resize(n);
  fity_.resize(n);
}

size_t Analyzer::analyze(const Input& in, const Config& cfg, Result* out, size_t max_out, long onset) {
  const size_t n = in.n;
  if (n < 10 || max_out == 0) return 0;
  reserve(n);
  const double fs = in.fs;
  const double g_lim = in.gyro_range_dps * in.gyro_lsb_per_dps;
  const double a_lim = in.acc_range_g * in.acc_lsb_per_g;
  bool any_gsat = false;
  for (size_t i = 0; i < n; ++i) {
    t_[i] = (in.k ? static_cast<double>(in.k[i]) : static_cast<double>(i)) / fs;
    const int16_t* s = in.samples + 6 * i;
    bool gs = false, as = false;
    for (int a = 0; a < 3; ++a) {
      w_[3 * i + a] = static_cast<real>(s[a] / in.gyro_lsb_per_dps * kDeg);
      f_[3 * i + a] = static_cast<real>(s[3 + a] / in.acc_lsb_per_g * kG);
      gs |= std::fabs(static_cast<double>(s[a])) >= g_lim * 0.999;
      as |= std::fabs(static_cast<double>(s[3 + a])) >= a_lim * 0.999;
    }
    gsat_[i] = gs;
    asat_[i] = as;
    gbad_[i] = gs;
    any_gsat |= gs;
  }

  // v0.2 cross-axis reconstruction of clipped gyro samples (SR-10)
  if (cfg.sat_reconstruct && any_gsat) {
    int shaft = 0;
    for (int j = 1; j < 3; ++j)
      if (std::fabs(cfg.R_cs[2][j]) > std::fabs(cfg.R_cs[2][shaft])) shaft = j;
    int ab[2], m = 0;
    for (int j = 0; j < 3; ++j)
      if (j != shaft) ab[m++] = j;
    // work on a copy: every pair reads the original (clipped) values
    std::vector<real>& wo = wc_;  // reuse as scratch (segment code overwrites it later)
    std::copy(w_.begin(), w_.begin() + 3 * n, wo.begin());
    auto sat = [&](size_t i, int ax) {
      return std::fabs(static_cast<double>(in.samples[6 * i + ax])) >= g_lim * 0.999;
    };
    for (size_t i = 0; i < n; ++i) gbad_[i] = 0;
    for (int pass = 0; pass < 2; ++pass) {
      const int ax = pass == 0 ? ab[0] : ab[1];
      const int other = pass == 0 ? ab[1] : ab[0];
      const double sg = pass == 0 ? 1.0 : -1.0;
      size_t i = 0;
      while (i < n) {
        if (!(sat(i, ax) && !sat(i, other))) {
          ++i;
          continue;
        }
        const size_t s = i;
        while (i < n && sat(i, ax) && !sat(i, other)) ++i;
        const size_t e = i;
        if (s == 0) {
          for (size_t k = s; k < e; ++k) gbad_[k] = 1;
          continue;
        }
        const double beta0 = std::atan2(wo[3 * (s - 1) + ax], wo[3 * (s - 1) + other]);
        double acc = 0;
        const double lim = std::fabs(static_cast<double>(wo[3 * s + ax]));
        for (size_t k = s; k < e; ++k) {
          acc += 0.5 * (wo[3 * k + shaft] + wo[3 * (k - 1) + shaft]) * (t_[k] - t_[k - 1]);
          const double ang = beta0 - sg * acc;
          const double rebuilt = wo[3 * k + other] * std::tan(ang);
          const bool good = std::fabs(std::cos(ang)) > 0.25 &&
                            sgn(rebuilt) == sgn(wo[3 * k + ax]) &&
                            std::fabs(rebuilt) >= lim * 0.98;
          if (good) w_[3 * k + ax] = static_cast<real>(rebuilt);
          else gbad_[k] = 1;
        }
      }
    }
    for (size_t i = 0; i < n; ++i) {
      int na = 0;
      for (int j = 0; j < 3; ++j) na += sat(i, j) && j != shaft;
      if (na == 2 || sat(i, shaft)) gbad_[i] = 1;
    }
  }

  // 1. stillness
  for (size_t i = 0; i < n; ++i) {
    const double wx = w_[3 * i], wy = w_[3 * i + 1], wz = w_[3 * i + 2];
    const double fx = f_[3 * i], fy = f_[3 * i + 1], fz = f_[3 * i + 2];
    const double wn = std::sqrt(wx * wx + wy * wy + wz * wz) / kDeg;
    const double fn = std::sqrt(fx * fx + fy * fy + fz * fz);
    quiet_[i] = wn < cfg.still_gyro_dps && std::fabs(fn - kG) < cfg.still_acc_dev_g * kG;
  }
  {
    const size_t win = std::max<size_t>(3, static_cast<size_t>(cfg.still_win_s * fs));
    const size_t half = win / 2;
    // still = every sample in the centred window [i-half, i+half] is quiet
    // (two-pointer running count of non-quiet samples)
    size_t bad = 0;
    size_t lo = 0, hi = 0;  // window [lo, hi)
    for (size_t i = 0; i < n; ++i) {
      const size_t wlo = i >= half ? i - half : 0;
      const size_t whi = std::min(n, i + half + 1);
      while (hi < whi) bad += !quiet_[hi++];
      while (lo < wlo) bad -= !quiet_[lo++];
      still_[i] = bad == 0;
    }
  }

  // still runs -> motion segments (each segment needs the next run's start)
  size_t n_out = 0;
  auto nextRun = [&](size_t from, size_t& rs, size_t& re) {
    size_t j = from;
    while (j < n && !still_[j]) ++j;
    if (j >= n) return false;
    rs = j;
    while (j < n && still_[j]) ++j;
    re = j;
    return true;
  };
  size_t s0, s1;
  bool have = nextRun(0, s0, s1);
  if (onset >= 0) {
    const size_t lim = static_cast<size_t>(onset) + static_cast<size_t>(0.15 * fs);
    bool found = false;
    size_t a0 = 0, a1 = 0;
    while (have && s1 <= lim) {
      if ((s1 - s0) / fs >= cfg.still_min_s) {
        found = true;
        a0 = s0;
        a1 = s1;
      }
      have = nextRun(s1, s0, s1);
    }
    if (found && n - a1 >= static_cast<size_t>(0.15 * fs)) {
      Result& r = out[n_out++];
      r = Result();
      segment(in, cfg, a0, a1, n, r);
    }
    return n_out;
  }
  while (have && n_out < max_out) {
    size_t ns0 = n, ns1 = n;
    const bool have_next = nextRun(s1, ns0, ns1);
    const size_t m_end = have_next ? ns0 : n;
    if ((s1 - s0) / fs >= cfg.still_min_s &&
        m_end - s1 >= static_cast<size_t>(0.15 * fs)) {
      Result& r = out[n_out++];
      r = Result();
      segment(in, cfg, s0, s1, m_end, r);
    }
    s0 = ns0;
    s1 = ns1;
    have = have_next;
  }
  return n_out;
}

bool Analyzer::segment(const Input& in, const Config& cfg, size_t s0, size_t s1, size_t m1,
                       Result& res) {
  const double fs = in.fs;
  const size_t N = in.n;
  // geometry (sensor frame)
  const V3 s_ax = row(cfg.R_cs, 2);
  const V3 n_face = row(cfg.R_cs, 0);
  const double gam = cfg.mount.roll_deg * kDeg;
  const V3 r_c{cfg.mount.radial_offset_m * std::cos(gam), cfg.mount.radial_offset_m * std::sin(gam),
               cfg.mount.along_shaft_from_hands_m};
  const double L = cfg.club.hands_to_head_m;
  const V3 r_head_s = clubToSensor(cfg.R_cs, V3{0, 0, -L} - r_c);
  const V3 r_hands_s = clubToSensor(cfg.R_cs, V3{0, 0, 0} - r_c);

  // address window: up to 1 s of still data ending 30 ms before the motion
  const size_t a1 = std::max(s0 + 3, s1 - std::min(s1, static_cast<size_t>(0.03 * fs)));
  const size_t a0 = std::max(s0, a1 - std::min(a1, static_cast<size_t>(1.0 * fs)));
  V3 b{0, 0, 0}, f0{0, 0, 0};
  for (size_t k = a0; k < a1; ++k) {
    b = b + V3{w_[3 * k], w_[3 * k + 1], w_[3 * k + 2]};
    f0 = f0 + V3{f_[3 * k], f_[3 * k + 1], f_[3 * k + 2]};
  }
  b = b * (1.0 / (a1 - a0));
  f0 = f0 * (1.0 / (a1 - a0));
  if (cfg.max_bias_dps > 0 && norm(b) / kDeg > cfg.max_bias_dps) {  // a moving address
    b = V3{0, 0, 0};
    res.bias_zero = true;
  }
  const V3 zA = f0 * (1.0 / norm(f0));
  const double still_s = (s1 - s0) / fs;
  res.bias_dps[0] = b.x / kDeg;
  res.bias_dps[1] = b.y / kDeg;
  res.bias_dps[2] = b.z / kDeg;

  // 2. attitude integration
  const size_t i0 = a1;
  const size_t i_end = std::min(N, m1 + static_cast<size_t>(0.2 * fs));
  const size_t n = i_end - i0;
  const double* tt = &t_[i0];
  res.frame_a0 = static_cast<int32_t>(a0);
  res.frame_a1 = static_cast<int32_t>(a1);
  res.frame_end = static_cast<int32_t>(i_end);
  for (size_t k = 0; k < n; ++k)
    for (int a = 0; a < 3; ++a)
      wc_[3 * k + a] = w_[3 * (i0 + k) + a] - static_cast<real>(a == 0 ? b.x : a == 1 ? b.y : b.z);
  auto WC = [&](size_t k) { return V3{wc_[3 * k], wc_[3 * k + 1], wc_[3 * k + 2]}; };
  auto FA = [&](size_t k) { return V3{f_[3 * (i0 + k)], f_[3 * (i0 + k) + 1], f_[3 * (i0 + k) + 2]}; };
  auto QQ = [&](size_t k) { return Q{q_[4 * k], q_[4 * k + 1], q_[4 * k + 2], q_[4 * k + 3]}; };
  Q qc{1, 0, 0, 0};
  q_[0] = 1; q_[1] = 0; q_[2] = 0; q_[3] = 0;
  for (size_t k = 1; k < n; ++k) {
    const double dt = tt[k] - tt[k - 1];
    const V3 wm = (WC(k) + WC(k - 1)) * 0.5;
    qc = qmul(qc, qexp(wm.x, wm.y, wm.z, dt));
    const double nq = std::sqrt(qc.w * qc.w + qc.x * qc.x + qc.y * qc.y + qc.z * qc.z);
    qc = {qc.w / nq, qc.x / nq, qc.y / nq, qc.z / nq};
    q_[4 * k] = static_cast<real>(qc.w);
    q_[4 * k + 1] = static_cast<real>(qc.x);
    q_[4 * k + 2] = static_cast<real>(qc.y);
    q_[4 * k + 3] = static_cast<real>(qc.z);
  }

  // 3. swing axis (PCA of the swing part of the rate, in the address frame)
  double C[3][3] = {{0, 0, 0}, {0, 0, 0}, {0, 0, 0}};
  for (size_t k = 0; k < n; ++k) {
    const Q qk = QQ(k);
    const V3 wck = WC(k);
    const double rr = dot(wck, s_ax);
    roll_[k] = static_cast<real>(rr);
    const V3 ws = qrot(qk, wck) - qrot(qk, s_ax) * rr;
    const double v[3] = {ws.x, ws.y, ws.z};
    for (int a = 0; a < 3; ++a)
      for (int c = 0; c < 3; ++c) C[a][c] += v[a] * v[c];
    wperp_[k] = static_cast<real>(norm(wck - s_ax * rr) / kDeg);
  }
  V3 kax = principalAxis(C);
  for (size_t k = 0; k < n; ++k) {
    const Q qk = QQ(k);
    const V3 wck = WC(k);
    const V3 ws = qrot(qk, wck) - qrot(qk, s_ax) * static_cast<double>(roll_[k]);
    rate_[k] = static_cast<real>(dot(ws, kax));
  }
  {
    bool flip;
    if (cfg.sign_from_peak) {
      // the fastest sample is in the downswing, which turns the negative way
      const size_t lim = std::min(n, m1 - i0);
      size_t ip = 0;
      for (size_t k = 1; k < lim; ++k)
        if (std::fabs(rate_[k]) > std::fabs(rate_[ip])) ip = k;
      flip = rate_[ip] > 0;
    } else {
      const size_t m = std::min(n, static_cast<size_t>(0.35 * fs));
      double area = 0;
      for (size_t k = 1; k < m; ++k) area += 0.5 * (rate_[k] + rate_[k - 1]) * (tt[k] - tt[k - 1]);
      flip = area < 0;
    }
    if (flip) {
      kax = kax * -1.0;
      for (size_t k = 0; k < n; ++k) rate_[k] = -rate_[k];
    }
  }
  {
    double th = 0;
    theta_[0] = 0;
    for (size_t k = 1; k < n; ++k) {
      th += 0.5 * (rate_[k] + rate_[k - 1]) * (tt[k] - tt[k - 1]);
      theta_[k] = static_cast<real>(th / kDeg);
    }
  }

  // 4. events
  const size_t lim_top = std::min(n, m1 - i0);
  size_t i_top = 0;
  for (size_t k = 1; k < lim_top; ++k)
    if (theta_[k] > theta_[i_top]) i_top = k;
  const double th_top = theta_[i_top];
  if (th_top < cfg.min_backswing_deg) {
    std::snprintf(res.reason, sizeof(res.reason), "backswing %.0f deg < %.0f", th_top,
                  cfg.min_backswing_deg);
    return false;
  }
  size_t i_ret = n;
  for (size_t k = i_top; k < n; ++k)
    if (theta_[k] <= 0) { i_ret = k; break; }
  if (i_ret == n) {
    std::snprintf(res.reason, sizeof(res.reason), "never returned through address");
    return false;
  }
  double mn = rate_[i_top];
  for (size_t k = i_top; k <= i_ret; ++k) mn = std::min<double>(mn, rate_[k]);
  const double pk_down = -mn / kDeg;
  if (pk_down < cfg.min_down_peak_dps) {
    std::snprintf(res.reason, sizeof(res.reason), "downswing peak %.0f dps < %.0f", pk_down,
                  cfg.min_down_peak_dps);
    return false;
  }

  // top = onset of the downswing (fit 2-15 % of the angle drop, extrapolate back)
  double t_top = std::numeric_limits<double>::quiet_NaN();
  {
    size_t lo = n, hi = n;
    for (size_t k = i_top; k <= i_ret; ++k) {
      const double drop = th_top - theta_[k];
      if (lo == n && drop > 0.02 * th_top) lo = k;
      if (hi == n && drop > 0.15 * th_top) { hi = k; break; }
    }
    if (lo < n && hi < n && hi - lo >= 5) {
      const size_t m = hi - lo + 1;
      for (size_t j = 0; j < m; ++j) {
        fitx_[j] = tt[lo + j];
        fity_[j] = th_top - theta_[lo + j];
      }
      t_top = onsetFit(fitx_.data(), fity_.data(), m, 2, 3, tt[i_top] - 0.15, tt[lo]);
    }
  }
  if (std::isnan(t_top)) {  // fallback: zero crossing of the rate
    t_top = tt[i_top];
    const size_t lo = std::max<size_t>(1, i_top >= 50 ? i_top - 50 : 0);
    const size_t hi = std::min(n - 1, i_top + 50);
    for (size_t k = lo; k < hi; ++k)
      if (rate_[k - 1] > 0 && 0 >= rate_[k]) {
        t_top = tt[k - 1] + (tt[k] - tt[k - 1]) * rate_[k - 1] / (rate_[k - 1] - rate_[k]);
        break;
      }
  }
  // takeaway: smooth start from rest, extrapolated back to the onset
  double t_start;
  {
    const double lo_frac = cfg.putt_mode ? 0.05 : 0.005;
    const double hi_frac = cfg.putt_mode ? 0.30 : 0.10;
    size_t hi_i = i_top;
    for (size_t k = 0; k <= i_top; ++k)
      if (theta_[k] > hi_frac * th_top) { hi_i = k; break; }
    size_t lo_i = 0;
    for (size_t k = 0; k <= hi_i; ++k)
      if (theta_[k] < lo_frac * th_top) lo_i = k + 1;
    if (hi_i + 1 < lo_i + 5) {
      t_start = tt[std::min(lo_i, n - 1)];
    } else {
      const size_t m = hi_i - lo_i + 1;
      for (size_t j = 0; j < m; ++j) {
        fitx_[j] = tt[lo_i + j];
        fity_[j] = theta_[lo_i + j];
      }
      const double span = tt[hi_i] - tt[lo_i];
      t_start = onsetFit(fitx_.data(), fity_.data(), m, 3, 4, tt[lo_i] - 3 * span, tt[lo_i]);
    }
  }
  // return through the address angle
  const double th_a = theta_[i_ret - 1], th_b = theta_[i_ret];
  const double t_ret = tt[i_ret - 1] + (tt[i_ret] - tt[i_ret - 1]) * th_a / (th_a - th_b + 1e-12);
  // impact: per-sample jump of the specific force (g per ms)
  jerk_[0] = 0;
  for (size_t k = 1; k < n; ++k)
    jerk_[k] = static_cast<real>(norm(FA(k) - FA(k - 1)) / kG / (1000.0 / fs));
  const size_t jlo = searchsorted(tt, n, t_ret - 0.040);
  const size_t jhi = std::min(n, searchsorted(tt, n, t_ret + 0.025));
  size_t i_imp = n;
  for (size_t k = jlo; k < jhi; ++k)
    if (jerk_[k] > cfg.impact_jerk_g_per_ms) { i_imp = k; break; }
  if (cfg.impact_gyro_drop_dps_per_ms > 0) {
    // v0.3: the ball strike makes the club's rotation drop sharply. Use the RAW gyro
    // magnitude (reconstructed samples can jump), within +-10 ms of the return.
    auto rawMag = [&](size_t k) {
      const int16_t* s = in.samples + 6 * (i0 + k);
      return std::sqrt(double(s[0]) * s[0] + double(s[1]) * s[1] + double(s[2]) * s[2]) /
             in.gyro_lsb_per_dps;
    };
    const size_t glo = std::max<size_t>(1, searchsorted(tt, n, t_ret - 0.010));
    const size_t ghi = std::min(n, searchsorted(tt, n, t_ret + 0.010));
    for (size_t k = glo; k < ghi; ++k) {
      const double dg = (rawMag(k) - rawMag(k - 1)) / (1000.0 / fs);
      if (dg < -cfg.impact_gyro_drop_dps_per_ms) {
        i_imp = std::min(i_imp, k);
        break;
      }
    }
  }
  const bool impact = i_imp < n;
  double t_imp;
  size_t i_pre;
  if (impact) {
    t_imp = tt[i_imp] - 0.5 / fs;
    i_pre = i_imp - 1;
  } else {
    t_imp = t_ret;
    i_pre = (t_ret - tt[i_ret - 1]) < 0.5 / fs ? i_ret - 1 : i_ret;
  }
  if (t_imp <= t_top || t_start >= t_top) {
    std::snprintf(res.reason, sizeof(res.reason), "event order");
    return false;
  }
  const double Tb = t_top - t_start, Td = t_imp - t_top;
  if (!(Tb > 0.25 && Tb < 3.0 && Td > 0.10 && Td < 1.0)) {
    std::snprintf(res.reason, sizeof(res.reason), "timing out of range (Tb=%.2f, Td=%.2f)", Tb, Td);
    return false;
  }
  const size_t i_fin = std::min(n - 1, m1 - i0);

  // 5. metrics
  const size_t ip = i_pre;
  const V3 wip = WC(ip);
  const Q qi = qmul(QQ(ip), qexp(wip.x, wip.y, wip.z, t_imp - tt[ip]));
  double twist = 2 * std::atan2(qi.x * s_ax.x + qi.y * s_ax.y + qi.z * s_ax.z, qi.w);
  constexpr double kPi = 3.14159265358979323846;
  twist = std::fmod(twist + kPi, 2 * kPi);
  if (twist < 0) twist += 2 * kPi;
  twist -= kPi;
  const V3 n0 = n_face - zA * dot(n_face, zA);
  V3 n1 = qrot(qi, n_face);
  n1 = n1 - zA * dot(n1, zA);
  const double face_h = std::atan2(dot(zA, cross(n0, n1)), dot(n0, n1));
  const double w_imp = wperp_[ip];
  const double v_omega = w_imp * kDeg * (cfg.club.hands_to_head_m + cfg.hands_lever_m);
  // rigid body: strapdown velocity of the sensor from address, then v_head = v_s + w x r
  V3 vA{0, 0, 0};
  V3 a_prev = qrot(QQ(0), FA(0)) - f0;
  for (size_t k = 1; k <= ip; ++k) {
    const V3 a_k = qrot(QQ(k), FA(k)) - f0;
    vA = vA + (a_k + a_prev) * (0.5 * (tt[k] - tt[k - 1]));
    a_prev = a_k;
  }
  const V3 v_s = qrotT(QQ(ip), vA);
  const V3 v_head = v_s + cross(wip, r_head_s);
  const V3 v_hands = v_s + cross(wip, r_hands_s);
  const double v_rigid = norm(v_head);

  const size_t sw0 = searchsorted(tt, n, t_start);
  size_t ng = 0, nb = 0, na = 0;
  for (size_t k = i0 + sw0; k <= i0 + ip; ++k) {
    ng += gsat_[k];
    nb += gbad_[k];
    na += asat_[k];
  }
  int gaps_in = 0;
  for (size_t g = 0; g < in.n_gaps; ++g)
    if (in.gaps[g].index >= static_cast<int32_t>(i0) && in.gaps[g].index < static_cast<int32_t>(i_end))
      ++gaps_in;
  const size_t ds = searchsorted(tt, n, t_top);
  size_t i_pk = ds;
  for (size_t k = ds; k <= ip; ++k)
    if (wperp_[k] > wperp_[i_pk]) i_pk = k;

  Confidence conf = Confidence::High;
  if (nb > 0 || gaps_in > 0) conf = Confidence::Low;
  else if (na > 0 && cfg.speed_rigid) conf = Confidence::Medium;
  if (still_s < 0.6 && conf == Confidence::High) conf = Confidence::Medium;

  res.ok = true;
  res.t_start = t_start;
  res.t_top = t_top;
  res.t_impact = t_imp;
  res.t_return = t_ret;
  res.t_finish = tt[i_fin];
  res.backswing_s = Tb;
  res.downswing_s = Td;
  res.tempo_ratio = Tb / Td;
  res.backswing_deg = th_top;
  res.head_speed_omega_mph = v_omega / kMph;
  res.head_speed_rigid_mph = v_rigid / kMph;
  res.head_speed_mph = cfg.speed_rigid ? res.head_speed_rigid_mph : res.head_speed_omega_mph;
  res.hand_speed_mps = norm(v_hands);
  res.club_rate_impact_dps = w_imp;
  res.club_rate_peak_dps = wperp_[i_pk];
  res.peak_before_impact_ms = (t_imp - tt[i_pk]) * 1000;
  res.roll_rate_impact_dps = roll_[ip] / kDeg;
  res.face_twist_open_deg = -twist / kDeg;
  res.face_angle_open_deg = -face_h / kDeg;
  res.shaft_angle_address_deg = std::asin(std::max(-1.0, std::min(1.0, dot(s_ax, zA)))) / kDeg;
  res.impact = impact;
  res.gyro_saturated_ms = ng / fs * 1000;
  res.gyro_unrecovered_ms = nb / fs * 1000;
  res.accel_saturated_ms = na / fs * 1000;
  res.gaps = gaps_in;
  res.still_s = still_s;
  res.confidence = conf;
  return true;
}

bool Analyzer::clubTrace(const Input& in, const Config& cfg, const Result& r, ClubTrace& out, double hz,
                         size_t max_points) const {
  out.n = 0;
  if (r.frame_a1 < 0 || r.frame_end <= r.frame_a1 || r.frame_a0 >= r.frame_a1 || max_points == 0) return false;
  max_points = std::min(max_points, ClubTrace::kMaxPoints);
  const size_t a0 = static_cast<size_t>(r.frame_a0), a1 = static_cast<size_t>(r.frame_a1);
  const size_t i_end = std::min(in.n, static_cast<size_t>(r.frame_end));
  // address: bias and "up", as in segment()
  V3 b{0, 0, 0}, f0{0, 0, 0};
  for (size_t k = a0; k < a1; ++k) {
    b = b + V3{w_[3 * k], w_[3 * k + 1], w_[3 * k + 2]};
    f0 = f0 + V3{f_[3 * k], f_[3 * k + 1], f_[3 * k + 2]};
  }
  b = b * (1.0 / (a1 - a0));
  f0 = f0 * (1.0 / (a1 - a0));
  if (r.bias_zero) b = V3{0, 0, 0};  // as the analysis chose
  const V3 zA = f0 * (1.0 / norm(f0));
  const V3 n_face = row(cfg.R_cs, 0);
  V3 xA = n_face - zA * dot(n_face, zA);
  xA = xA * (1.0 / norm(xA));
  const V3 yA = cross(zA, xA);
  const double W[3][3] = {{xA.x, xA.y, xA.z}, {yA.x, yA.y, yA.z}, {zA.x, zA.y, zA.z}};
  double C[3][3];  // club -> sensor = R_cs^T
  for (int i = 0; i < 3; ++i)
    for (int j = 0; j < 3; ++j) C[i][j] = cfg.R_cs[j][i];
  const Q qW = matQuat(W), qC = matQuat(C);

  auto K = [&](size_t i) -> int64_t { return in.k ? in.k[i] : static_cast<int64_t>(i); };
  int64_t step = std::max<int64_t>(1, static_cast<int64_t>(in.fs / hz + 0.5));
  const int64_t span = K(i_end - 1) - K(a1);
  while (span / step + 1 > static_cast<int64_t>(max_points)) step *= 2;
  const size_t n_pts = static_cast<size_t>(span / step + 1);

  const real bx = static_cast<real>(b.x), by = static_cast<real>(b.y), bz = static_cast<real>(b.z);
  auto WC = [&](size_t i) { return V3{w_[3 * i] - bx, w_[3 * i + 1] - by, w_[3 * i + 2] - bz}; };
  Q qc{1, 0, 0, 0};
  size_t i = a1;
  for (size_t j = 0; j < n_pts; ++j) {
    const int64_t kt = K(a1) + static_cast<int64_t>(j) * step;
    while (K(i) < kt) {
      ++i;
      const double dt = t_[i] - t_[i - 1];
      const V3 wm = (WC(i) + WC(i - 1)) * 0.5;
      qc = qmul(qc, qexp(wm.x, wm.y, wm.z, dt));
      const double nq = std::sqrt(qc.w * qc.w + qc.x * qc.x + qc.y * qc.y + qc.z * qc.z);
      qc = {qc.w / nq, qc.x / nq, qc.y / nq, qc.z / nq};
    }
    const Q qo = qmul(qmul(qW, qc), qC);
    const double c[4] = {qo.w, qo.x, qo.y, qo.z};
    for (int a = 0; a < 4; ++a)
      out.q[j][a] = static_cast<int16_t>(std::lround(std::max(-1.0, std::min(1.0, c[a])) * 32767.0));
  }
  out.n = n_pts;
  out.step = static_cast<int>(step);
  out.t0 = t_[a1];
  out.dt = step / in.fs;
  return true;
}

}  // namespace swing

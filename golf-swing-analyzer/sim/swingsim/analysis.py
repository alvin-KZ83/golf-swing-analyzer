"""Reference swing-analysis pipeline (the firmware ports this 1:1 to C++).

Input : the IMU recording (int16 counts + the sample rate the firmware believes)
        + configuration (club, mount, mode).
Output: a list of detected swings, each with metrics and quality flags.

Steps (design doc section 7.1):
  1. stillness -> address window -> gyro bias + gravity (starting attitude)
  2. quaternion integration of the bias-corrected gyro from address
  3. swing axis (main rotation axis, roll about the shaft removed) ->
     signed swing angle; roll angle about the shaft
  4. events: takeaway, top, impact (shock, or return to the address angle),
     finish
  5. metrics + quality flags
Only plain loops and small vector maths are used, so the C++ port is direct.
"""
from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np

from .config import ARM_LENGTH_M, G, MPH, Club, Mount
from .imu import ImuRecording

DEG = np.pi / 180.0


@dataclass
class AnalysisConfig:
    club: Club
    mount: Mount
    mode: str = "full"                 # "full" | "putt"
    still_gyro_dps: float = 8.0
    still_acc_dev_g: float = 0.08
    still_win_s: float = 0.20
    still_min_s: float = 0.40
    min_backswing_deg: float = 45.0     # putt: 3
    min_down_peak_dps: float = 300.0    # putt: 15
    impact_jerk_g_per_ms: float = 4.0   # putt: 0.6 (v0.3 design uses 2.0)
    impact_gyro_drop_dps_per_ms: float = 0.0  # v0.3: raw-gyro magnitude drop (0 = off); putt 3
    speed_method: str = "omega"         # "omega" | "rigid"
    hands_lever_m: float = 0.18         # omega method: extra lever for hand speed
    sat_reconstruct: bool = False       # v0.2: rebuild clipped gyro samples
    acc_reconstruct: bool = False       # v0.3: lever-arm transfer + fill clipped accel
    sign_from_peak: bool = False        # lifecycle (StickS3): swing direction from the fastest
                                        # sample (the downswing), not the first 0.35 s (a forward
                                        # press can turn those the wrong way)
    max_bias_dps: float = 0.0           # lifecycle (StickS3, lc-0.2): an address whose mean rate
                                        # exceeds this is moving, so its mean is not the gyro bias:
                                        # use zero (0 = off: the address mean is always the bias)

    @classmethod
    def for_mode(cls, club: Club, mount: Mount, **kw) -> "AnalysisConfig":
        kw = dict(kw)
        if kw.pop("club_lever", False):          # v0.3: per-club lever for the omega model
            kw["hands_lever_m"] = club.omega_lever_m
        if club.putter:                          # putting settings always win
            kw.update(mode="putt", min_backswing_deg=3.0, min_down_peak_dps=15.0,
                      impact_jerk_g_per_ms=0.6, hands_lever_m=ARM_LENGTH_M)
            if kw.get("impact_gyro_drop_dps_per_ms"):
                kw["impact_gyro_drop_dps_per_ms"] = 3.0
        return cls(club=club, mount=mount, **kw)


@dataclass
class SwingResult:
    ok: bool
    reason: str = ""
    events: dict = field(default_factory=dict)   # firmware time (s)
    metrics: dict = field(default_factory=dict)
    quality: dict = field(default_factory=dict)
    traces: dict = field(default_factory=dict)
    frame: dict = field(default_factory=dict)    # sample indices for club_trace(): address
                                                 # window a0..a1, integration end i_end; bias_zero:
                                         # the address moved, zero gyro bias was used


# ---------------------------------------------------------------- quaternions
def _qmul(a, b):
    aw, ax, ay, az = a
    bw, bx, by, bz = b
    return (aw * bw - ax * bx - ay * by - az * bz,
            aw * bx + ax * bw + ay * bz - az * by,
            aw * by - ax * bz + ay * bw + az * bx,
            aw * bz + ax * by - ay * bx + az * bw)


def _qexp(wx, wy, wz, dt):
    th = (wx * wx + wy * wy + wz * wz) ** 0.5 * dt
    if th < 1e-12:
        return (1.0, 0.5 * wx * dt, 0.5 * wy * dt, 0.5 * wz * dt)
    s = np.sin(0.5 * th) / th * dt
    return (np.cos(0.5 * th), wx * s, wy * s, wz * s)


def _qrot_mats(q: np.ndarray) -> np.ndarray:
    w, x, y, z = q.T
    return np.stack([
        np.stack([1 - 2 * (y * y + z * z), 2 * (x * y - w * z), 2 * (x * z + w * y)], -1),
        np.stack([2 * (x * y + w * z), 1 - 2 * (x * x + z * z), 2 * (y * z - w * x)], -1),
        np.stack([2 * (x * z - w * y), 2 * (y * z + w * x), 1 - 2 * (x * x + y * y)], -1),
    ], -2)


# ---------------------------------------------------------------- helpers
def _rolling_all(mask: np.ndarray, n: int) -> np.ndarray:
    """True where all samples in the centred window of n are True."""
    c = np.concatenate([[0], np.cumsum(~mask)])
    half = n // 2
    idx = np.arange(len(mask))
    lo = np.clip(idx - half, 0, len(mask))
    hi = np.clip(idx + half + 1, 0, len(mask))
    return (c[hi] - c[lo]) == 0


def _runs(mask: np.ndarray):
    """(start, end_exclusive) of True runs."""
    d = np.diff(np.concatenate([[0], mask.astype(int), [0]]))
    return list(zip(np.flatnonzero(d == 1), np.flatnonzero(d == -1)))


def _reconstruct_clipped(w: np.ndarray, sat: np.ndarray, t: np.ndarray,
                         shaft_axis: int = 1, min_cos: float = 0.25):
    """v0.2 cross-axis reconstruction of a clipped gyro axis.

    The swing rotation is perpendicular to the shaft. In the sensor frame its
    direction turns about the shaft axis at minus the measured roll rate (the
    roll axis does not saturate). Knowing the direction from the last clean
    sample and the clean perpendicular axis, we rebuild the clipped axis:
        beta(t) = beta0 - integral(w_roll dt),  w_clip = w_clean * tan(beta)
    Returns (w_fixed, n_fixed, n_unfixable).
    """
    y = w.copy()
    a, b = [i for i in range(3) if i != shaft_axis]      # the two perpendicular axes
    fixed = np.zeros(len(w), bool)
    unfix = np.zeros(len(w), bool)
    for ax, other in ((a, b), (b, a)):
        for s, e in _runs(sat[:, ax] & ~sat[:, other]):
            if s == 0:
                unfix[s:e] = True
                continue
            # beta measured from `other` toward `ax`
            beta0 = np.arctan2(w[s - 1, ax], w[s - 1, other])
            roll = w[s - 1:e, shaft_axis]
            dt = np.diff(t[s - 1:e])
            sgn = 1.0 if (ax, other) == (min(a, b), max(a, b)) else -1.0
            # right-hand rotation about the shaft maps `other` -> `ax` when sgn=+1
            ang = beta0 - sgn * np.cumsum(0.5 * (roll[1:] + roll[:-1]) * dt)
            c = np.cos(ang)
            ok = np.abs(c) > min_cos
            rebuilt = w[s:e, other] * np.tan(ang)
            lim = np.abs(w[s, ax])
            good = ok & (np.sign(rebuilt) == np.sign(w[s:e, ax])) & (np.abs(rebuilt) >= lim * 0.98)
            seg = y[s:e, ax]
            seg[good] = rebuilt[good]
            y[s:e, ax] = seg
            fixed[s:e] |= good
            unfix[s:e] |= ~good
    unfix |= sat[:, a] & sat[:, b]
    unfix |= sat[:, shaft_axis]
    return y, fixed, unfix


# ---------------------------------------------------------------- main
def _rates(rec: ImuRecording, cfg: AnalysisConfig):
    """Body rate (rad/s, clipped samples rebuilt if enabled), specific force and clip flags."""
    t = rec.t
    w = rec.gyro / rec.gyro_lsb_per_dps * DEG        # rad/s
    f = rec.acc / rec.acc_lsb_per_g * G              # m/s^2
    g_lim = rec.gyro_range_dps * rec.gyro_lsb_per_dps
    a_lim = rec.acc_range_g * rec.acc_lsb_per_g
    g_sat = np.any(np.abs(rec.gyro) >= g_lim * 0.999, axis=1)
    a_sat_ax = np.abs(rec.acc) >= a_lim * 0.999
    a_sat = np.any(a_sat_ax, axis=1)
    g_bad = g_sat                        # samples whose rate is unknown
    if cfg.sat_reconstruct and g_sat.any():
        sat_ax = np.abs(rec.gyro) >= g_lim * 0.999
        shaft_axis = int(np.argmax(np.abs(rec.R_cs_nominal.T @ np.array([0.0, 0.0, 1.0]))))
        w, _, g_bad = _reconstruct_clipped(w, sat_ax, t, shaft_axis)
    return t, w, f, g_sat, g_bad, a_sat, a_sat_ax


def _address_bias(w_addr: np.ndarray, cfg: AnalysisConfig) -> tuple[np.ndarray, bool]:
    """Gyro bias (rad/s) from the address window: its mean rate, unless that is larger than
    cfg.max_bias_dps (a moving address), then zero. Returns (bias, zeroed)."""
    b = w_addr.mean(axis=0)
    if cfg.max_bias_dps > 0 and np.linalg.norm(b) / DEG > cfg.max_bias_dps:
        return np.zeros(3), True
    return b, False


def analyze(rec: ImuRecording, cfg: AnalysisConfig, keep_traces: bool = False,
            onset_index: int | None = None) -> list[SwingResult]:
    """Every motion after a still address gives one result (ok, or the reason it was rejected).

    onset_index (lifecycle windows, StickS3): analyse only the motion that starts at this sample.
    Its address is the last still run that ends by onset + 0.15 s, and the motion runs to the
    end of the recording, so a pause at the top stays part of the swing.
    """
    fs = rec.fs
    t, w, f, g_sat, g_bad, a_sat, a_sat_ax = _rates(rec, cfg)

    # sensor-frame geometry from the nominal mount
    R_cs = rec.R_cs_nominal
    s_ax = R_cs.T @ np.array([0.0, 0.0, 1.0])             # shaft axis (toward butt)
    n_face = R_cs.T @ np.array([1.0, 0.0, 0.0])           # face normal at address
    gam = cfg.mount.roll_deg * DEG
    r_c = np.array([cfg.mount.radial_offset_m * np.cos(gam),
                    cfg.mount.radial_offset_m * np.sin(gam),
                    cfg.mount.along_shaft_from_hands_m])
    L_ = cfg.club.hands_to_head_m
    r_head_s = R_cs.T @ (np.array([0, 0, -L_]) - r_c)    # sensor -> head
    r_hands_s = R_cs.T @ (-r_c)                          # sensor -> hands

    # 1. stillness
    wn = np.linalg.norm(w, axis=1) / DEG
    fn = np.linalg.norm(f, axis=1)
    quiet = (wn < cfg.still_gyro_dps) & (np.abs(fn - G) < cfg.still_acc_dev_g * G)
    still = _rolling_all(quiet, max(3, int(cfg.still_win_s * fs)))
    runs = _runs(still)

    if onset_index is None:
        segs = [(s0, s1, runs[ri + 1][0] if ri + 1 < len(runs) else len(t))
                for ri, (s0, s1) in enumerate(runs) if (s1 - s0) / fs >= cfg.still_min_s]
    else:
        lim = onset_index + int(0.15 * fs)
        cand = [(s0, s1) for s0, s1 in runs if s1 <= lim and (s1 - s0) / fs >= cfg.still_min_s]
        segs = [(cand[-1][0], cand[-1][1], len(t))] if cand else []

    results: list[SwingResult] = []
    for s0, s1, m_end in segs:
        m_start = s1                                    # motion begins after the still run
        if m_end - m_start < int(0.15 * fs):
            continue
        res = _analyze_segment(rec, cfg, t, w, f, g_sat, g_bad, a_sat, s0, s1, m_start, m_end,
                               s_ax, n_face, r_head_s, r_hands_s, keep_traces,
                               a_sat_ax=a_sat_ax, a_lim_ms2=rec.acc_range_g * G,
                               r_head_from_hands_s=R_cs.T @ np.array([0, 0, -L_]))
        results.append(res)
    return results


def _hands_velocity_lever(tt, R, wc, fA, clip, f0, ip, r_hs, lim):
    """v0.3 rigid-body velocity of the hands point, robust to accelerometer clipping.

    The sensor's specific force f = a_hands + alpha x r + w x (w x r) - g, with
    r = hands -> sensor. The lever terms come from the gyro. Subtracting them
    leaves the hands' specific force h, which is smaller and smoother than f.
    Where an accelerometer axis is clipped:
      * h is interpolated in the address frame between fully clean samples;
      * unclipped axes keep their measured values;
      * a clipped axis must stay beyond the clip level, in its clipped sign.
    Returns the hands velocity at sample ip in sensor axes.
    """
    m = ip + 1
    t = tt[:m]
    w = wc[:m]
    f = fA[:m]
    Rm = R[:m]
    alpha = np.gradient(w, t, axis=0)
    lever = np.cross(alpha, r_hs) + np.cross(w, np.cross(w, r_hs))
    h_S = f - lever
    h_A = np.einsum("nij,nj->ni", Rm, h_S)
    clipped = clip[:m]
    full = ~clipped.any(axis=1)
    if clipped.any() and full.any():
        good = np.flatnonzero(full)
        bad = np.flatnonzero(~full)
        h_int = np.column_stack([np.interp(t[bad], t[good], h_A[good, j]) for j in range(3)])
        h_int_S = np.einsum("nji,nj->ni", Rm[bad], h_int)          # R^T h
        cl = clipped[bad]
        hS = np.where(cl, h_int_S, h_S[bad])
        f_rec = hS + lever[bad]
        sgn = np.sign(f[bad])
        f_cl = sgn * np.maximum(sgn * f_rec, lim)                   # beyond the clip level
        hS = np.where(cl, f_cl - lever[bad], hS)
        h_A[bad] = np.einsum("nij,nj->ni", Rm[bad], hS)
    a_A = h_A - f0
    vA = np.sum(0.5 * (a_A[1:] + a_A[:-1]) * np.diff(t)[:, None], axis=0)
    return Rm[ip].T @ vA


def _analyze_segment(rec, cfg, t, w, f, g_sat, g_bad, a_sat, s0, s1, m0, m1,
                     s_ax, n_face, r_head_s, r_hands_s, keep_traces,
                     a_sat_ax=None, a_lim_ms2=None, r_head_from_hands_s=None) -> SwingResult:
    fs = rec.fs
    # address window: up to 1 s of still data, ending 30 ms before the motion
    a1 = max(s0 + 3, s1 - int(0.03 * fs))
    a0 = max(s0, a1 - int(1.0 * fs))
    b, bias_zero = _address_bias(w[a0:a1], cfg)
    f0 = f[a0:a1].mean(axis=0)
    zA = f0 / np.linalg.norm(f0)                     # "up" in the address frame
    still_s = (s1 - s0) / fs

    # 2. integrate the attitude (current sensor -> address frame)
    i0 = a1
    i_end = min(len(t), m1 + int(0.2 * fs))
    n = i_end - i0
    q = np.empty((n, 4))
    qc = (1.0, 0.0, 0.0, 0.0)
    q[0] = qc
    wc = w[i0:i_end] - b
    tt = t[i0:i_end]
    for k in range(1, n):
        dt = tt[k] - tt[k - 1]
        wm = 0.5 * (wc[k] + wc[k - 1])
        qc = _qmul(qc, _qexp(wm[0], wm[1], wm[2], dt))
        nq = (qc[0] ** 2 + qc[1] ** 2 + qc[2] ** 2 + qc[3] ** 2) ** 0.5
        qc = (qc[0] / nq, qc[1] / nq, qc[2] / nq, qc[3] / nq)
        q[k] = qc
    R = _qrot_mats(q)
    wA = np.einsum("nij,nj->ni", R, wc)                      # body rate in the address frame
    roll_rate = wc @ s_ax
    sA = np.einsum("nij,j->ni", R, s_ax)
    w_swing = wA - roll_rate[:, None] * sA

    # 3. swing axis by PCA; sign = positive during the backswing
    C = w_swing.T @ w_swing
    evals, evecs = np.linalg.eigh(C)
    k_ax = evecs[:, -1]
    rate = w_swing @ k_ax
    first = slice(0, min(n, int(0.35 * fs)))
    if cfg.sign_from_peak:
        flip = rate[int(np.argmax(np.abs(rate[: min(n, m1 - i0)])))] > 0
    else:
        flip = np.trapezoid(rate[first], tt[first]) < 0
    if flip:
        k_ax, rate = -k_ax, -rate
    theta = np.concatenate([[0], np.cumsum(0.5 * (rate[1:] + rate[:-1]) * np.diff(tt))]) / DEG
    w_perp = np.linalg.norm(wc - np.outer(roll_rate, s_ax), axis=1) / DEG

    res = SwingResult(ok=False)
    res.frame = dict(a0=int(a0), a1=int(a1), i_end=int(i_end), bias_zero=bool(bias_zero))
    # 4. events
    i_top = int(np.argmax(theta[: m1 - i0]))
    th_top = float(theta[i_top])
    if th_top < cfg.min_backswing_deg:
        res.reason = f"backswing {th_top:.0f} deg < {cfg.min_backswing_deg:.0f}"
        return res
    after = np.flatnonzero(theta[i_top:] <= 0.0)
    if len(after) == 0:
        res.reason = "never returned through address"
        return res
    i_ret = i_top + int(after[0])
    pk_down = float(-rate[i_top:i_ret + 1].min() / DEG)
    if pk_down < cfg.min_down_peak_dps:
        res.reason = f"downswing peak {pk_down:.0f} dps < {cfg.min_down_peak_dps:.0f}"
        return res
    # sub-sample top: zero crossing of the rate
    t_top = _top_from_downswing(tt, theta, i_top, i_ret)
    if t_top is None:
        t_top = _zero_cross(tt, rate, i_top)
    # takeaway: smooth start from rest, extrapolated back to the onset
    if cfg.mode == "putt":
        # hand tremor is large compared with the first degree of a 12-deg stroke,
        # so fit further into the stroke (window chosen by simulator sweep)
        t_start = _takeaway(tt, theta, i_top, 0.05, 0.30)
    else:
        t_start = _takeaway(tt, theta, i_top)
    # return through the address angle (interpolated)
    th_a, th_b = theta[i_ret - 1], theta[i_ret]
    t_ret = tt[i_ret - 1] + (tt[i_ret] - tt[i_ret - 1]) * th_a / (th_a - th_b + 1e-12)
    # impact by the shock: per-sample jump of the specific force (g per ms)
    fA = f[i0:i_end]
    jerk = np.r_[0, np.linalg.norm(np.diff(fA, axis=0), axis=1)] / G / (1000 / fs)
    lo = max(0, int(np.searchsorted(tt, t_ret - 0.040)))
    hi = min(n, int(np.searchsorted(tt, t_ret + 0.025)))
    cand = np.flatnonzero(jerk[lo:hi] > cfg.impact_jerk_g_per_ms)
    i_cands = [lo + int(cand[0])] if len(cand) else []
    if cfg.impact_gyro_drop_dps_per_ms > 0:
        # v0.3: the ball strike makes the club's rotation drop sharply. Use the RAW
        # gyro magnitude (reconstructed samples can jump), within +-10 ms of t_ret.
        gr = np.linalg.norm(rec.gyro[i0:i_end].astype(float), axis=1) / rec.gyro_lsb_per_dps
        dg = np.r_[0, np.diff(gr)] / (1000 / fs)
        glo = max(1, int(np.searchsorted(tt, t_ret - 0.010)))
        ghi = min(n, int(np.searchsorted(tt, t_ret + 0.010)))
        gc = np.flatnonzero(dg[glo:ghi] < -cfg.impact_gyro_drop_dps_per_ms)
        if len(gc):
            i_cands.append(glo + int(gc[0]))
    impact_detected = len(i_cands) > 0
    if impact_detected:
        i_imp = min(i_cands)
        t_imp = tt[i_imp] - 0.5 / fs
        i_pre = i_imp - 1
    else:
        t_imp = t_ret
        i_pre = i_ret - 1 if (t_ret - tt[i_ret - 1]) < 0.5 / fs else i_ret
    if t_imp <= t_top or t_start >= t_top:
        res.reason = "event order"
        return res
    Tb, Td = t_top - t_start, t_imp - t_top
    if not (0.25 < Tb < 3.0 and 0.10 < Td < 1.0):
        res.reason = f"timing out of range (Tb={Tb:.2f}, Td={Td:.2f})"
        return res

    # finish: first quiet moment after impact
    i_fin = min(n - 1, (m1 - i0))

    # 5. metrics
    ip = i_pre
    # attitude at the impact instant: propagate the last clean sample forward to t_imp.
    # (At a 1000-3000 dps closure rate, a 0.6 ms sample step is 0.6-1.9 deg of face.)
    dt_i = float(t_imp - tt[ip])
    qi = np.array(_qmul(tuple(q[ip]), _qexp(wc[ip][0], wc[ip][1], wc[ip][2], dt_i)))
    Ri = _qrot_mats(qi[None])[0]
    twist = 2 * np.arctan2(qi[1:] @ s_ax, qi[0])
    twist = (twist + np.pi) % (2 * np.pi) - np.pi
    n0 = n_face - (n_face @ zA) * zA
    n1 = Ri @ n_face
    n1 = n1 - (n1 @ zA) * zA
    face_h = np.arctan2(zA @ np.cross(n0, n1), n0 @ n1)
    # speed
    w_imp = w_perp[ip]
    v_omega = w_imp * DEG * (cfg.club.hands_to_head_m + cfg.hands_lever_m)
    # rigid-body speed: strapdown velocity of the sensor, then v_head = v_s + w x r
    aA = np.einsum("nij,nj->ni", R[: ip + 1], fA[: ip + 1]) - f0
    vA = np.concatenate([np.zeros((1, 3)),
                         np.cumsum(0.5 * (aA[1:] + aA[:-1]) * np.diff(tt[: ip + 1])[:, None],
                                   axis=0)])
    v_s = R[ip].T @ vA[ip]
    v_head = v_s + np.cross(wc[ip], r_head_s)
    v_hands = v_s + np.cross(wc[ip], r_hands_s)
    if cfg.acc_reconstruct:
        v_hands = _hands_velocity_lever(tt, R, wc, fA, a_sat_ax[i0:i_end], f0, ip,
                                        -r_hands_s, a_lim_ms2)
        v_head = v_hands + np.cross(wc[ip], r_head_from_hands_s)
    v_rigid = np.linalg.norm(v_head)
    head = v_omega if cfg.speed_method == "omega" else v_rigid

    sw0 = int(np.searchsorted(tt, t_start))
    gsat_ms = float(g_sat[i0 + sw0: i0 + ip + 1].sum() / fs * 1000)
    gbad_ms = float(g_bad[i0 + sw0: i0 + ip + 1].sum() / fs * 1000)
    asat_ms = float(a_sat[i0 + sw0: i0 + ip + 1].sum() / fs * 1000)
    gaps_in = [g for g in rec.gaps if i0 <= g[0] < i_end]
    ds = slice(int(np.searchsorted(tt, t_top)), ip + 1)
    i_pk = ds.start + int(np.argmax(w_perp[ds]))
    conf = "high"
    if gbad_ms > 0 or gaps_in:
        conf = "low"
    elif asat_ms > 0 and cfg.speed_method == "rigid":
        conf = "medium"
    if still_s < 0.6:
        conf = "medium" if conf == "high" else conf

    res.ok = True
    res.events = dict(t_start=t_start, t_top=t_top, t_impact=t_imp, t_return=t_ret,
                      t_finish=float(tt[i_fin]))
    res.metrics = dict(
        backswing_s=Tb, downswing_s=Td, tempo_ratio=Tb / Td,
        backswing_deg=th_top,
        head_speed_mph=head / MPH, head_speed_omega_mph=v_omega / MPH,
        head_speed_rigid_mph=v_rigid / MPH,
        hand_speed_mps=float(np.linalg.norm(v_hands)),
        club_rate_impact_dps=float(w_imp), club_rate_peak_dps=float(w_perp[i_pk]),
        peak_before_impact_ms=float((t_imp - tt[i_pk]) * 1000),
        roll_rate_impact_dps=float(roll_rate[ip] / DEG),
        face_twist_open_deg=float(-twist / DEG),
        face_angle_open_deg=float(-face_h / DEG),
        shaft_angle_address_deg=float(np.degrees(np.arcsin(np.clip(s_ax @ zA, -1, 1)))),
        impact=bool(impact_detected),
    )
    res.quality = dict(gyro_saturated_ms=gsat_ms, gyro_unrecovered_ms=gbad_ms,
                       accel_saturated_ms=asat_ms,
                       gaps=len(gaps_in), still_s=still_s, confidence=conf,
                       bias_dps=(b / DEG).tolist())
    if keep_traces:
        res.traces = dict(t=tt, theta=theta, rate=rate / DEG, roll=roll_rate / DEG,
                          w_perp=w_perp, jerk=jerk, gyro=w[i0:i_end] / DEG,
                          acc=fA / G, g_sat=g_sat[i0:i_end], a_sat=a_sat[i0:i_end])
    return res


def _zero_cross(tt, rate, i_top):
    """Fallback top of the backswing: zero crossing of the swing rate.
    (Sensitive to tremor near a slow top; the primary method is
    _top_from_downswing.)"""
    lo, hi = max(1, i_top - 50), min(len(rate) - 1, i_top + 50)
    for k in range(lo, hi):
        if rate[k - 1] > 0 >= rate[k]:
            return tt[k - 1] + (tt[k] - tt[k - 1]) * rate[k - 1] / (rate[k - 1] - rate[k])
    return tt[i_top]


def _onset_fit(t, y, powers, t0_lo, t0_hi):
    """Find the onset t0 of a motion that starts from rest:
    y(t) = sum_k c_k (t - t0)^p_k, fitted by a 1-D search over t0 with
    linear least squares for c_k. Returns the best t0."""
    def resid(t0):
        x = t - t0
        A = np.column_stack([x**p for p in powers])
        coef, *_ = np.linalg.lstsq(A, y, rcond=None)
        return float(np.sum((A @ coef - y) ** 2)) if coef[0] > 0 else np.inf

    grid = np.linspace(t0_lo, t0_hi, 241)
    r = [resid(g) for g in grid]
    k = int(np.argmin(r))
    step = grid[1] - grid[0]
    fine = np.linspace(grid[k] - step, grid[k] + step, 41)
    r2 = [resid(g) for g in fine]
    return float(fine[int(np.argmin(r2))])


def _takeaway(tt, theta, i_top, lo_frac=0.005, hi_frac=0.10):
    """Takeaway onset, fitted as theta = A x^3 + B x^4 (smooth start from rest)
    on the first lo_frac..hi_frac of the backswing angle (scaled, so it works
    for a 12 deg putt as well as a 250 deg drive)."""
    th_top = theta[i_top]
    up = theta[: i_top + 1]
    hi = np.flatnonzero(up > hi_frac * th_top)
    hi_i = int(hi[0]) if len(hi) else i_top
    below = np.flatnonzero(up[: hi_i + 1] < lo_frac * th_top)
    lo_i = int(below[-1]) + 1 if len(below) else 0
    idx = np.arange(lo_i, hi_i + 1)
    if len(idx) < 5:
        return float(tt[lo_i])
    span = tt[hi_i] - tt[lo_i]
    return _onset_fit(tt[idx], theta[idx], (3, 4), tt[lo_i] - 3 * span, tt[lo_i])


def _top_from_downswing(tt, theta, i_top, i_ret, lo_frac=0.02, hi_frac=0.15):
    """Top of the backswing = onset of the downswing.

    The backswing comes to rest slowly (rate ~ (t_top - t)^2), so its zero
    crossing is smeared by tremor and noise. The downswing starts sharply, so
    we fit its first 2-15 % of angle drop as A x^2 + B x^3 and extrapolate
    back to its start.
    """
    th_top = theta[i_top]
    drop = th_top - theta[i_top: i_ret + 1]
    lo = np.flatnonzero(drop > lo_frac * th_top)
    hi = np.flatnonzero(drop > hi_frac * th_top)
    if len(lo) == 0 or len(hi) == 0 or hi[0] - lo[0] < 5:
        return None
    idx = i_top + np.arange(lo[0], hi[0] + 1)
    t_first = tt[idx[0]]
    return _onset_fit(tt[idx], th_top - theta[idx], (2, 3), tt[i_top] - 0.15, t_first)


# ---------------------------------------------------------------- club trace (3D view)
TRACE_HZ = 200.0       # points per second
TRACE_MAX = 800        # longer motions get a coarser step (doubled until they fit)


def _mat_quat(M: np.ndarray):
    """Rotation matrix -> unit quaternion (w, x, y, z) with w >= 0 (Shepherd's method)."""
    m00, m11, m22 = float(M[0, 0]), float(M[1, 1]), float(M[2, 2])
    tr = m00 + m11 + m22
    if tr >= m00 and tr >= m11 and tr >= m22:
        s = 2.0 * (1.0 + tr) ** 0.5
        q = (0.25 * s, (M[2, 1] - M[1, 2]) / s, (M[0, 2] - M[2, 0]) / s, (M[1, 0] - M[0, 1]) / s)
    elif m00 >= m11 and m00 >= m22:
        s = 2.0 * (1.0 + m00 - m11 - m22) ** 0.5
        q = ((M[2, 1] - M[1, 2]) / s, 0.25 * s, (M[0, 1] + M[1, 0]) / s, (M[0, 2] + M[2, 0]) / s)
    elif m11 >= m22:
        s = 2.0 * (1.0 + m11 - m00 - m22) ** 0.5
        q = ((M[0, 2] - M[2, 0]) / s, (M[0, 1] + M[1, 0]) / s, 0.25 * s, (M[1, 2] + M[2, 1]) / s)
    else:
        s = 2.0 * (1.0 + m22 - m00 - m11) ** 0.5
        q = ((M[1, 0] - M[0, 1]) / s, (M[0, 2] + M[2, 0]) / s, (M[1, 2] + M[2, 1]) / s, 0.25 * s)
    q = tuple(float(c) for c in q)
    if q[0] < 0:
        q = tuple(-c for c in q)
    nq = (q[0] ** 2 + q[1] ** 2 + q[2] ** 2 + q[3] ** 2) ** 0.5
    return tuple(c / nq for c in q)


def club_trace(rec: ImuRecording, cfg: AnalysisConfig, res: SwingResult,
               hz: float = TRACE_HZ, max_points: int = TRACE_MAX) -> dict | None:
    """Club orientation from the address to the end of an analysed motion (docs/09 step F).

    Orientation only: the hands are not tracked, so a view built from it turns the club about
    fixed hands (brief §9.3 tier 2). World frame: Z = up (gravity at address), X = toward the
    target (the face normal at address, made horizontal), Y = Z x X.
    Points are on a grid of `step` samples from the address (k[a1] + j * step); a grid point
    lost in a FIFO gap takes the first sample after it.
    Returns dict(t0, dt, step, idx (sample indices), q (n, 4) club -> world), or None.
    """
    fr = res.frame
    if not fr:
        return None
    a0, a1, i_end = fr["a0"], fr["a1"], fr["i_end"]
    t, w, f, *_ = _rates(rec, cfg)
    b = np.zeros(3) if fr.get("bias_zero") else w[a0:a1].mean(axis=0)   # as the analysis chose
    f0 = f[a0:a1].mean(axis=0)
    zA = f0 / np.linalg.norm(f0)
    R_cs = rec.R_cs_nominal
    n_face = R_cs.T @ np.array([1.0, 0.0, 0.0])
    xA = n_face - (n_face @ zA) * zA
    xA = xA / np.linalg.norm(xA)
    yA = np.cross(zA, xA)
    qW = _mat_quat(np.array([xA, yA, zA]))        # address sensor frame -> world
    qC = _mat_quat(R_cs.T)                          # club frame -> sensor frame

    k = rec.k
    step = max(1, int(rec.fs / hz + 0.5))
    span = int(k[i_end - 1] - k[a1])
    while span // step + 1 > max_points:
        step *= 2
    n_pts = span // step + 1
    picks = np.empty(n_pts, dtype=int)
    i = a1
    for j in range(n_pts):
        kt = k[a1] + j * step
        while k[i] < kt:
            i += 1
        picks[j] = i

    q_out = np.empty((n_pts, 4))
    wc = w[a1:picks[-1] + 1] - b
    tt = t[a1:picks[-1] + 1]
    qc = (1.0, 0.0, 0.0, 0.0)
    j = 0
    for kk in range(len(tt)):
        if kk > 0:
            dt = tt[kk] - tt[kk - 1]
            wm = 0.5 * (wc[kk] + wc[kk - 1])
            qc = _qmul(qc, _qexp(wm[0], wm[1], wm[2], dt))
            nq = (qc[0] ** 2 + qc[1] ** 2 + qc[2] ** 2 + qc[3] ** 2) ** 0.5
            qc = (qc[0] / nq, qc[1] / nq, qc[2] / nq, qc[3] / nq)
        while j < n_pts and picks[j] == a1 + kk:
            q_out[j] = _qmul(_qmul(qW, qc), qC)
            j += 1
    return dict(t0=float(t[a1]), dt=step / rec.fs, step=step, idx=picks, q=q_out)


def trace_bytes(q: np.ndarray) -> bytes:
    """Trace quaternions as the stick sends them: int16 little endian, w x y z, scale 32767."""
    return np.clip(np.round(np.asarray(q) * 32767.0), -32767, 32767).astype("<i2").tobytes()


def trace_message(swing_id: int, tr: dict) -> dict:
    """The {"t":"trace"} message (docs/03 §5.2): base64 of trace_bytes()."""
    import base64
    return dict(t="trace", id=int(swing_id), t0=round(tr["t0"], 4), dt=round(tr["dt"], 6),
                n=len(tr["q"]), q=base64.b64encode(trace_bytes(tr["q"])).decode("ascii"))

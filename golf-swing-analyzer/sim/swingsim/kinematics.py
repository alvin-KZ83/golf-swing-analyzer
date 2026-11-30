"""Physics-based golf swing kinematics -> ground truth for the sensor model.

Model (first-order, after the classic double-pendulum golf model [S14]):
  * The swing happens in an inclined plane that contains the target line.
  * Link 1 = lead arm (hub -> hands, ARM_LENGTH_M); link 2 = club
    (hands -> head).
  * The club also rolls about its own shaft axis (forearm rotation). This
    roll is what opens and closes the clubface.
  * The hub shifts toward the target during the downswing.
  * Hand tremor = small band-limited rotations about all three axes.
  * Impact = a speed drop from momentum transfer to the ball, plus a
    shock/vibration transient at the grip ([A]: amplitudes still to be
    measured).

World frame W:  x = toward the target, z = up, y = toward the golfer
                (right-handed golfer standing on +y, facing -y).
Club frame C:   x = face normal (toward the target at a square address),
                z = shaft axis pointing from the head toward the butt end,
                y = z cross x.
"""
from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np
from scipy.integrate import cumulative_trapezoid
from scipy.interpolate import PchipInterpolator
from scipy.optimize import brentq
from scipy.signal import butter, sosfiltfilt

from .config import ARM_LENGTH_M, BALL_MASS_KG, CLUBS, G, MPH, Club, Mount, Swing

FS_TRUTH = 20_000.0  # Hz, "continuous" time grid
DEG = np.pi / 180.0


# --------------------------------------------------------------------------
# helpers
# --------------------------------------------------------------------------
def _mj(x):
    """Minimum-jerk position profile 0->1 (zero vel/acc at both ends)."""
    x = np.clip(x, 0.0, 1.0)
    return x**3 * (10 - 15 * x + 6 * x**2)


def _mjd(x):
    """Derivative of _mj with respect to x."""
    x = np.clip(x, 0.0, 1.0)
    return 30 * x**2 * (1 - x) ** 2


def rot_axis(axis: np.ndarray, ang: np.ndarray) -> np.ndarray:
    """Rodrigues: rotation matrices (N,3,3) about a fixed unit axis."""
    ang = np.atleast_1d(ang)
    k = axis / np.linalg.norm(axis)
    K = np.array([[0, -k[2], k[1]], [k[2], 0, -k[0]], [-k[1], k[0], 0]])
    c, s = np.cos(ang)[:, None, None], np.sin(ang)[:, None, None]
    return np.eye(3)[None] * c + s * K[None] + (1 - c) * np.outer(k, k)[None]


def rot_vec(v: np.ndarray) -> np.ndarray:
    """Rotation matrices (N,3,3) from rotation vectors (N,3)."""
    v = np.atleast_2d(v)
    th = np.linalg.norm(v, axis=1)
    out = np.repeat(np.eye(3)[None], len(v), axis=0)
    nz = th > 1e-12
    k = np.zeros_like(v)
    k[nz] = v[nz] / th[nz, None]
    K = np.zeros((len(v), 3, 3))
    K[:, 0, 1], K[:, 0, 2] = -k[:, 2], k[:, 1]
    K[:, 1, 0], K[:, 1, 2] = k[:, 2], -k[:, 0]
    K[:, 2, 0], K[:, 2, 1] = -k[:, 1], k[:, 0]
    c, s = np.cos(th)[:, None, None], np.sin(th)[:, None, None]
    kk = k[:, :, None] * k[:, None, :]
    out = np.eye(3)[None] * c + s * K + (1 - c) * kk
    return out


def _band_noise(n, rms, rng, lo=1.5, hi=9.0):
    """Band-limited noise (n,3) with a given rms (hand tremor)."""
    sos = butter(2, [lo, hi], btype="band", fs=FS_TRUTH, output="sos")
    w = sosfiltfilt(sos, rng.standard_normal((n, 3)), axis=0)
    w *= rms / (w.std(axis=0, keepdims=True) + 1e-12)
    return w


# --------------------------------------------------------------------------
# truth container
# --------------------------------------------------------------------------
@dataclass
class Truth:
    t: np.ndarray                  # (N,) s
    R_wc: np.ndarray               # (N,3,3) club -> world
    w_c: np.ndarray                # (N,3) rad/s, club frame (rigid motion)
    f_c: np.ndarray                # (N,3) m/s^2 specific force at the sensor, club frame
    shock_acc_c: np.ndarray        # (N,3) m/s^2 impact transient (additive)
    shock_gyro_c: np.ndarray       # (N,3) rad/s impact transient (additive)
    events: dict = field(default_factory=dict)
    metrics: dict = field(default_factory=dict)
    traces: dict = field(default_factory=dict)  # for plots
    is_swing: bool = True
    kind: str = "swing"


# --------------------------------------------------------------------------
# assembly: rates -> orientation, positions, specific force
# --------------------------------------------------------------------------
def _plane_basis(plane_deg: float):
    psi = plane_deg * DEG
    e1 = np.array([1.0, 0.0, 0.0])                      # target line
    e2 = np.array([0.0, np.cos(psi), np.sin(psi)])      # up the plane, toward golfer
    e3 = np.cross(e1, e2)
    return e1, e2, e3


def _assemble(t, thc, thc_rate, tha, phi, phi_rate, hub_x, club: Club, mount: Mount,
              tremor_dps, rng, misc=None) -> Truth:
    n = len(t)
    dt = 1.0 / FS_TRUTH
    e1, e2, e3 = _plane_basis(club.plane_deg)
    k_axis = -e3                                          # backswing rotation axis
    R0 = np.column_stack([e1, -e3, e2])                   # club frame at address

    # tremor: small extra rotation eps (body frame) with derivative w_trem
    w_trem = _band_noise(n, tremor_dps * DEG, rng) if tremor_dps > 0 else np.zeros((n, 3))
    eps = cumulative_trapezoid(w_trem, dx=dt, axis=0, initial=0)
    eps -= eps.mean(axis=0)

    Rk = rot_axis(k_axis, thc)
    Rz = rot_axis(np.array([0, 0, 1.0]), phi)
    Re = rot_vec(eps)
    R_wc = Rk @ R0[None] @ Rz @ Re

    # body angular velocity: planar part rotated by the tremor, plus the tremor rate
    w_plane = np.column_stack([thc_rate * np.sin(phi), thc_rate * np.cos(phi), phi_rate])
    w_c = np.einsum("nji,nj->ni", Re, w_plane) + w_trem

    # positions
    L_ = club.hands_to_head_m
    Ra = 0.0 if club.putter else ARM_LENGTH_M
    hub0 = (ARM_LENGTH_M + L_) * e2
    hub = hub0[None] + hub_x[:, None] * e1[None]
    u = lambda th: -np.sin(th)[:, None] * e1[None] - np.cos(th)[:, None] * e2[None]
    if club.putter:
        # shoulder pendulum: arm and club move as one rigid unit
        hands = hub + ARM_LENGTH_M * u(thc)
    else:
        hands = hub + Ra * u(tha)
    g_axis = mount.roll_deg * DEG
    r_c = np.array([mount.radial_offset_m * np.cos(g_axis),
                    mount.radial_offset_m * np.sin(g_axis),
                    mount.along_shaft_from_hands_m])
    p_sensor = hands + np.einsum("nij,j->ni", R_wc, r_c)
    p_head = hands + np.einsum("nij,j->ni", R_wc, np.array([0, 0, -L_]))

    v_sensor = np.gradient(p_sensor, dt, axis=0)
    a_sensor = np.gradient(v_sensor, dt, axis=0)
    v_head = np.gradient(p_head, dt, axis=0)
    v_hands = np.gradient(hands, dt, axis=0)
    g_w = np.array([0, 0, -G])
    f_c = np.einsum("nji,nj->ni", R_wc, a_sensor - g_w[None])

    tr = Truth(t=t, R_wc=R_wc, w_c=w_c, f_c=f_c,
               shock_acc_c=np.zeros((n, 3)), shock_gyro_c=np.zeros((n, 3)))
    tr.traces = dict(thc_deg=thc / DEG, tha_deg=tha / DEG, phi_deg=phi / DEG,
                     v_head=np.linalg.norm(v_head, axis=1),
                     v_hands=np.linalg.norm(v_hands, axis=1),
                     a_sensor_g=np.linalg.norm(a_sensor, axis=1) / G,
                     thc_rate_dps=thc_rate / DEG, phi_rate_dps=phi_rate / DEG)
    tr._p_head, tr._v_head, tr._v_hands = p_head, v_head, v_hands  # noqa: SLF001
    tr._r_c = r_c  # noqa: SLF001
    return tr


# --------------------------------------------------------------------------
# swing generator
# --------------------------------------------------------------------------
def _downswing_rates(sw: Swing, club: Club, Td, tau, tau_rel):
    """Arm and wrist-release angular-rate profiles (rad/s, positive = downswing)."""
    beta = sw.wrist_cock_deg * DEG
    th_top = sw.club_top_deg * DEG
    tha_top = th_top - beta
    if club.putter:
        shape_a = PchipInterpolator([0, 0.35, 0.7, 1.0], [0, 0.55, 0.9, 1.0])
    else:
        shape_a = PchipInterpolator([0, 0.25, 0.55, 0.75, 1.0],
                                    [0, 0.45, 0.9, 1.0, sw.arm_end_ratio])
    fine = np.linspace(0, 1, 4001)
    area_a = np.trapezoid(shape_a(fine), fine)
    w_a = tha_top / (Td * area_a) * shape_a(tau)
    w_a_end = tha_top / (Td * area_a) * float(shape_a(1.0))
    if beta <= 0:
        return w_a, np.zeros_like(tau), w_a_end, 0.0
    pk = tau_rel + sw.release_peak_frac * (1 - tau_rel)
    if pk >= 0.999:
        sb = PchipInterpolator([0, tau_rel, 1.0], [0, 0, 1.0])
    else:
        sb = PchipInterpolator([0, tau_rel, pk, 1.0], [0, 0, 1.0, sw.release_end_ratio])
    area_b = np.trapezoid(sb(fine), fine)
    w_b = beta / (Td * area_b) * sb(tau)
    w_b_end = beta / (Td * area_b) * float(sb(1.0))
    return w_a, w_b, w_a_end, w_b_end


def _hub_profile(t, t0, t_top, t_imp, shift):
    x = -0.25 * shift * _mj((t - t0) / (t_top - t0))
    T2 = (t_imp - t_top) + 0.06
    x = np.where(t > t_top, -0.25 * shift + 1.25 * shift * _mj((t - t_top) / T2), x)
    v_imp = 1.25 * shift / T2 * _mjd((t_imp - t_top) / T2)
    return x, v_imp


def simulate_swing(sw: Swing, mount: Mount, seed: int | None = None) -> Truth:
    rng = np.random.default_rng(seed)
    club = CLUBS[sw.club]
    L_ = club.hands_to_head_m
    v_target = sw.head_speed_mph * MPH

    address_s = max(sw.address_s, 2.6) if sw.waggle else sw.address_s
    t0 = address_s
    Tb = sw.backswing_s
    Td = sw.downswing_s

    # --- solve the release timing so the impact head speed hits the target ----
    def head_speed(tau_rel, Td_):
        _, _, wa, wb = _downswing_rates(sw, club, Td_, np.array([1.0]), tau_rel)
        _, v_hub = _hub_profile(np.array([0.0]), 0.0, Tb, Tb + Td_, sw.hub_shift_m)
        if club.putter:
            return (ARM_LENGTH_M + L_) * wa + v_hub
        return ARM_LENGTH_M * wa + L_ * (wa + wb) + v_hub

    tau_rel = 0.0
    if not club.putter:
        for _ in range(40):
            lo, hi = head_speed(0.02, Td), head_speed(0.95, Td)
            if lo <= v_target <= hi:
                tau_rel = brentq(lambda x: head_speed(x, Td) - v_target, 0.02, 0.95)
                break
            Td *= 0.97 if v_target > hi else 1.03   # target not reachable: adjust tempo
        else:
            raise ValueError("cannot reach target head speed")

    t_top = t0 + Tb
    t_imp = t_top + Td
    # follow-through
    _, _, wa_end, wb_end = _downswing_rates(sw, club, Td, np.array([1.0]), tau_rel)
    wc_end = wa_end + wb_end if not club.putter else wa_end
    drop = 0.0
    if sw.ball:
        M, e = club.head_mass_kg, club.cor
        drop = (1 + e) * BALL_MASS_KG / (M + BALL_MASS_KG)   # fractional speed loss
    w_post = wc_end * (1 - drop)
    # follow-through rate profile 1 - 3s^2 + 2s^3: no deceleration step at impact
    # (a step would look like a ball strike to the accelerometer), area = 0.5*w*T
    T_ft = float(np.clip(2 * sw.finish_deg * DEG / max(w_post, 1e-3), 0.3, 1.5))
    t_fin = t_imp + T_ft
    t_end = t_fin + 1.0

    t = np.arange(0.0, t_end, 1.0 / FS_TRUTH)
    n = len(t)
    thc_rate = np.zeros(n)
    tha_rate = np.zeros(n)
    phi_rate = np.zeros(n)

    # backswing (minimum-jerk)
    m = (t >= t0) & (t < t_top)
    x = (t[m] - t0) / Tb
    beta_top = sw.wrist_cock_deg * DEG
    thc_rate[m] = sw.club_top_deg * DEG * _mjd(x) / Tb
    xb = (x - 0.15) / 0.75
    beta_rate_b = np.where((xb > 0) & (xb < 1), beta_top * _mjd(xb) / (0.75 * Tb), 0.0)
    tha_rate[m] = thc_rate[m] - beta_rate_b
    phi_top = -sw.face_top_open_deg * DEG
    phi_rate[m] = phi_top * _mjd(x) / Tb

    # downswing (negative rates: angles decrease back toward address)
    m = (t >= t_top) & (t < t_imp)
    tau = (t[m] - t_top) / Td
    w_a, w_b, _, _ = _downswing_rates(sw, club, Td, tau, tau_rel)
    tha_rate[m] = -w_a
    thc_rate[m] = -(w_a + w_b) if not club.putter else -w_a
    # face closing: rate grows as s^p over the last T_roll seconds
    phi_imp = -sw.face_impact_open_deg * DEG
    dphi = phi_imp - phi_top
    rr = sw.roll_rate_impact_dps * DEG
    if dphi > 1e-6 and rr > 0:
        p = 1.5
        T_roll = (p + 1) * dphi / rr
        if T_roll > Td:
            T_roll = Td
            p = max(T_roll * rr / dphi - 1, 0.3)
            rr = (p + 1) * dphi / T_roll
        s = (t[m] - (t_imp - T_roll)) / T_roll
        phi_rate[m] = np.where(s > 0, rr * np.clip(s, 0, 1) ** p, 0.0)
    else:
        rr = 0.0

    # follow-through (decelerating), with the impact speed drop
    m = (t >= t_imp) & (t < t_fin)
    tp = t[m] - t_imp
    s = tp / T_ft
    hdrop = 1 - drop * (1 - np.exp(-tp / 0.002))
    decay = 1 - 3 * s**2 + 2 * s**3
    # carry each angular acceleration at impact smoothly into the follow-through
    # (term t*exp(-t/tau) has slope 1 at t=0 and fades within ~0.1 s), so a
    # practice swing has no artificial acceleration step at "impact"
    i_e = int(np.flatnonzero(m)[0])
    tau_c = 0.03
    blend = tp * np.exp(-tp / tau_c)

    def _alpha(rate):
        return (rate[i_e - 1] - rate[i_e - 21]) / (20 / FS_TRUTH)

    a_c, a_a, a_p = _alpha(thc_rate), _alpha(tha_rate), _alpha(phi_rate)
    thc_rate[m] = -wc_end * hdrop * decay + a_c * blend
    tha_rate[m] = -wa_end * decay + a_a * blend
    phi_rate[m] = rr * decay + a_p * blend

    # waggle at address (wrist-only motion, arm still)
    if sw.waggle:
        tw0, tw1 = 0.3, 0.3 + 2 / 1.8
        mw = (t >= tw0) & (t < tw1)
        tt = t[mw] - tw0
        win = np.sin(np.pi * tt / (tw1 - tw0)) ** 2
        # d/dt of 12deg*sin(2 pi f t)*win
        f = 1.8
        th = 12 * DEG * np.sin(2 * np.pi * f * tt) * win
        thc_rate[mw] = np.gradient(th, 1 / FS_TRUTH)

    thc = cumulative_trapezoid(thc_rate, t, initial=0)
    tha = cumulative_trapezoid(tha_rate, t, initial=0)
    phi = cumulative_trapezoid(phi_rate, t, initial=0)
    hub_x, v_hub_imp = _hub_profile(t, t0, t_top, t_imp, sw.hub_shift_m)
    hub_x = np.where(t < t0, 0.0, hub_x)

    tr = _assemble(t, thc, thc_rate, tha, phi, phi_rate, hub_x, club, mount,
                   sw.tremor_dps, rng)

    # impact transient (additive, at the grip) [A]
    if sw.ball:
        i_imp = int(round(t_imp * FS_TRUTH))
        tp = t[i_imp:] - t[i_imp]
        sc = max(v_target, 0.5) / 40.0
        pulse = np.where(tp < 0.0008, np.sin(np.pi * tp / 0.0008), 0.0)
        d1 = np.array([-1.0, 0.3, 0.4])
        d1 /= np.linalg.norm(d1)
        acc = (60 * G * sc * pulse)[:, None] * d1[None]
        acc[:, 0] += 25 * G * sc * np.sin(2 * np.pi * 400 * tp) * np.exp(-tp / 0.006)
        acc[:, 1] += 10 * G * sc * np.sin(2 * np.pi * 180 * tp + 0.5) * np.exp(-tp / 0.015)
        gyr = np.zeros_like(acc)
        gyr[:, 1] += 120 * DEG * sc * np.sin(2 * np.pi * 180 * tp) * np.exp(-tp / 0.015)
        gyr[:, 0] += 50 * DEG * sc * np.sin(2 * np.pi * 400 * tp) * np.exp(-tp / 0.006)
        tr.shock_acc_c[i_imp:] = acc
        tr.shock_gyro_c[i_imp:] = gyr

    # --- ground-truth metrics ---------------------------------------------
    i_imp = int(round(t_imp * FS_TRUTH)) - 1
    i_top = int(round(t_top * FS_TRUTH))
    ds = slice(i_top, i_imp + 1)
    wperp = np.abs(tr.traces["thc_rate_dps"])
    i_pk = i_top + int(np.argmax(wperp[ds]))
    c_x0, c_xi = tr.R_wc[0][:, 0], tr.R_wc[i_imp][:, 0]
    ang = np.arctan2(c_x0[0] * c_xi[1] - c_x0[1] * c_xi[0], np.dot(c_x0[:2], c_xi[:2]))
    tr.events = dict(t_start=t0, t_top=t_top, t_impact=t_imp, t_finish=t_fin)
    tr.metrics = dict(
        backswing_s=Tb, downswing_s=Td, tempo_ratio=Tb / Td,
        backswing_deg=float(thc[i_top] / DEG),
        head_speed_mph=float(np.linalg.norm(tr._v_head[i_imp]) / MPH),  # noqa: SLF001
        hand_speed_mps=float(np.linalg.norm(tr._v_hands[i_imp])),       # noqa: SLF001
        club_rate_impact_dps=float(wperp[i_imp]),
        club_rate_peak_dps=float(wperp[i_pk]),
        peak_before_impact_ms=float((t_imp - t[i_pk]) * 1000),
        roll_rate_impact_dps=float(tr.traces["phi_rate_dps"][i_imp]),
        face_twist_open_deg=float(-phi[i_imp] / DEG),
        face_angle_open_deg=float(-ang / DEG),
        shaft_angle_address_deg=float(club.plane_deg),
        impact=bool(sw.ball),
        max_gyro_any_axis_dps=float(np.abs(tr.w_c[: i_imp + 1]).max() / DEG),
        max_acc_g=float(np.linalg.norm(tr.f_c[: i_imp + 1], axis=1).max() / G),
    )
    tr.is_swing = True
    tr.kind = "swing"
    tr.swing = sw
    tr.club = club
    return tr


# --------------------------------------------------------------------------
# non-swing motions (detector false-positive tests, FR-2)
# --------------------------------------------------------------------------
def simulate_nonswing(kind: str, club_name: str, mount: Mount, seed: int | None = None) -> Truth:
    rng = np.random.default_rng(seed)
    club = CLUBS[club_name]
    T = 6.0
    t = np.arange(0.0, T, 1.0 / FS_TRUTH)
    n = len(t)
    thc_rate = np.zeros(n)
    phi_rate = np.zeros(n)
    shock_at = None

    if kind == "waggle":
        for t0w in (1.2, 3.4):
            mw = (t >= t0w) & (t < t0w + 1.1)
            tt = t[mw] - t0w
            th = 14 * DEG * np.sin(2 * np.pi * 1.8 * tt) * np.sin(np.pi * tt / 1.1) ** 2
            thc_rate[mw] = np.gradient(th, 1 / FS_TRUTH)
    elif kind == "half_motion":   # 30 deg back and through, slow (not a full swing)
        mw = (t >= 1.5) & (t < 3.5)
        tt = (t[mw] - 1.5) / 2.0
        th = 30 * DEG * np.sin(2 * np.pi * tt) * np.sin(np.pi * tt)
        thc_rate[mw] = np.gradient(th, 1 / FS_TRUTH)
    elif kind == "ground_tap":    # club tapped on the ground while still
        shock_at = 2.5
    elif kind == "walk":          # carrying/pointing the club, slow wandering
        w = _band_noise(n, 1.0, rng, lo=0.2, hi=2.0)
        thc_rate = w[:, 0] * 80 * DEG
        phi_rate = w[:, 1] * 40 * DEG
    else:
        raise ValueError(kind)

    thc = cumulative_trapezoid(thc_rate, t, initial=0)
    phi = cumulative_trapezoid(phi_rate, t, initial=0)
    tr = _assemble(t, thc, thc_rate, thc.copy(), phi, phi_rate, np.zeros(n), club,
                   mount, 0.8, rng)
    if shock_at is not None:
        i0 = int(shock_at * FS_TRUTH)
        tp = t[i0:] - t[i0]
        tr.shock_acc_c[i0:, 2] = 25 * G * np.sin(2 * np.pi * 300 * tp) * np.exp(-tp / 0.008)
    tr.is_swing = False
    tr.kind = kind
    tr.club = club
    return tr

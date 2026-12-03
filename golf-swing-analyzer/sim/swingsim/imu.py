"""IMU sensor model (default: Bosch BMI270, datasheet values in config.BMI270).

Signal chain, matching what the real part does:
  true motion in the sensor frame (mount + strapping misalignment)
  -> package misalignment, scale-factor error, cross-axis error, g-sensitivity,
     non-linearity, bias
  -> on-chip low-pass filter (3 dB bandwidth from the datasheet table)
  -> sampled at the *actual* ODR (nominal +-1.7 %)
  -> white noise (datasheet noise density x sqrt(noise bandwidth))
  -> clipped to the full-scale range, quantised to 16-bit counts
  -> optional FIFO overrun (samples lost; the firmware sees a skip frame)
The output is what the firmware would get from the FIFO: int16 counts plus
the sample rate it believes.
"""
from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np
from scipy.signal import butter, sosfilt

from .config import G, SensorSetup
from .kinematics import DEG, FS_TRUTH, Truth, rot_vec


def mount_rotation(roll_deg: float) -> np.ndarray:
    """Sensor axes expressed in the club frame (columns X_s, Y_s, Z_s).

    Y_s = shaft axis (toward the butt end). Z_s = screen normal, which faces
    the target at roll 0.
    """
    g = roll_deg * DEG
    y_s = np.array([0.0, 0.0, 1.0])
    z_s = np.array([np.cos(g), np.sin(g), 0.0])
    x_s = np.cross(y_s, z_s)
    return np.column_stack([x_s, y_s, z_s])


def sticks3_axes(a: np.ndarray) -> np.ndarray:
    """Simulator sensor axes -> M5Stack StickS3 axes (docs/09 §5 A'). M5Stack's IMU X runs
    along the stick toward the USB end, which the cradle puts toward the grip: where
    mount_rotation() puts Y. Same mount, sensor frame turned 90 deg about Z (the screen
    normal): x' = y, y' = -x, z' = z. Works on samples (n x 3) and on a mount matrix (its
    columns are the sensor axes), and matches the firmware's StickS3 nominal mount
    (main.cpp buildConfig)."""
    a = np.asarray(a, dtype=float)
    return np.column_stack([a[:, 1], -a[:, 0], a[:, 2]])


def _nearest(table: dict, odr: float) -> float:
    key = min(table, key=lambda k: abs(np.log(k / odr)))
    return float(table[key])


@dataclass
class ImuRecording:
    k: np.ndarray               # sample index the firmware assigns (jumps after a gap)
    gyro: np.ndarray            # (M,3) int16 counts
    acc: np.ndarray             # (M,3) int16 counts
    fs: float                   # sample rate the firmware uses for timestamps
    gyro_lsb_per_dps: float
    acc_lsb_per_g: float
    gyro_range_dps: float
    acc_range_g: float
    R_cs_nominal: np.ndarray    # nominal mount (sensor axes in club frame)
    t0_truth: float             # truth time of sample k=0 (for evaluation only)
    fs_true: float              # true ODR (for evaluation only)
    gaps: list = field(default_factory=list)  # (sample index, n lost)
    meta: dict = field(default_factory=dict)

    @property
    def t(self) -> np.ndarray:
        return self.k / self.fs

    def to_truth_time(self, t_fw: float) -> float:
        """Convert a firmware timestamp to truth time (evaluation only)."""
        return self.t0_truth + t_fw * self.fs / self.fs_true


def simulate_imu(truth: Truth, setup: SensorSetup, seed: int | None = None) -> ImuRecording:
    rng = np.random.default_rng(seed)
    spec = setup.imu
    odr = setup.odr_hz
    acc_odr = min(odr, spec.max_acc_odr)
    if acc_odr != odr:
        raise ValueError(f"{spec.name}: accelerometer ODR is limited to {spec.max_acc_odr} Hz")

    # --- mounting: nominal + strapping misalignment ------------------------
    R_nom = mount_rotation(setup.mount.roll_deg)
    mis = rot_vec(rng.normal(0, setup.mount.misalign_sigma_deg * DEG, 3)[None])[0]
    R_true = R_nom @ mis

    w = (truth.w_c + truth.shock_gyro_c) @ R_true           # rad/s, sensor frame
    f = (truth.f_c + truth.shock_acc_c) @ R_true            # m/s^2

    # --- device errors (fixed per device) ----------------------------------
    def pkg():
        v = rng.normal(0, 1, 3)
        return rot_vec((v / np.linalg.norm(v) * spec.align_deg * DEG)[None])[0]

    def gain(scale_err, cross):
        M = np.diag(1 + rng.uniform(-scale_err, scale_err, 3))
        C = rng.uniform(-cross, cross, (3, 3))
        np.fill_diagonal(C, 0)
        return M + C

    Mg = gain(spec.gyro_scale_err, spec.gyro_cross) @ pkg()
    Ma = gain(spec.acc_scale_err, spec.acc_cross) @ pkg()
    bg = rng.uniform(-spec.gyro_bias_dps, spec.gyro_bias_dps, 3) * DEG
    ba = rng.uniform(-spec.acc_bias_g, spec.acc_bias_g, 3) * G
    Gs = rng.uniform(-1, 1, (3, 3)) * spec.gyro_g_sens_dps_per_g * DEG / G
    nl = rng.uniform(-1, 1, 3) * 4 * spec.acc_nonlin_fs
    fs_acc = spec.acc_range_g * G

    w_m = w @ Mg.T + bg + f @ Gs.T
    f_m = f @ Ma.T
    f_m = f_m + nl * f_m**3 / fs_acc**2 + ba

    # --- on-chip low-pass ----------------------------------------------------
    bw_g = _nearest(spec.gyro_bw, odr)
    bw_a = _nearest(spec.acc_bw, odr)
    sos_g = butter(2, bw_g, fs=FS_TRUTH, output="sos")
    sos_a = butter(2, bw_a, fs=FS_TRUTH, output="sos")
    w_f = sosfilt(sos_g, w_m - w_m[0], axis=0) + w_m[0]
    f_f = sosfilt(sos_a, f_m - f_m[0], axis=0) + f_m[0]

    # --- sampling at the actual ODR -----------------------------------------
    odr_true = odr * (1 + rng.uniform(-spec.odr_err, spec.odr_err))
    t0 = rng.uniform(0, 1 / odr_true) + 0.01
    ts = np.arange(t0, truth.t[-1] - 0.01, 1 / odr_true)
    ws = np.column_stack([np.interp(ts, truth.t, w_f[:, i]) for i in range(3)])
    fsig = np.column_stack([np.interp(ts, truth.t, f_f[:, i]) for i in range(3)])

    # --- noise ---------------------------------------------------------------
    sg = spec.gyro_noise_dps_rthz * np.sqrt(1.11 * bw_g) * DEG
    sa = spec.acc_noise_g_rthz * np.sqrt(1.11 * bw_a) * G
    ws += rng.normal(0, sg, ws.shape)
    fsig += rng.normal(0, sa, fsig.shape)

    # --- clip + quantise ------------------------------------------------------
    gc = np.clip(np.round(ws / DEG * spec.gyro_lsb_per_dps),
                 -spec.gyro_range_dps * spec.gyro_lsb_per_dps,
                 spec.gyro_range_dps * spec.gyro_lsb_per_dps - 1)
    ac = np.clip(np.round(fsig / G * spec.acc_lsb_per_g),
                 -spec.acc_range_g * spec.acc_lsb_per_g,
                 spec.acc_range_g * spec.acc_lsb_per_g - 1)
    gc = gc.astype(np.int32)   # BMI270: exactly int16; merged LSM6DSV320X accel: wider
    ac = ac.astype(np.int32)

    k = np.arange(len(ts))
    gaps = []
    if setup.fifo_gap_s > 0:
        t_gap = truth.events.get("t_start", 0.0) + setup.fifo_gap_at_s
        drop = (ts >= t_gap) & (ts < t_gap + setup.fifo_gap_s)
        if drop.any():
            first = int(np.argmax(drop))
            gaps.append((first, int(drop.sum())))
            keep = ~drop
            k, gc, ac = k[keep], gc[keep], ac[keep]

    # --- the rate the firmware believes (SR-4) ------------------------------
    fs_fw = odr_true * (1 + rng.normal(0, 20e-6)) if setup.odr_calibrated else odr

    # --- the mount the analysis believes (SR-9 calibration) -----------------
    if setup.mount_cal_residual_deg is None:
        R_used = R_nom
    else:
        res = rot_vec(rng.normal(0, setup.mount_cal_residual_deg * DEG, 3)[None])[0]
        R_used = R_true @ res

    return ImuRecording(
        k=k, gyro=gc, acc=ac, fs=fs_fw,
        gyro_lsb_per_dps=spec.gyro_lsb_per_dps, acc_lsb_per_g=spec.acc_lsb_per_g,
        gyro_range_dps=spec.gyro_range_dps, acc_range_g=spec.acc_range_g,
        R_cs_nominal=R_used, t0_truth=t0, fs_true=odr_true, gaps=gaps,
        meta=dict(bias_dps=bg / DEG, mount_misalign_deg=np.degrees(
            np.arccos(np.clip((np.trace(mis) - 1) / 2, -1, 1))),
            bw_gyro=bw_g, bw_acc=bw_a, odr_true=odr_true),
    )

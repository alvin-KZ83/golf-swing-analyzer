"""StickS3 default mount (docs/09 §5 A'): the firmware turns the nominal mount 90 deg about
the screen normal, because M5Stack's IMU X (not Y) runs along the shaft. Uncalibrated swings
on the StickS3's axes must then measure like calibrated ones (doc 07 §4 found tempo errors
up to +-2.6 with the old default)."""
from dataclasses import replace

import numpy as np

from swingsim.analysis import AnalysisConfig, analyze, club_trace
from swingsim.config import BMI270_CRT, CLUBS, MOUNTS, SensorSetup
from swingsim.imu import mount_rotation, simulate_imu, sticks3_axes
from swingsim.kinematics import simulate_swing
from swingsim.scenarios import golfer_swing, jitter

KW = dict(sat_reconstruct=True, speed_method="omega", club_lever=True, impact_jerk_g_per_ms=6.0,
          impact_gyro_drop_dps_per_ms=80.0)


def _errors(R_for, club="7iron", n=6, mount=MOUNTS["shaft60"]):
    setup = SensorSetup(imu=BMI270_CRT, odr_hz=1600, mount=mount, mount_cal_residual_deg=0.0)
    cfg = AnalysisConfig.for_mode(CLUBS[club], setup.mount, **KW)
    tempo, face, missed = [], [], 0
    for i in range(n):
        sw = jitter(golfer_swing("male_avg", club), np.random.default_rng(300 + i))
        tr = simulate_swing(sw, setup.mount, seed=300 + i)
        rec = simulate_imu(tr, setup, seed=400 + i)
        stick = replace(rec, gyro=sticks3_axes(rec.gyro), acc=sticks3_axes(rec.acc), R_cs_nominal=R_for)
        ok = [r for r in analyze(stick, cfg) if r.ok]
        if not ok:
            missed += 1
            continue
        tempo.append(ok[0].metrics["tempo_ratio"] - tr.metrics["tempo_ratio"])
        face.append(ok[0].metrics["face_angle_open_deg"] - tr.metrics["face_angle_open_deg"])
    return missed, np.abs(tempo), np.abs(face)


def test_sticks3_axes_matches_the_firmware_transform():
    R = mount_rotation(60.0)
    Rs = sticks3_axes(R)
    for i in range(3):  # firmware: row i -> (R[i][1], -R[i][0], R[i][2])
        assert np.allclose(Rs[i], [R[i, 1], -R[i, 0], R[i, 2]])
    assert np.allclose(Rs @ Rs.T, np.eye(3)) and np.isclose(np.linalg.det(Rs), 1.0)
    assert np.allclose(Rs[2], [1, 0, 0])  # club z (shaft, toward the butt) = StickS3 +X


def test_sticks3_default_mount_measures_like_calibrated():
    missed, tempo, face = _errors(sticks3_axes(mount_rotation(60.0)))
    assert missed == 0
    assert tempo.max() < 0.05
    assert np.percentile(face, 95) < 3.0


def _head(q, v=np.array([0.0, 0.0, -1.0])):
    """Club head direction from the hands in the trace's world frame (X target, Z up)."""
    w, u = q[0], np.asarray(q[1:])
    return v + 2 * np.cross(u, np.cross(u, v) + w * v)


def test_measured_attachment_roll_270():
    """Experiment step 1 (docs/10 §11): the user's stick sits at 270 deg (gravity at address and
    the takeaway's direction, as here). Face and tempo hardly depend on the roll, but the 3D
    view does: with 270 the head starts in front of the golfer (world -Y) and the takeaway goes
    away from the target (-X); the old 60 deg default mirrors the view."""
    m270 = replace(MOUNTS["shaft60"], name="shaft270", roll_deg=270.0)
    missed, tempo, face = _errors(sticks3_axes(mount_rotation(270.0)), mount=m270)
    assert missed == 0 and tempo.max() < 0.05 and np.percentile(face, 95) < 4.0
    setup = SensorSetup(imu=BMI270_CRT, odr_hz=1600, mount=m270, mount_cal_residual_deg=0.0)
    tr = simulate_swing(golfer_swing("male_avg", "driver"), m270, seed=310)
    rec = simulate_imu(tr, setup, seed=410)
    heads = {}
    for roll in (270.0, 60.0):
        cfg = AnalysisConfig.for_mode(CLUBS["driver"], replace(m270, roll_deg=roll), **KW)
        stick = replace(rec, gyro=sticks3_axes(rec.gyro), acc=sticks3_axes(rec.acc),
                        R_cs_nominal=sticks3_axes(mount_rotation(roll)))
        r = [x for x in analyze(stick, cfg) if x.ok][0]
        c = club_trace(stick, cfg, r)
        t = c["t0"] + np.arange(len(c["q"])) * c["dt"]
        heads[roll] = [_head(c["q"][np.searchsorted(t, x)]) for x in (t[0], r.events["t_start"] + 0.3)]
    (addr, back) = heads[270.0]
    assert addr[1] < -0.3 and back[0] < -0.3
    (addr, back) = heads[60.0]
    assert not (addr[1] < -0.3 and back[0] < -0.3)


def test_old_default_mount_was_wrong_on_the_sticks3():
    missed, tempo, face = _errors(mount_rotation(60.0))
    assert missed > 0 or tempo.max() > 0.2 or np.percentile(face, 95) > 3.0

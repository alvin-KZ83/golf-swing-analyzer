"""StickS3 default mount (docs/09 §5 A'): the firmware turns the nominal mount 90 deg about
the screen normal, because M5Stack's IMU X (not Y) runs along the shaft. Uncalibrated swings
on the StickS3's axes must then measure like calibrated ones (doc 07 §4 found tempo errors
up to +-2.6 with the old default)."""
from dataclasses import replace

import numpy as np

from swingsim.analysis import AnalysisConfig, analyze
from swingsim.config import BMI270_CRT, CLUBS, MOUNTS, SensorSetup
from swingsim.imu import mount_rotation, simulate_imu, sticks3_axes
from swingsim.kinematics import simulate_swing
from swingsim.scenarios import golfer_swing, jitter

KW = dict(sat_reconstruct=True, speed_method="omega", club_lever=True, impact_jerk_g_per_ms=6.0,
          impact_gyro_drop_dps_per_ms=80.0)


def _errors(R_for, club="7iron", n=6):
    setup = SensorSetup(imu=BMI270_CRT, odr_hz=1600, mount=MOUNTS["shaft60"], mount_cal_residual_deg=0.0)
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


def test_old_default_mount_was_wrong_on_the_sticks3():
    missed, tempo, face = _errors(mount_rotation(60.0))
    assert missed > 0 or tempo.max() > 0.2 or np.percentile(face, 95) > 3.0

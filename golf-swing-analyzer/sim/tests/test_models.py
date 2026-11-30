"""Unit tests: the swing model and sensor model behave as specified."""
import numpy as np
import pytest

from swingsim.config import BMI270, GOLFERS, MOUNTS, PUTT, SensorSetup
from swingsim.imu import mount_rotation, simulate_imu
from swingsim.kinematics import DEG, simulate_nonswing, simulate_swing


@pytest.mark.parametrize("golfer", list(GOLFERS))
def test_swing_hits_target_speed_and_tempo(golfer):
    sw = GOLFERS[golfer]
    tr = simulate_swing(sw, MOUNTS["butt"], seed=1)
    m = tr.metrics
    assert m["head_speed_mph"] == pytest.approx(sw.head_speed_mph, rel=0.01)
    assert m["backswing_s"] == pytest.approx(sw.backswing_s, abs=1e-9)
    assert m["backswing_deg"] == pytest.approx(sw.club_top_deg, abs=0.5)
    assert m["face_twist_open_deg"] == pytest.approx(sw.face_impact_open_deg, abs=0.2)


def test_club_rate_matches_hand_calculation():
    # design doc 3.3: omega_club ~ v_head / 1.25 m for a driver
    tr = simulate_swing(GOLFERS["male_avg"], MOUNTS["butt"], seed=1)
    v = tr.metrics["head_speed_mph"] * 0.44704
    assert tr.metrics["club_rate_impact_dps"] == pytest.approx(v / 1.25 / DEG, rel=0.08)


def test_at_rest_accelerometer_reads_one_g():
    tr = simulate_swing(GOLFERS["male_avg"], MOUNTS["butt"], seed=1)
    # skip the first 0.1 s (filter start-up of the tremor generator)
    f0 = np.linalg.norm(tr.f_c[2000: int(1.0 * 20000)], axis=1)
    assert f0.mean() == pytest.approx(9.80665, abs=0.02)
    assert np.abs(f0 - 9.80665).max() < 0.15     # hand tremor only (~ +-5 mg)


def test_shaft_mount_sees_more_acceleration_than_butt_mount():
    a = simulate_swing(GOLFERS["male_avg"], MOUNTS["butt"], seed=2).metrics["max_acc_g"]
    b = simulate_swing(GOLFERS["male_avg"], MOUNTS["shaft"], seed=2).metrics["max_acc_g"]
    assert b > 1.5 * a


def test_mount_rotation_is_proper_and_shaft_is_y():
    for roll in (0, 45, 60):
        R = mount_rotation(roll)
        assert np.allclose(R.T @ R, np.eye(3))
        assert np.linalg.det(R) == pytest.approx(1.0)
        assert np.allclose(R.T @ [0, 0, 1], [0, 1, 0])


def test_imu_clips_and_quantises():
    tr = simulate_swing(GOLFERS["tour"], MOUNTS["butt"], seed=3)
    rec = simulate_imu(tr, SensorSetup(imu=BMI270, mount=MOUNTS["butt"]), seed=4)
    assert rec.gyro.max() <= 32767 and rec.gyro.min() >= -32768
    assert (np.abs(rec.gyro) >= 32767).any(), "a tour swing must clip the +-2000 dps gyro"
    assert rec.gyro.dtype.kind == "i"


def test_imu_noise_floor_matches_datasheet():
    tr = simulate_nonswing("ground_tap", "driver", MOUNTS["butt"], seed=5)
    tr.w_c[:] = 0.0                      # remove tremor, keep only sensor noise
    tr.f_c[:] = [0, 9.80665, 0]
    tr.shock_acc_c[:] = 0
    rec = simulate_imu(tr, SensorSetup(imu=BMI270, mount=MOUNTS["butt"]), seed=6)
    g = rec.gyro / rec.gyro_lsb_per_dps
    sd = g[2000:].std(axis=0)
    # 0.007 dps/rtHz * sqrt(1.11 * 557 Hz) ~= 0.17 dps rms (+ quantisation 0.018 dps)
    assert np.all((sd > 0.12) & (sd < 0.25))


def test_putt_is_pendulum_like():
    tr = simulate_swing(PUTT, MOUNTS["butt"], seed=1)
    assert tr.metrics["tempo_ratio"] == pytest.approx(2.0, abs=0.01)
    assert tr.metrics["max_gyro_any_axis_dps"] < 200

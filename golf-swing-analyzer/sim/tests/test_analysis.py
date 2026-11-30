"""Tests of the analysis pipeline and requirement checks for the current design (v0.3:
StickS3 clamped on the shaft directly below the grip).

Requirement IDs refer to docs/01_design_requirements.md.
"""
import numpy as np
import pytest

from swingsim.analysis import AnalysisConfig, analyze
from swingsim.config import BMI270, BMI270_CRT, CLUBS, GOLFERS, MOUNTS, SensorSetup
from swingsim.imu import simulate_imu
from swingsim.kinematics import simulate_nonswing, simulate_swing
from swingsim.scenarios import Design, golfer_swing, jitter, run_swing

V02 = Design("v0.3", SensorSetup(imu=BMI270_CRT, odr_hz=1600, mount=MOUNTS["shaft60"],
                                 mount_cal_residual_deg=0.7),
             dict(sat_reconstruct=True, speed_method="omega", club_lever=True,
                  impact_jerk_g_per_ms=6.0, impact_gyro_drop_dps_per_ms=80.0))

IDEAL = BMI270.with_(gyro_range_dps=20000, acc_range_g=500, gyro_lsb_per_dps=1.6,
                     acc_lsb_per_g=60, gyro_noise_dps_rthz=0, acc_noise_g_rthz=0,
                     gyro_bias_dps=0, acc_bias_g=0, gyro_scale_err=0, acc_scale_err=0,
                     gyro_cross=0, acc_cross=0, align_deg=0, gyro_g_sens_dps_per_g=0,
                     acc_nonlin_fs=0, odr_err=0)


def _run(sw, setup, cfg_kw=None, seed=1):
    tr = simulate_swing(sw, setup.mount, seed=seed)
    rec = simulate_imu(tr, setup, seed=seed + 1)
    res = analyze(rec, AnalysisConfig.for_mode(CLUBS[sw.club], setup.mount, **(cfg_kw or {})))
    return tr, rec, [r for r in res if r.ok]


# ------------------------------------------------------------- algorithm accuracy
def test_ideal_sensor_recovers_truth():
    """With a perfect sensor the algorithm itself must be accurate."""
    mount = MOUNTS["butt"].__class__(**{**MOUNTS["butt"].__dict__, "misalign_sigma_deg": 0})
    tr, rec, ok = _run(GOLFERS["male_avg"], SensorSetup(imu=IDEAL, mount=mount), {"speed_method": "rigid"})
    assert len(ok) == 1
    m, t = ok[0].metrics, tr.metrics
    assert abs(m["backswing_s"] - t["backswing_s"]) < 0.008
    assert abs(m["downswing_s"] - t["downswing_s"]) < 0.003
    assert m["head_speed_rigid_mph"] == pytest.approx(t["head_speed_mph"], rel=0.01)
    assert m["face_angle_open_deg"] == pytest.approx(t["face_angle_open_deg"], abs=0.3)
    assert m["backswing_deg"] == pytest.approx(t["backswing_deg"], abs=0.5)
    assert m["impact"] is True


def test_practice_swing_has_no_impact_but_is_counted():
    _, _, ok = _run(GOLFERS["male_avg"].with_(ball=False), V02.setup, V02.analysis_kw)
    assert len(ok) == 1 and ok[0].metrics["impact"] is False


def test_waggle_before_swing_gives_exactly_one_swing():
    _, _, ok = _run(GOLFERS["male_avg"].with_(waggle=True), V02.setup, V02.analysis_kw)
    assert len(ok) == 1


@pytest.mark.parametrize("kind", ["waggle", "half_motion", "ground_tap", "walk"])
def test_non_swings_are_rejected(kind):  # FR-2 / PR-2
    for seed in range(5):
        tr = simulate_nonswing(kind, "driver", V02.setup.mount, seed=seed)
        rec = simulate_imu(tr, V02.setup, seed=seed + 1)
        res = analyze(rec, AnalysisConfig.for_mode(CLUBS["driver"], V02.setup.mount, **V02.analysis_kw))
        assert not any(r.ok for r in res), f"{kind} seed {seed} counted as a swing"


def test_fifo_gap_is_flagged():  # FR-9
    sw = GOLFERS["male_avg"]
    setup = V02.setup.with_(fifo_gap_s=0.12, fifo_gap_at_s=sw.backswing_s + 0.1)
    _, _, ok = _run(sw, setup, V02.analysis_kw)
    assert ok and ok[0].quality["gaps"] == 1 and ok[0].quality["confidence"] == "low"


def test_reconstruction_reduces_face_error_when_clipping():
    setup = SensorSetup(imu=BMI270_CRT, mount=MOUNTS["butt"], mount_cal_residual_deg=0.7)
    errs = {}
    for recon in (False, True):
        e = []
        for seed in range(4):
            tr, _, ok = _run(GOLFERS["tour"], setup, {"sat_reconstruct": recon}, seed=seed)
            e.append(abs(ok[0].metrics["face_angle_open_deg"] - tr.metrics["face_angle_open_deg"]))
        errs[recon] = np.mean(e)
    assert errs[True] < 0.5 * errs[False]


def test_saturated_swing_is_flagged_low_confidence():  # FR-9
    _, _, ok = _run(GOLFERS["long_drive"], V02.setup, V02.analysis_kw)
    assert ok and ok[0].quality["confidence"] == "low"


@pytest.mark.parametrize("golfer", ["beginner", "male_avg", "scratch"])
def test_impact_timing_at_shaft_clamp(golfer):
    """Iteration 3 regression: at the shaft clamp the accelerometer is clipped at
    impact; the accel-jump OR raw-gyro-drop detector must still find impact
    within 1 ms."""
    errs = []
    for seed in range(6):
        sw = jitter(golfer_swing(golfer, "driver"), np.random.default_rng(seed))
        tr, rec, ok = _run(sw, V02.setup, V02.analysis_kw, seed=seed)
        assert ok and ok[0].metrics["impact"]
        errs.append(abs(rec.to_truth_time(ok[0].events["t_impact"]) - tr.events["t_impact"]))
    assert max(errs) < 0.001


# ------------------------------------------------------------- requirement regression (v0.2)
def _mc(golfer, club, n=10):
    rows = [run_swing((golfer, club, V02, 500 + i, "normal")) for i in range(n)]
    assert all(r["detected"] for r in rows)
    return rows


def _p95(rows, col):
    return float(np.percentile(np.abs([r[col] for r in rows]), 95))


@pytest.mark.parametrize("golfer,club", [("beginner", "driver"), ("female_15hcp", "driver"),
                                         ("male_avg", "driver"), ("male_avg", "7iron")])
def test_v02_requirements_inside_valid_range(golfer, club):
    rows = _mc(golfer, club)
    assert _p95(rows, "err_backswing_s") <= 10          # PR-1
    assert _p95(rows, "err_downswing_s") <= 10          # PR-1
    assert _p95(rows, "err_tempo_ratio") <= 0.10        # PR-1
    assert _p95(rows, "err_head_speed_mph") <= 5        # PR-3 (design's own method)
    assert _p95(rows, "err_face_angle_open_deg") <= 2   # PR-4
    assert _p95(rows, "err_backswing_deg") <= 3         # PR-5


def test_v02_putting_requirements():  # PR-7 (revised v0.2: ratio-based, tremor-limited times)
    rows = _mc("male_avg", "putter")
    assert _p95(rows, "err_tempo_ratio") <= 0.10
    assert _p95(rows, "err_backswing_s") <= 15
    assert _p95(rows, "err_downswing_s") <= 15
    assert _p95(rows, "err_face_angle_open_deg") <= 1.0

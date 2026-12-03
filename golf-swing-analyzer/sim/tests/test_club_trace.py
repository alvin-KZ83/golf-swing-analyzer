"""Club trace for the 3D swing view (docs/09 step F): the club's orientation from the address,
in a world frame with Z up and X toward the target, as the stick sends it after a swing.
Orientation only: the view turns the club about fixed hands."""
import base64
from dataclasses import replace

import numpy as np
import pytest

from swingsim.analysis import AnalysisConfig, _qrot_mats, analyze, club_trace, trace_message
from swingsim.config import BMI270_CRT, CLUBS, MOUNTS, SensorSetup
from swingsim.imu import simulate_imu
from swingsim.kinematics import simulate_swing
from swingsim.scenarios import golfer_swing, jitter

KW = dict(sat_reconstruct=True, speed_method="omega", club_lever=True, impact_jerk_g_per_ms=6.0,
          impact_gyro_drop_dps_per_ms=80.0)
SETUP = SensorSetup(imu=BMI270_CRT, odr_hz=1600, mount=MOUNTS["shaft60"], mount_cal_residual_deg=0.0)


def _swing(golfer, club, seed=5):
    sw = jitter(golfer_swing(golfer, club), np.random.default_rng(seed))
    tr = simulate_swing(sw, SETUP.mount, seed=seed + 6)
    rec = simulate_imu(tr, SETUP, seed=seed + 7)
    cfg = AnalysisConfig.for_mode(CLUBS[club], SETUP.mount, **KW)
    res = [r for r in analyze(rec, cfg) if r.ok]
    assert res, f"{golfer} {club}: no swing found"
    return tr, rec, cfg, res[0]


def _angle(a, b):
    return np.degrees(np.arccos(np.clip(np.sum(a * b, axis=1), -1.0, 1.0)))


@pytest.mark.parametrize("golfer", ["beginner", "male_avg", "scratch"])
@pytest.mark.parametrize("club", ["driver", "7iron", "putter"])
def test_trace_follows_the_true_club(golfer, club):
    tr, rec, cfg, res = _swing(golfer, club)
    ct = club_trace(rec, cfg, res)
    R = _qrot_mats(ct["q"])
    t_fw = rec.t[ct["idx"]]
    ti = np.clip(np.searchsorted(tr.t, [rec.to_truth_time(x) for x in t_fw]), 0, len(tr.t) - 1)
    Rt = tr.R_wc[ti]
    shaft = _angle(R[:, :, 2], Rt[:, :, 2])
    face = _angle(R[:, :, 0], Rt[:, :, 0])
    imp = int(np.argmin(np.abs(t_fw - res.events["t_impact"])))
    assert np.percentile(shaft, 95) < 2.5 and shaft.max() < 3.0
    assert face[imp] < 2.0
    # the trace covers the swing: address before the takeaway, the finish after the impact
    assert ct["t0"] <= res.events["t_start"] and t_fw[-1] >= res.events["t_impact"] + 0.2


def test_grid_step_and_cap():
    _, rec, cfg, res = _swing("male_avg", "7iron")
    ct = club_trace(rec, cfg, res)
    a1, i_end = res.frame["a1"], res.frame["i_end"]
    assert ct["step"] == 8 and np.isclose(ct["dt"], 8 / rec.fs)   # fs: the rate the stick assumes
    assert ct["idx"][0] == a1 and np.isclose(ct["t0"], rec.t[a1])
    assert len(ct["q"]) == (rec.k[i_end - 1] - rec.k[a1]) // 8 + 1
    assert np.all(np.diff(rec.k[ct["idx"]]) == 8)
    small = club_trace(rec, cfg, res, max_points=100)
    assert small["step"] in (16, 32, 64, 128) and len(small["q"]) <= 100
    assert len(club_trace(rec, cfg, res, max_points=2 * len(small["q"]))["q"]) > len(small["q"])
    # the coarse trace samples the same orientations
    j = small["step"] // 8
    assert np.allclose(small["q"], ct["q"][::j][: len(small["q"])])


def test_gap_keeps_the_grid():
    _, rec, cfg, res = _swing("male_avg", "7iron")
    a1 = res.frame["a1"]
    g0, lost = a1 + 400, 21                          # drop 21 samples (a FIFO overrun)
    keep = np.r_[0:g0, g0 + lost:len(rec.k)]
    gap = replace(rec, k=rec.k[keep], gyro=rec.gyro[keep], acc=rec.acc[keep])
    r2 = [r for r in analyze(gap, cfg) if r.ok][0]
    full = club_trace(rec, cfg, res)
    ct = club_trace(gap, cfg, r2)
    assert len(ct["q"]) == len(full["q"])            # same time grid
    kk = gap.k[ct["idx"]]
    grid = gap.k[r2.frame["a1"]] + 8 * np.arange(len(kk))
    assert np.all(kk >= grid) and np.all(kk - grid < lost + 8)
    assert len(set(ct["idx"].tolist())) < len(ct["idx"])  # grid points in the gap repeat a sample


def test_message_encoding():
    _, rec, cfg, res = _swing("beginner", "putter")
    ct = club_trace(rec, cfg, res)
    m = trace_message(17, ct)
    assert m["t"] == "trace" and m["id"] == 17 and m["n"] == len(ct["q"])
    raw = np.frombuffer(base64.b64decode(m["q"]), dtype="<i2").reshape(-1, 4) / 32767.0
    assert raw.shape == ct["q"].shape and np.abs(raw - ct["q"]).max() < 2e-5
    assert np.allclose(np.linalg.norm(ct["q"], axis=1), 1.0)
    # a full swing fits the stick's message buffer (docs/03 §5.2: <= 800 points, ~8.6 kB)
    assert len(str(trace_message(1, club_trace(*_swing("beginner", "driver")[1:])))) < 8700

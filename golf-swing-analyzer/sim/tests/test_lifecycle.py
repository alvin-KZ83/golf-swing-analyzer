"""Swing lifecycle (sim/swingsim/lifecycle.py): synthetic scenarios from the G3.2 brief §3 / §8
Stage B (pauses, repeats, waggles, no contact, clipping, timeout) on the v0.3 StickS3 setup.

These check the detector's logic on the simulator. Its thresholds are unvalidated starting
values until real labelled captures exist (docs/09 §5 steps B and C).
"""
import json

import numpy as np
import pytest

from swingsim.analysis import AnalysisConfig, analyze
from swingsim.config import BMI270_CRT, CLUBS, GOLFERS, MOUNTS, SensorSetup
from swingsim.imu import simulate_imu
from swingsim.kinematics import simulate_nonswing, simulate_swing
from swingsim.lifecycle import (CLASSES, END_REASONS, LifecycleCapture, LifecycleConfig, analyze_window,
                                capture_stream, window_recording)
from swingsim.lc_scenarios import address_creep, concat, cut, forward_press, keep_moving, steady_turning, top_pause
from swingsim.scenarios import golfer_swing, jitter

SETUP = SensorSetup(imu=BMI270_CRT, odr_hz=1600, mount=MOUNTS["shaft60"], mount_cal_residual_deg=0.7)
KW = dict(sat_reconstruct=True, speed_method="omega", club_lever=True,
          impact_jerk_g_per_ms=6.0, impact_gyro_drop_dps_per_ms=80.0)   # the firmware's v0.3 settings
SWINGS = ("full_swing", "partial_swing", "putt")


def _sim(sw, seed=3, setup=SETUP):
    tr = simulate_swing(sw, setup.mount, seed=seed)
    return tr, simulate_imu(tr, setup, seed=seed + 1)


def _run(rec, club="driver", manual=None):
    """Capture + analyse every window. Returns [(window, record)]."""
    cfg = LifecycleConfig.for_club(CLUBS[club].putter, fs=rec.fs)   # the measured rate, as on the device
    acfg = AnalysisConfig.for_mode(CLUBS[club], SETUP.mount, **KW)
    wins = capture_stream(rec, cfg, manual=manual)
    return [(w, analyze_window(window_recording(w, rec), w, acfg, cfg)) for w in wins]


# ------------------------------------------------------------------ full swings
@pytest.mark.parametrize("golfer,club", [("beginner", "driver"), ("male_avg", "driver"), ("scratch", "driver"),
                                         ("male_avg", "7iron"), ("male_avg", "putter")])
def test_one_window_per_swing_with_every_p0_metric(golfer, club):
    tr, rec = _sim(golfer_swing(golfer, club))
    out = _run(rec, club)
    assert len(out) == 1
    w, r = out[0]
    assert w.reason == "finish" and w.downswing
    assert r["cls"] == ("putt" if club == "putter" else "full_swing")
    assert r["cls_conf"] in ("high", "medium") and r["address"] == "still"
    m = r["metrics"]
    for k in ("backswing_s", "downswing_s", "tempo_ratio", "follow_through_s", "total_s", "peak_rate_dps"):
        assert m[k]["status"] != "unavailable", k
    assert abs(m["backswing_s"]["v"] - tr.metrics["backswing_s"]) < 0.010
    assert abs(m["downswing_s"]["v"] - tr.metrics["downswing_s"]) < 0.010
    assert m["downswing_s"]["endpoint"] == "contact" and r["events"]["contact"]["t"] is not None
    ev = r["events"]
    assert ev["onset"]["t"] < ev["top"]["t"] < ev["contact"]["t"] < ev["finish"]["t"]
    assert m["total_s"]["v"] == pytest.approx(ev["finish"]["t"] - ev["onset"]["t"], abs=1e-4)
    assert m["follow_through_s"]["v"] > 0.1
    json.dumps(r)                                      # the record is plain JSON


def test_tempo_accuracy_unchanged_by_the_relaxed_address():
    """PR-1 on the lifecycle path, and the same answer as the v0.3 path when the address is still."""
    rows = []
    for seed in range(8):
        sw = jitter(golfer_swing("male_avg", "driver"), np.random.default_rng(seed))
        tr, rec = _sim(sw, seed=seed)
        out = _run(rec)
        assert len(out) == 1 and out[0][1]["cls"] == "full_swing"
        m = out[0][1]["metrics"]
        v03 = [x for x in analyze(rec, AnalysisConfig.for_mode(CLUBS["driver"], SETUP.mount, **KW)) if x.ok][0]
        rows.append((m["backswing_s"]["v"] - tr.metrics["backswing_s"], m["downswing_s"]["v"] - tr.metrics["downswing_s"],
                     m["tempo_ratio"]["v"] - tr.metrics["tempo_ratio"], m["tempo_ratio"]["v"] - v03.metrics["tempo_ratio"]))
    e = np.abs(np.array(rows))
    p95 = np.percentile(e, 95, axis=0)
    assert p95[0] <= 0.010 and p95[1] <= 0.010 and p95[2] <= 0.10     # PR-1
    assert p95[3] <= 0.02


def test_practice_swing_has_no_contact_and_says_why():
    _, rec = _sim(GOLFERS["male_avg"].with_(ball=False))
    (w, r), = _run(rec)
    assert r["cls"] == "full_swing"
    c = r["events"]["contact"]
    assert c["t"] is None and c["conf"] is None and "no shock" in c["reason"]
    m = r["metrics"]
    assert m["downswing_s"]["endpoint"] == "passage" and m["tempo_ratio"]["endpoint"] == "passage"
    assert m["follow_through_s"]["status"] == "measured"


# ------------------------------------------------------------------ pauses, presses, address
@pytest.mark.parametrize("seed,pause_s", [(3, 0.8), (12, 0.8), (12, 0.4), (20, 1.0)])
def test_pause_at_the_top_stays_one_swing(seed, pause_s):
    """Longer than finish_s, shorter than pause_max_s: the capture must not end the window, and
    the analyser must not take the pause for a new address (seed 12 did, before the analysis
    was anchored at the capture's onset)."""
    rng = np.random.default_rng(seed)
    tr, rec = _sim(GOLFERS["male_avg"], seed=seed)
    rec = top_pause(tr, rec, pause_s, rng)
    (w, r), = _run(rec)
    assert w.reason == "finish" and r["cls"] == "full_swing"
    assert abs(r["metrics"]["downswing_s"]["v"] - tr.metrics["downswing_s"]) < 0.010
    assert abs(r["metrics"]["backswing_s"]["v"] - tr.metrics["backswing_s"] - pause_s) < 0.015


def test_forward_press_then_pause_at_the_top():
    """A press reverses the direction before the takeaway: it must not count as the downswing,
    or the pause at the top would end the window there."""
    rng = np.random.default_rng(1)
    tr, rec = _sim(GOLFERS["male_avg"])
    rec = top_pause(tr, rec, 0.6, rng)
    rec = forward_press(tr, rec, rng)
    out = _run(rec)
    assert len(out) == 1
    w, r = out[0]
    assert w.reason == "finish" and r["cls"] == "full_swing"
    assert abs(r["metrics"]["downswing_s"]["v"] - tr.metrics["downswing_s"]) < 0.010


def test_swing_without_a_still_address_is_kept_with_low_confidence():
    tr, rec = _sim(GOLFERS["male_avg"].with_(address_s=0.12))
    (w, r), = _run(rec)
    assert r["cls"] == "full_swing" and r["address"] == "weak" and r["cls_conf"] == "low"
    assert r["events"]["top"]["conf"] == "low"
    assert abs(r["metrics"]["tempo_ratio"]["v"] - tr.metrics["tempo_ratio"]) <= 0.10


def test_waggle_then_swing():
    tr, rec = _sim(GOLFERS["male_avg"].with_(waggle=True))
    out = _run(rec)
    assert [r["cls"] for _, r in out] == ["handling", "full_swing"]
    assert out[0][0].reason == "stopped" and out[0][1]["cls_reason"]


# ------------------------------------------------------------------ non-swings
@pytest.mark.parametrize("kind", ["waggle", "half_motion", "ground_tap", "walk"])
def test_non_swings_are_never_counted(kind):
    for seed in range(4):
        tr = simulate_nonswing(kind, "driver", SETUP.mount, seed=seed)
        rec = simulate_imu(tr, SETUP, seed=seed + 1)
        for w, r in _run(rec):
            assert r["cls"] not in SWINGS, f"{kind} seed {seed}: {r['cls']}"
            assert r["cls"] in CLASSES and w.reason in END_REASONS
            assert r["cls_reason"]                     # every reject says why
            assert r["metrics"]["tempo_ratio"]["status"] == "unavailable"


# ------------------------------------------------------------------ repeats and timeout
def test_two_quick_swings_are_both_kept():
    _, rec1 = _sim(GOLFERS["male_avg"], seed=5)
    (w1, _), = _run(rec1)
    q = (w1.k0 - int(rec1.k[0])) + w1.finish           # stream index where the finish rest begins
    rec1 = cut(rec1, 0, q + int(0.30 * rec1.fs))        # the next takeaway starts 0.3 s into the rest
    _, rec2 = _sim(GOLFERS["male_avg"].with_(address_s=0.05), seed=7)
    out = _run(concat(rec1, rec2))
    assert [w.reason for w, _ in out] == ["split", "finish"]
    assert [r["cls"] for _, r in out] == ["full_swing", "full_swing"]


def test_timeout_keeps_the_data_and_rearms_after_a_rest():
    rng = np.random.default_rng(2)
    _, rec = _sim(GOLFERS["male_avg"], seed=9)
    fs = rec.fs
    moving = steady_turning(rec, 10.0, rng)              # 10 s of slow turning, never at rest
    out = _run(concat(moving, rec))
    assert [w.reason for w, _ in out] == ["timeout", "finish"]
    w0, r0 = out[0]
    assert len(w0.k) == pytest.approx((1.5 + 8.0) * fs, abs=2)
    assert r0["cls"] == "timeout" and r0["events"]["finish"]["reason"].startswith("timeout")
    assert out[1][1]["cls"] == "full_swing"


# ------------------------------------------------------------------ lc-0.2 (docs/10 §11)
def test_swing_without_a_finish_rest_ends_after_the_follow_through():
    """The user's recorded swings never came to rest afterwards: the window ends follow_max_s after
    the downswing ("follow"), not at the 8 s timeout, and the capture waits for a rest before
    it arms again."""
    tr, rec = _sim(GOLFERS["male_avg"], seed=5)
    (w0, _), = _run(rec)
    moving = keep_moving(rec, (w0.k0 - int(rec.k[0])) + w0.finish, 4.0, np.random.default_rng(4))
    _, rec2 = _sim(GOLFERS["male_avg"], seed=7)
    out = _run(concat(moving, rec2))
    assert [w.reason for w, _ in out] == ["follow", "finish"]
    assert [r["cls"] for _, r in out] == ["full_swing", "full_swing"]
    w, r = out[0]
    cfg = LifecycleConfig()
    t_end = len(w.k) / rec.fs
    assert r["events"]["top"]["t"] + 0.5 * cfg.follow_max_s < t_end < r["events"]["passage"]["t"] + cfg.follow_max_s
    assert r["events"]["finish"]["t"] is None and "no rest within 2 s" in r["events"]["finish"]["reason"]
    assert abs(r["metrics"]["tempo_ratio"]["v"] - tr.metrics["tempo_ratio"]) <= 0.10
    assert r["metrics"]["follow_through_s"]["status"] == "unavailable"


def test_moving_address_uses_zero_gyro_bias():
    """3 of the user's 5 addresses crept at 10-20 deg/s: the mean rate there is motion, not the
    gyro bias (< 0.5 deg/s), so the analysis uses zero."""
    tr, rec = _sim(GOLFERS["male_avg"])
    (_, r), = _run(rec)
    assert not r["v03"]["frame"]["bias_zero"]
    (_, r), = _run(address_creep(tr, rec, np.random.default_rng(6)))
    assert r["cls"] == "full_swing" and r["v03"]["frame"]["bias_zero"]
    assert abs(r["metrics"]["tempo_ratio"]["v"] - tr.metrics["tempo_ratio"]) <= 0.10


@pytest.mark.parametrize("dps,ready", [(20.0, True), (35.0, False)])
def test_ready_display_allows_a_slight_creep(dps, ready):
    cfg = LifecycleConfig()
    cap = LifecycleCapture(cfg)
    c = round(dps * cfg.gyro_lsb_per_dps)
    for k in range(int(0.4 * cfg.fs)):
        cap.push(k, [0, c, 0, 0, 0, 2048])
    assert cap.is_ready == ready


# ------------------------------------------------------------------ data quality
def test_clipping_is_reported_by_phase():
    _, rec = _sim(GOLFERS["tour"])
    (w, r), = _run(rec)
    assert r["cls"] == "full_swing"
    clip = r["clip"]
    assert set(clip) == {"address", "backswing", "downswing", "follow_through", "finish"}
    assert sum(clip["address"]) == 0 and sum(clip["backswing"][:3]) == 0
    assert sum(clip["downswing"][:3]) > 0               # the gyro clips near impact on the tour swing
    assert any(r["metrics"]["peak_rate_axes_dps"]["clipped"])


def test_fifo_gap_is_reported():
    sw = GOLFERS["male_avg"]
    tr, rec = _sim(sw, setup=SETUP.with_(fifo_gap_s=0.12, fifo_gap_at_s=sw.backswing_s + 0.1))
    out = _run(rec)
    swings = [r for _, r in out if r["cls"] in SWINGS]
    assert len(swings) == 1
    r = swings[0]
    assert r["loss"]["gaps"] == 1 and r["loss"]["lost"] > 0 and r["cls_conf"] != "high"


# ------------------------------------------------------------------ manual record
def test_manual_window_records_the_requested_time():
    tr, rec = _sim(GOLFERS["male_avg"])
    at = 200
    out = _run(rec, manual={at: 3.5})
    assert len(out) == 1                               # the automatic capture is paused meanwhile
    w, r = out[0]
    assert w.reason == "manual" and w.k0 == int(rec.k[0])
    assert len(w.k) == at + round(3.5 * rec.fs)        # pre-roll (clipped at the stream start) + 3.5 s
    assert r["cls"] == "full_swing" and r["end"] == "manual"


def test_manual_window_without_motion():
    _, rec = _sim(GOLFERS["male_avg"])
    rec = cut(rec, 0, int(1.4 * rec.fs))               # the address only
    (w, r), = _run(rec, manual={10: 1.0})
    assert r["cls"] == "no_motion" and r["events"]["onset"]["t"] is None


def test_ring_holds_preroll_timeout_and_postroll():
    cfg = LifecycleConfig()
    cap = LifecycleCapture(cfg)
    assert cap.cap >= int((cfg.preroll_s + cfg.timeout_s + cfg.postroll_s) * cfg.fs)
    assert not cap.is_ready
    for k in range(int(0.4 * cfg.fs)):
        cap.push(k, [0, 0, 0, 0, 0, 2048])
    assert cap.is_ready

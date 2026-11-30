"""Scenario matrix and Monte-Carlo runner."""
from __future__ import annotations

import os
from concurrent.futures import ProcessPoolExecutor
from dataclasses import dataclass, field

import numpy as np

from .analysis import AnalysisConfig, analyze
from .config import CLUB_SPEED_FACTOR, CLUBS, GOLFERS, PUTT, SensorSetup, Swing
from .imu import simulate_imu
from .kinematics import simulate_nonswing, simulate_swing


@dataclass(frozen=True)
class Design:
    name: str
    setup: SensorSetup
    analysis_kw: dict = field(default_factory=dict)

    def __hash__(self):
        return hash(self.name)


def golfer_swing(golfer: str, club: str) -> Swing:
    if club == "putter":
        return PUTT
    sw = GOLFERS[golfer]
    if club == "driver":
        return sw
    f = CLUB_SPEED_FACTOR[club]
    return sw.with_(club=club, head_speed_mph=sw.head_speed_mph * f,
                    club_top_deg=sw.club_top_deg - 15, finish_deg=sw.finish_deg - 20,
                    roll_rate_impact_dps=sw.roll_rate_impact_dps * 0.9,
                    hub_shift_m=sw.hub_shift_m * 0.8)


def jitter(sw: Swing, rng: np.random.Generator) -> Swing:
    """Swing-to-swing variation of one golfer."""
    putt = sw.club == "putter"
    return sw.with_(
        head_speed_mph=sw.head_speed_mph * (1 + rng.normal(0, 0.03)),
        backswing_s=sw.backswing_s * (1 + rng.normal(0, 0.05)),
        downswing_s=sw.downswing_s * (1 + rng.normal(0, 0.04)),
        club_top_deg=sw.club_top_deg * (1 + rng.normal(0, 0.04)),
        wrist_cock_deg=max(0.0, sw.wrist_cock_deg + (rng.normal(0, 5) if sw.wrist_cock_deg else 0)),
        face_impact_open_deg=sw.face_impact_open_deg + rng.normal(0, 1.0 if putt else 3.0),
        roll_rate_impact_dps=sw.roll_rate_impact_dps * (1 + rng.normal(0, 0.15)),
        address_s=sw.address_s + rng.uniform(-0.3, 0.5),
    )


METRIC_KEYS = ["backswing_s", "downswing_s", "tempo_ratio", "backswing_deg",
               "head_speed_mph", "head_speed_omega_mph", "head_speed_rigid_mph",
               "hand_speed_mps", "club_rate_impact_dps", "roll_rate_impact_dps",
               "face_twist_open_deg", "face_angle_open_deg", "shaft_angle_address_deg",
               "peak_before_impact_ms"]


def run_swing(job) -> dict:
    golfer, club, design, seed, variant = job
    rng = np.random.default_rng(seed)
    sw = jitter(golfer_swing(golfer, club), rng)
    if variant == "practice":
        sw = sw.with_(ball=False)
    elif variant == "waggle":
        sw = sw.with_(waggle=True)
    setup = design.setup
    if variant == "fifo_gap":
        setup = setup.with_(fifo_gap_s=0.12, fifo_gap_at_s=sw.backswing_s + 0.1)
    truth = simulate_swing(sw, setup.mount, seed=seed)
    rec = simulate_imu(truth, setup, seed=seed + 7919)
    cfg = AnalysisConfig.for_mode(CLUBS[sw.club], setup.mount, **design.analysis_kw)
    results = analyze(rec, cfg)
    oks = [r for r in results if r.ok]
    row = dict(golfer=golfer, club=club, design=design.name, seed=seed, variant=variant,
               truth_speed_mph=truth.metrics["head_speed_mph"],
               n_ok=len(oks), detected=len(oks) >= 1,
               reasons=";".join(r.reason for r in results if not r.ok))
    for k in METRIC_KEYS:
        tk = "head_speed_mph" if k.startswith("head_speed") else k
        row[f"true_{k}"] = truth.metrics.get(tk, np.nan)
    if not oks:
        return row
    r = oks[0]
    ev = {k: rec.to_truth_time(v) for k, v in r.events.items()}
    row["err_start_ms"] = (ev["t_start"] - truth.events["t_start"]) * 1000
    row["err_top_ms"] = (ev["t_top"] - truth.events["t_top"]) * 1000
    row["err_impact_ms"] = (ev["t_impact"] - truth.events["t_impact"]) * 1000
    for k in METRIC_KEYS:
        row[f"est_{k}"] = r.metrics[k]
        tv = row[f"true_{k}"]
        if k.startswith("head_speed"):
            row[f"err_{k}"] = (r.metrics[k] / tv - 1) * 100       # %
        elif k in ("backswing_s", "downswing_s"):
            row[f"err_{k}"] = (r.metrics[k] - tv) * 1000           # ms
        elif k == "club_rate_impact_dps":
            row[f"err_{k}"] = (r.metrics[k] / tv - 1) * 100        # %
        else:
            row[f"err_{k}"] = r.metrics[k] - tv
    row["impact_detected"] = r.metrics["impact"]
    row.update({f"q_{k}": v for k, v in r.quality.items() if k != "bias_dps"})
    return row


def run_nonswing(job) -> dict:
    kind, club, design, seed = job
    truth = simulate_nonswing(kind, club, design.setup.mount, seed=seed)
    rec = simulate_imu(truth, design.setup, seed=seed + 7919)
    cfg = AnalysisConfig.for_mode(CLUBS[club], design.setup.mount, **design.analysis_kw)
    results = analyze(rec, cfg)
    oks = [r for r in results if r.ok]
    return dict(golfer="-", club=club, design=design.name, seed=seed, variant=f"nonswing:{kind}",
                n_ok=len(oks), detected=len(oks) >= 1,
                reasons=";".join(r.reason for r in results if not r.ok))


def _dispatch(job):
    return run_nonswing(job[1:]) if job[0] == "nonswing" else run_swing(job[1:])


def run_jobs(jobs, workers: int | None = None) -> list[dict]:
    workers = workers or max(1, (os.cpu_count() or 2) - 1)
    if workers == 1:
        return [_dispatch(j) for j in jobs]
    with ProcessPoolExecutor(max_workers=workers) as ex:
        return list(ex.map(_dispatch, jobs, chunksize=8))


# ------------------------------------------------------------------ statistics
def stats(values) -> dict:
    v = np.asarray([x for x in values if x is not None and np.isfinite(x)], float)
    if len(v) == 0:
        return dict(n=0, bias=np.nan, sd=np.nan, p95=np.nan, max=np.nan)
    return dict(n=len(v), bias=float(v.mean()), sd=float(v.std(ddof=1)) if len(v) > 1 else 0.0,
                p95=float(np.percentile(np.abs(v), 95)), max=float(np.abs(v).max()))

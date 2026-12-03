"""Demo club traces for the app's 3D swing view (docs/09 step F).

The demo golfer of export_progress.py (session 8 skill) swings a driver and putts; each swing
runs through the swing model -> BMI270 model -> v0.3 analysis -> club_trace(), and is written in
the stick's {"t":"trace"} format plus its events on the same time base. The app gives each live
demo swing one of these traces (by club), so Demo mode shows the 3D card.

Writes web/demo_traces.json: {"full": [trace...], "putt": [trace...]}, where trace =
{"t0", "dt", "n", "q" (base64 int16 LE w x y z), "ev": {"onset", "top", "impact", "finish"}}.

    python export_demo_traces.py
"""
from __future__ import annotations

import json
from pathlib import Path

import numpy as np

from export_demo import KW, SETUP
from export_progress import driver_swing, putt_swing, skill
from swingsim.analysis import AnalysisConfig, analyze, club_trace, trace_message
from swingsim.config import CLUBS
from swingsim.imu import simulate_imu
from swingsim.kinematics import simulate_swing

OUT = Path(__file__).resolve().parents[1] / "web" / "demo_traces.json"
N_FULL, N_PUTT = 5, 3


def one(sw, rng):
    tr = simulate_swing(sw, SETUP.mount, seed=int(rng.integers(1e9)))
    rec = simulate_imu(tr, SETUP, seed=int(rng.integers(1e9)))
    cfg = AnalysisConfig.for_mode(CLUBS[sw.club], SETUP.mount, **KW)
    res = [r for r in analyze(rec, cfg) if r.ok]
    if not res:
        return None
    r = res[0]
    m = trace_message(0, club_trace(rec, cfg, r))
    e = r.events
    return dict(t0=m["t0"], dt=m["dt"], n=m["n"], q=m["q"],
                ev=dict(onset=round(e["t_start"], 4), top=round(e["t_top"], 4),
                        impact=round(e["t_impact"], 4), finish=round(e["t_finish"], 4)))


def main():
    rng = np.random.default_rng(20261203)
    s = skill(7)
    out = {"full": [], "putt": []}
    while len(out["full"]) < N_FULL:
        t = one(driver_swing(s, rng), rng)
        if t:
            out["full"].append(t)
    while len(out["putt"]) < N_PUTT:
        t = one(putt_swing(s, rng), rng)
        if t:
            out["putt"].append(t)
    OUT.write_text(json.dumps(out, separators=(",", ":")) + "\n")
    print(f"wrote {OUT} ({OUT.stat().st_size} bytes): "
          f"{[t['n'] for t in out['full']]} full, {[t['n'] for t in out['putt']]} putt points")


if __name__ == "__main__":
    main()

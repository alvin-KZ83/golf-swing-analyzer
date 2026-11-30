"""Part 2 test data: a simulated beginner improving over 8 weekly sessions.

Skill s goes 0 -> 1 (fast at first, then slower). With skill:
  * mean tempo moves toward 3 : 1 (putts toward 2 : 1),
  * swing-to-swing spread of tempo, face and speed shrinks,
  * speed and backswing length grow.
Every swing runs through the full Part 1 chain (swing model -> BMI270 model ->
v0.3 analysis), so records carry real measurement noise and quality flags.

Writes web/demo_history.json:
  {"sessions": [{"id", "start", "label"}], "swings": [record + "session"]}

    python export_progress.py
"""
from __future__ import annotations

import json
from pathlib import Path

import numpy as np

from export_demo import KW, SETUP, record
from swingsim.analysis import AnalysisConfig, analyze
from swingsim.config import CLUBS, GOLFERS, PUTT
from swingsim.imu import simulate_imu
from swingsim.kinematics import simulate_swing

OUT = Path(__file__).resolve().parents[1] / "web" / "demo_history.json"
N_SESSIONS = 8
N_DRIVER, N_PUTT = 28, 12
START = 1791363600  # 2026-10-07, weekly sessions (demo only)


def skill(k: int) -> float:
    return 1 - np.exp(-k / 3.0) if k else 0.0


def lerp(a, b, s):
    return a + (b - a) * s


def driver_swing(s: float, rng):
    base = GOLFERS["beginner"]
    back = lerp(1.12, 0.92, s) * (1 + rng.normal(0, lerp(0.10, 0.035, s)))
    down = lerp(0.42, 0.31, s) * (1 + rng.normal(0, lerp(0.07, 0.025, s)))
    return base.with_(
        head_speed_mph=lerp(62, 78, s) * (1 + rng.normal(0, lerp(0.05, 0.02, s))),
        backswing_s=back, downswing_s=down,
        club_top_deg=lerp(195, 240, s) * (1 + rng.normal(0, 0.04)),
        face_impact_open_deg=lerp(4.0, 0.8, s) + rng.normal(0, lerp(5.0, 1.8, s)),
        roll_rate_impact_dps=lerp(600, 900, s) * (1 + rng.normal(0, 0.15)),
        address_s=1.5 + rng.uniform(-0.3, 0.6),
        ball=rng.random() > 0.08,
    )


def putt_swing(s: float, rng):
    back = lerp(0.56, 0.62, s) * (1 + rng.normal(0, lerp(0.09, 0.035, s)))
    down = lerp(0.33, 0.31, s) * (1 + rng.normal(0, lerp(0.07, 0.03, s)))
    return PUTT.with_(
        backswing_s=back, downswing_s=down,
        club_top_deg=PUTT.club_top_deg * (1 + rng.normal(0, 0.1)),
        face_impact_open_deg=lerp(1.5, 0.2, s) + rng.normal(0, lerp(2.0, 0.7, s)),
        address_s=1.5 + rng.uniform(-0.3, 0.6),
    )


def run(sw, rng):
    tr = simulate_swing(sw, SETUP.mount, seed=int(rng.integers(1e9)))
    rec = simulate_imu(tr, SETUP, seed=int(rng.integers(1e9)))
    res = [r for r in analyze(rec, AnalysisConfig.for_mode(CLUBS[sw.club], SETUP.mount, **KW)) if r.ok]
    if not res:
        return None
    res[0].metrics["_true_mph"] = tr.metrics["head_speed_mph"]
    return res[0]


def main():
    rng = np.random.default_rng(8)
    sessions, swings, rid = [], [], 1
    for k in range(N_SESSIONS):
        s = skill(k)
        start = START + k * 7 * 86400
        sid = f"s-{start * 1000}"
        sessions.append({"id": sid, "start": start, "label": f"Session {k + 1}"})
        ts = start
        for club, n, make in (("driver", N_DRIVER, driver_swing), ("putter", N_PUTT, putt_swing)):
            for _ in range(n):
                r = run(make(s, rng), rng)
                if r is None:
                    continue
                rec = record(r, rid, ts, club, "putt" if club == "putter" else "full")
                rec["session"] = sid
                swings.append(rec)
                rid += 1
                ts += int(rng.integers(25, 60))
        tr = [x["tempo"]["ratio"] for x in swings if x["session"] == sid and x["club"] == "driver"]
        print(f"session {k + 1}: skill {s:.2f}  driver tempo {np.mean(tr):.2f} +- {np.std(tr, ddof=1):.2f}"
              f"  ({len([x for x in swings if x['session'] == sid])} swings)")
    OUT.write_text(json.dumps({"sessions": sessions, "swings": swings}), encoding="utf-8")
    print(f"{len(swings)} swings -> {OUT}")


if __name__ == "__main__":
    main()

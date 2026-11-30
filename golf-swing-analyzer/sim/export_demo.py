"""Simulate a practice session and write web/demo_swings.json.

Each entry is a swing record exactly as the firmware sends it (schema 1,
docs/03_interfaces.md section 5; same fields and rounding as
firmware/lib/swing_core/swing_json.cpp), so the web app's demo mode exercises the
real message path.

    python export_demo.py
"""
from __future__ import annotations

import json
from pathlib import Path

import numpy as np

from swingsim.analysis import AnalysisConfig, analyze
from swingsim.config import BMI270_CRT, CLUBS, MOUNTS, SensorSetup
from swingsim.imu import simulate_imu
from swingsim.kinematics import simulate_swing
from swingsim.scenarios import golfer_swing, jitter

OUT = Path(__file__).resolve().parents[1] / "web" / "demo_swings.json"
SETUP = SensorSetup(imu=BMI270_CRT, odr_hz=1600, mount=MOUNTS["shaft60"], mount_cal_residual_deg=0.7)
KW = dict(sat_reconstruct=True, speed_method="omega", club_lever=True,
          impact_jerk_g_per_ms=6.0, impact_gyro_drop_dps_per_ms=80.0)
T0 = 1795849200  # 2026-11-28 10:00 local-ish, demo only


def record(r, rid, ts, club, mode):
    m, q = r.metrics, r.quality
    return {
        "t": "swing", "schema": 1, "id": rid, "ts": ts, "club": club, "mode": mode, "hand": "R",
        "tempo": {"back_s": round(m["backswing_s"], 3), "down_s": round(m["downswing_s"], 3),
                  "ratio": round(m["tempo_ratio"], 2)},
        "backswing_deg": round(m["backswing_deg"], 1),
        "speed": {"head_mph": round(m["head_speed_mph"], 1),
                  "head_omega_mph": round(m["head_speed_omega_mph"], 1),
                  "club_impact_dps": round(m["club_rate_impact_dps"]),
                  "club_peak_dps": round(m["club_rate_peak_dps"]),
                  "peak_before_ms": round(m["peak_before_impact_ms"])},
        "face": {"angle_deg": round(m["face_angle_open_deg"], 1),
                 "twist_deg": round(m["face_twist_open_deg"], 1),
                 "closure_dps": round(m["roll_rate_impact_dps"])},
        "address": {"shaft_deg": round(m["shaft_angle_address_deg"], 1)},
        "impact": bool(m["impact"]),
        "quality": {"gyro_sat_ms": round(q["gyro_saturated_ms"], 1),
                    "gyro_unrec_ms": round(q["gyro_unrecovered_ms"], 1),
                    "acc_sat_ms": round(q["accel_saturated_ms"], 1), "gaps": q["gaps"],
                    "still_s": round(q["still_s"], 2), "conf": q["confidence"]},
        # demo-only truth, so the app's speed-calibration panel has "launch monitor" values
        "demo_true_mph": round(m.get("_true_mph", 0.0), 1),
    }


def main():
    rng = np.random.default_rng(2026)
    plan = [("female_15hcp", "driver", 14), ("female_15hcp", "7iron", 8), ("male_avg", "putter", 8)]
    out, rid, ts = [], 1, T0
    for golfer, club, n in plan:
        mode = "putt" if club == "putter" else "full"
        for i in range(n):
            sw = jitter(golfer_swing(golfer, club), rng)
            if club != "putter" and i == 5:
                sw = sw.with_(ball=False)  # one practice swing in the set
            tr = simulate_swing(sw, SETUP.mount, seed=int(rng.integers(1e9)))
            rec = simulate_imu(tr, SETUP, seed=int(rng.integers(1e9)))
            res = [r for r in analyze(rec, AnalysisConfig.for_mode(CLUBS[club], SETUP.mount, **KW)) if r.ok]
            if not res:
                continue
            r = res[0]
            r.metrics["_true_mph"] = tr.metrics["head_speed_mph"]
            out.append(record(r, rid, ts, club, mode))
            rid += 1
            ts += int(rng.integers(25, 55))
        ts += 120
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(out, indent=1), encoding="utf-8")
    print(f"{len(out)} demo swings -> {OUT}")


if __name__ == "__main__":
    main()

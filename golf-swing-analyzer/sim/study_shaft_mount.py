"""Iteration 3 study: StickS3 clamped on the shaft directly below the grip.

Compares mount roll angles, the v0.3 accelerometer lever-arm reconstruction,
and the two speed methods, and writes results/shaft_study.md.

    python study_shaft_mount.py --n 20
"""
from __future__ import annotations

import argparse
import time
from collections import defaultdict
from pathlib import Path

import numpy as np

from swingsim.config import BMI270_CRT, LSM6DSV320X, MOUNTS, SensorSetup
from swingsim.scenarios import Design, run_jobs, stats

OUT = Path(__file__).parent / "results"
PAIRS = [("beginner", "driver"), ("female_15hcp", "driver"), ("male_avg", "driver"),
         ("scratch", "driver"), ("tour", "driver"), ("male_avg", "7iron"), ("male_avg", "putter")]


def design(mount, acc_rec, imu=BMI270_CRT, name=None):
    return Design(name or f"{mount}{' +accfix' if acc_rec else ''}{'' if imu is BMI270_CRT else ' ' + imu.name}",
                  SensorSetup(imu=imu, odr_hz=1600, mount=MOUNTS[mount], mount_cal_residual_deg=0.7),
                  dict(sat_reconstruct=True, speed_method="rigid", acc_reconstruct=acc_rec))


V03_KW = dict(sat_reconstruct=True, speed_method="omega", club_lever=True,
              impact_jerk_g_per_ms=6.0, impact_gyro_drop_dps_per_ms=80.0)


def v03(mount, imu=BMI270_CRT, speed="omega"):
    kw = dict(V03_KW, speed_method=speed)
    return Design(f"v0.3 {mount} {speed}{'' if imu is BMI270_CRT else ' ' + imu.name}",
                  SensorSetup(imu=imu, odr_hz=1600, mount=MOUNTS[mount], mount_cal_residual_deg=0.7),
                  kw)


DESIGNS = [design("butt60", False, name="v0.2 butt60 (reference)"),
           design("shaft", False), design("shaft", True),
           design("shaft45", True), design("shaft60", False), design("shaft60", True),
           design("shaft90", True),
           design("shaft60", False, LSM6DSV320X), design("shaft60", True, LSM6DSV320X),
           # v0.3 candidates: new impact detector + per-club omega speed
           v03("shaft"), v03("shaft30"), v03("shaft45"), v03("shaft60"), v03("shaft90"),
           v03("shaft60", LSM6DSV320X, "rigid")]

COLS = [("err_head_speed_rigid_mph", "speed rigid %"), ("err_head_speed_omega_mph", "speed omega %"),
        ("err_hand_speed_mps", "hand speed m/s"), ("err_face_angle_open_deg", "face deg"),
        ("err_downswing_s", "Td ms"), ("err_impact_ms", "impact ms")]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--n", type=int, default=20)
    n = ap.parse_args().n
    jobs = []
    for d in DESIGNS:
        for gi, (g, c) in enumerate(PAIRS):
            for i in range(n):
                jobs.append(("swing", g, c, d, 300 + 1000 * gi + i, "normal"))
    t0 = time.time()
    rows = run_jobs(jobs)
    print(f"{len(rows)} runs in {time.time() - t0:.0f} s")
    grp = defaultdict(list)
    for r in rows:
        grp[(r["design"], r["golfer"], r["club"])].append(r)
    lines = ["# Shaft-mount study (iteration 3)", "",
             f"{n} swings per cell; cells show **bias / p95 |error|**; "
             "acc sat = mean clipped accelerometer time per swing (takeaway to impact).", "",
             "| design | golfer | club | detect | impact found | acc sat (ms) | gyro unrec | "
             + " | ".join(c[1] for c in COLS) + " |",
             "|" + "---|" * (7 + len(COLS))]
    for d in DESIGNS:
        for g, c in PAIRS:
            rs = grp[(d.name, g, c)]
            ok = [r for r in rs if r["detected"]]
            det = len(ok) / len(rs) * 100
            imp = np.mean([r.get("impact_detected", False) for r in ok]) * 100 if ok else 0
            asat = np.mean([r.get("q_accel_saturated_ms", 0) for r in ok]) if ok else 0
            gun = np.mean([r.get("q_gyro_unrecovered_ms", 0) > 0 for r in ok]) * 100 if ok else 0
            cells = []
            for col, _ in COLS:
                s = stats([r.get(col, np.nan) for r in ok])
                cells.append(f"{s['bias']:.1f} / {s['p95']:.1f}")
            lines.append(f"| {d.name} | {g} | {c} | {det:.0f}% | {imp:.0f}% | {asat:.0f} | {gun:.0f}% | "
                         + " | ".join(cells) + " |")
    (OUT / "shaft_study.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    print("\n".join(lines))


if __name__ == "__main__":
    main()

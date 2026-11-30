"""Export simulator recordings as test vectors for the C++ port (SR-8).

Writes firmware/test_host/vectors/<case>.txt (raw IMU counts + config) and
<case>.expected.json (results of the Python reference analysis).

    python export_vectors.py
"""
from __future__ import annotations

import json
from pathlib import Path

import numpy as np

from swingsim.analysis import AnalysisConfig, analyze
from swingsim.config import BMI270_CRT, CLUBS, MOUNTS, SensorSetup
from swingsim.imu import simulate_imu
from swingsim.kinematics import simulate_nonswing, simulate_swing
from swingsim.scenarios import golfer_swing, jitter

OUT = Path(__file__).resolve().parents[1] / "firmware" / "test_host" / "vec"

# v0.3 device design: shaft clamp directly below the grip, 60 deg roll
V03 = SensorSetup(imu=BMI270_CRT, odr_hz=1600, mount=MOUNTS["shaft60"], mount_cal_residual_deg=0.7)
V03_KW = dict(sat_reconstruct=True, speed_method="omega", club_lever=True,
              impact_jerk_g_per_ms=6.0, impact_gyro_drop_dps_per_ms=80.0)
# older configurations keep the rigid-body and no-reconstruction code paths covered
V02 = SensorSetup(imu=BMI270_CRT, odr_hz=1600, mount=MOUNTS["butt60"], mount_cal_residual_deg=0.7)
V02_KW = dict(sat_reconstruct=True, speed_method="rigid")
V01 = SensorSetup(imu=BMI270_CRT, odr_hz=1600, mount=MOUNTS["butt"])

CASES = [  # name, golfer, club, setup, analysis kwargs, variant, seed
    ("avg_drv", "male_avg", "driver", V03, V03_KW, "normal", 1),
    ("beg_drv", "beginner", "driver", V03, V03_KW, "normal", 2),
    ("fem_7i", "female_15hcp", "7iron", V03, V03_KW, "normal", 3),
    ("scr_drv", "scratch", "driver", V03, V03_KW, "normal", 4),
    ("tour_drv", "tour", "driver", V03, V03_KW, "normal", 5),
    ("avg_wdg", "male_avg", "wedge", V03, V03_KW, "normal", 13),
    ("putt", "male_avg", "putter", V03, V03_KW, "normal", 7),
    ("practice", "male_avg", "driver", V03, V03_KW, "practice", 8),
    ("waggle", "male_avg", "driver", V03, V03_KW, "waggle", 9),
    ("gap", "male_avg", "driver", V03, V03_KW, "fifo_gap", 10),
    ("ns_walk", None, "driver", V03, V03_KW, "walk", 11),
    ("ns_half", None, "driver", V03, V03_KW, "half_motion", 12),
    ("v02_rigid", "scratch", "driver", V02, V02_KW, "normal", 14),
    ("v01_omega", "tour", "driver", V01, dict(), "normal", 6),
]


def result_dict(r):
    d = dict(ok=r.ok, reason=r.reason)
    if r.ok:
        d.update(events=r.events, metrics=r.metrics,
                 quality={k: v for k, v in r.quality.items() if k != "bias_dps"})
    return d


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    for name, golfer, club, setup, kw, variant, seed in CASES:
        if golfer is None:
            truth = simulate_nonswing(variant, club, setup.mount, seed=seed)
        else:
            sw = jitter(golfer_swing(golfer, club), np.random.default_rng(seed))
            if variant == "practice":
                sw = sw.with_(ball=False)
            elif variant == "waggle":
                sw = sw.with_(waggle=True)
            s = setup
            if variant == "fifo_gap":
                s = setup.with_(fifo_gap_s=0.12, fifo_gap_at_s=sw.backswing_s + 0.1)
            truth = simulate_swing(sw, s.mount, seed=seed)
            setup = s
        rec = simulate_imu(truth, setup, seed=seed + 7919)
        cfg = AnalysisConfig.for_mode(CLUBS[club], setup.mount, **kw)
        results = analyze(rec, cfg)

        m = setup.mount
        hdr = [
            f"# fs {rec.fs!r}",
            f"# lsb {rec.gyro_lsb_per_dps!r} {rec.acc_lsb_per_g!r}",
            f"# range {rec.gyro_range_dps!r} {rec.acc_range_g!r}",
            "# R_cs " + " ".join(repr(float(x)) for x in rec.R_cs_nominal.ravel()),
            f"# mount {m.roll_deg!r} {m.radial_offset_m!r} {m.along_shaft_from_hands_m!r}",
            f"# club {CLUBS[club].hands_to_head_m!r} {int(CLUBS[club].putter)}",
            f"# flags {int(cfg.sat_reconstruct)} {int(cfg.speed_method == 'rigid')}",
            "# gaps " + " ".join(f"{a} {b}" for a, b in rec.gaps),
            f"# impact {cfg.impact_jerk_g_per_ms!r} {cfg.impact_gyro_drop_dps_per_ms!r}",
            f"# lever {cfg.hands_lever_m!r}",
            f"# n {len(rec.k)}",
        ]
        rows = np.column_stack([rec.k, rec.gyro, rec.acc]).astype(np.int64)
        with open(OUT / f"{name}.txt", "w", encoding="ascii", newline="\n") as fh:
            fh.write("\n".join(hdr) + "\n")
            np.savetxt(fh, rows, fmt="%d")
        (OUT / f"{name}.exp.json").write_text(
            json.dumps([result_dict(r) for r in results], indent=1, default=float),
            encoding="utf-8")
        oks = [r for r in results if r.ok]
        print(f"{name:24s} samples={len(rec.k):6d} results={len(results)} ok={len(oks)}")


if __name__ == "__main__":
    main()

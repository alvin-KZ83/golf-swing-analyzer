"""Run the virtual test campaign and write results/ (tables, CSV, figures).

Usage (from the sim/ folder, with the venv active):
    python run_evaluation.py --n 30            # everything
    python run_evaluation.py --n 10 --quick    # smaller smoke run
"""
from __future__ import annotations

import argparse
import csv
import json
import time
from collections import defaultdict
from pathlib import Path

import numpy as np

from swingsim.config import (BMI270, BMI270_CRT, CLUBS, GOLFERS, LSM6DSV320X, MOUNTS,
                             SensorSetup)
from swingsim.imu import mount_rotation
from swingsim.kinematics import DEG, simulate_swing
from swingsim.scenarios import Design, golfer_swing, jitter, run_jobs, stats

OUT = Path(__file__).parent / "results"

# ---------------------------------------------------------------- designs
V01 = Design("v0.1", SensorSetup(imu=BMI270_CRT, odr_hz=1600, mount=MOUNTS["butt"]))
FACTORS = {
    "v0.1": V01,
    "mount=butt45": Design("mount=butt45", V01.setup.with_(mount=MOUNTS["butt45"])),
    "mount=butt60": Design("mount=butt60", V01.setup.with_(mount=MOUNTS["butt60"])),
    "mount=shaft": Design("mount=shaft", V01.setup.with_(mount=MOUNTS["shaft"])),
    "odr=800": Design("odr=800", V01.setup.with_(odr_hz=800)),
    "odr=400": Design("odr=400", V01.setup.with_(odr_hz=400)),
    "no CRT": Design("no CRT", V01.setup.with_(imu=BMI270)),
    "no ODR cal": Design("no ODR cal", V01.setup.with_(odr_calibrated=False)),
    "mount cal": Design("mount cal", V01.setup.with_(mount_cal_residual_deg=0.7)),
    "sat reconstruct": Design("sat reconstruct", V01.setup, dict(sat_reconstruct=True)),
    "IMU=LSM6DSV320X": Design("IMU=LSM6DSV320X", V01.setup.with_(imu=LSM6DSV320X)),
}
V02 = Design("v0.2", SensorSetup(imu=BMI270_CRT, odr_hz=1600, mount=MOUNTS["butt60"],
                                 mount_cal_residual_deg=0.7),
             dict(sat_reconstruct=True, speed_method="rigid"))
# v0.3: user requirement - clamp on the shaft directly below the grip.
# The accelerometer clips there (+-16 g), so speed comes from the gyro (omega model,
# per-club lever) and impact from accel jump OR raw-gyro drop.
V03_KW = dict(sat_reconstruct=True, speed_method="omega", club_lever=True,
              impact_jerk_g_per_ms=6.0, impact_gyro_drop_dps_per_ms=80.0)
V03 = Design("v0.3", SensorSetup(imu=BMI270_CRT, odr_hz=1600, mount=MOUNTS["shaft60"],
                                 mount_cal_residual_deg=0.7), V03_KW)
# Part 3 preview: same clamp position with the high-g IMU -> rigid-body speed works
P3 = Design("part3-LSM6DSV320X", V03.setup.with_(imu=LSM6DSV320X),
            dict(V03_KW, sat_reconstruct=False, speed_method="rigid"))
MAIN_DESIGNS = [V02, V03, P3]

GOLFER_CLUBS = ([(g, "driver") for g in GOLFERS]
                + [(g, "7iron") for g in ("beginner", "female_15hcp", "male_avg", "scratch")]
                + [(g, "wedge") for g in ("beginner", "male_avg")]
                + [("putt", "putter")])
FACTOR_GOLFERS = [("beginner", "driver"), ("male_avg", "driver"), ("scratch", "driver")]
NONSWING = ["waggle", "half_motion", "ground_tap", "walk"]

ERR_COLS = [  # (column, label, unit)
    ("err_backswing_s", "Backswing time", "ms"),
    ("err_downswing_s", "Downswing time", "ms"),
    ("err_tempo_ratio", "Tempo ratio", ""),
    ("err_backswing_deg", "Backswing angle", "deg"),
    ("err_head_speed_mph", "Head speed (design's method)", "%"),
    ("err_head_speed_omega_mph", "Head speed (omega model)", "%"),
    ("err_head_speed_rigid_mph", "Head speed (rigid body)", "%"),
    ("err_face_angle_open_deg", "Face angle @impact", "deg"),
    ("err_face_twist_open_deg", "Face twist @impact", "deg"),
    ("err_roll_rate_impact_dps", "Closure rate @impact", "dps"),
    ("err_shaft_angle_address_deg", "Shaft angle @address", "deg"),
    ("err_impact_ms", "Impact time", "ms"),
]

# requirement limits on the 95th-percentile |error| (and 1-sigma where stated)
REQ = {
    "PR-1 tempo": [("err_backswing_s", 10, 5), ("err_downswing_s", 10, 5), ("err_tempo_ratio", 0.10, None)],
    "PR-3 speed": [("SPEED", 5.0, 2.0)],
    "PR-4 face": [("err_face_angle_open_deg", 2.0, 1.0)],
    "PR-5 backswing": [("err_backswing_deg", 3.0, None)],
}
REQ_PUTT = {  # PR-7 as revised in v0.2 (tremor-limited timing, see iteration log F7)
    "PR-7 putt tempo": [("err_tempo_ratio", 0.10, None), ("err_backswing_s", 15, None),
                        ("err_downswing_s", 15, None)],
    "PR-7 putt face": [("err_face_angle_open_deg", 1.0, None)],
}


def make_jobs(designs, pairs, n, seed0, variant="normal"):
    jobs = []
    for d in designs:
        for g, c in pairs:
            # same (golfer, club) -> same seeds in every design: paired comparison
            gi = GOLFER_CLUBS.index((g, c)) if (g, c) in GOLFER_CLUBS else 50
            for i in range(n):
                jobs.append(("swing", g if g != "putt" else "male_avg", c, d,
                             seed0 + 1000 * gi + i, variant))
    return jobs


def group(rows, keys):
    out = defaultdict(list)
    for r in rows:
        out[tuple(r[k] for k in keys)].append(r)
    return out


def speed_col(design_name):
    return "err_head_speed_omega_mph"


def check_requirements(rs, putt=False, speed="err_head_speed_mph"):
    req = REQ_PUTT if putt else REQ
    out = {}
    for name, items in req.items():
        ok = True
        detail = []
        for col, lim95, lim_sd in items:
            col = speed if col == "SPEED" else col
            s = stats([r.get(col, np.nan) for r in rs if r["detected"]])
            ok &= s["p95"] <= lim95 and (lim_sd is None or s["sd"] <= lim_sd)
            detail.append(f"{s['p95']:.2f}")
        out[name] = ("PASS" if ok else "FAIL", "/".join(detail))
    det = np.mean([r["detected"] for r in rs]) * 100
    out["PR-2 detect"] = ("PASS" if det >= 99 else "FAIL", f"{det:.0f}%")
    return out


# ---------------------------------------------------------------- figures
def fig_example(path):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    from swingsim.analysis import AnalysisConfig, analyze
    from swingsim.imu import simulate_imu

    sw = GOLFERS["male_avg"]
    tr = simulate_swing(sw, V03.setup.mount, seed=11)
    rec = simulate_imu(tr, V03.setup, seed=12)
    res = [r for r in analyze(rec, AnalysisConfig.for_mode(CLUBS["driver"], V03.setup.mount,
                                                           **V03.analysis_kw),
                              keep_traces=True) if r.ok][0]
    tt = np.array([rec.to_truth_time(x) for x in res.traces["t"]])
    R = rec.R_cs_nominal
    w_true = (tr.w_c @ R) / DEG
    t_imp = tr.events["t_impact"]

    fig, ax = plt.subplots(4, 1, figsize=(10, 11), sharex=False)
    ax[0].plot(tt, res.traces["theta"], lw=1.6, label="measured swing angle")
    ax[0].plot(tr.t, tr.traces["thc_deg"], "--", lw=1, color="k", label="true club angle")
    for k, c in (("t_start", "tab:green"), ("t_top", "tab:orange"), ("t_impact", "tab:red")):
        ax[0].axvline(rec.to_truth_time(res.events[k]), color=c, lw=1, label=k)
    ax[0].set_ylabel("deg")
    ax[0].set_title("Average male amateur, driver 93 mph - v0.3 design (BMI270, shaft clamp below grip, 60 deg roll)")
    ax[0].legend(fontsize=8, ncol=3)
    for i, c in enumerate(("tab:blue", "tab:orange", "tab:green")):
        ax[1].plot(tt, res.traces["gyro"][:, i], color=c, lw=1, label=f"gyro {'XYZ'[i]} measured")
        ax[1].plot(tr.t, w_true[:, i], color=c, lw=0.6, ls=":", label=f"gyro {'XYZ'[i]} true")
    ax[1].axhline(2000, color="r", lw=0.8)
    ax[1].axhline(-2000, color="r", lw=0.8, label="BMI270 limit")
    ax[1].set_ylabel("deg/s")
    ax[1].legend(fontsize=7, ncol=4)
    for i, c in enumerate(("tab:blue", "tab:orange", "tab:green")):
        ax[2].plot(tt, res.traces["acc"][:, i], color=c, lw=1, label=f"acc {'XYZ'[i]}")
    ax[2].axhline(16, color="r", lw=0.8)
    ax[2].axhline(-16, color="r", lw=0.8, label="+-16 g")
    ax[2].set_ylabel("g")
    ax[2].legend(fontsize=7, ncol=4)
    m = (tt > t_imp - 0.06) & (tt < t_imp + 0.03)
    mt = (tr.t > t_imp - 0.06) & (tr.t < t_imp + 0.03)
    for i, c in enumerate(("tab:blue", "tab:orange", "tab:green")):
        ax[3].plot((tt[m] - t_imp) * 1000, res.traces["gyro"][m, i], ".-", color=c, ms=3, lw=0.8)
        ax[3].plot((tr.t[mt] - t_imp) * 1000, w_true[mt, i], ":", color=c, lw=0.8)
    ax[3].axhline(2000, color="r", lw=0.8)
    ax[3].axhline(-2000, color="r", lw=0.8)
    ax[3].set_xlabel("ms relative to impact (zoom)")
    ax[3].set_ylabel("deg/s")
    ax[0].set_xlim(tr.events["t_start"] - 0.3, tr.events["t_finish"] + 0.2)
    ax[1].set_xlim(ax[0].get_xlim())
    ax[2].set_xlim(ax[0].get_xlim())
    fig.tight_layout()
    fig.savefig(path, dpi=110)
    plt.close(fig)


def fig_saturation(path, n_per=12):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    rng = np.random.default_rng(5)
    data = defaultdict(list)
    for g in GOLFERS:
        for i in range(n_per):
            sw = jitter(golfer_swing(g, "driver"), rng)
            for mname in ("butt", "shaft"):
                tr = simulate_swing(sw, MOUNTS[mname], seed=int(rng.integers(1e9)))
                ii = int(tr.events["t_impact"] * 20000) - 20     # 1 ms before impact
                v = tr.metrics["head_speed_mph"]
                for roll in (0, 45, 60):
                    w = np.abs(tr.w_c[:ii] @ mount_rotation(roll)).max() / DEG
                    data[f"gyro_{mname}_{roll}"].append((v, w))
                a = np.abs(tr.f_c[:ii] @ mount_rotation(0)).max() / 9.80665
                data[f"acc_{mname}"].append((v, a))
    fig, ax = plt.subplots(1, 2, figsize=(12, 4.6))
    for key, lab, mk in (("gyro_butt_0", "screen to target (0 deg)", "o"),
                         ("gyro_butt_45", "rotated 45 deg about shaft", "s"),
                         ("gyro_butt_60", "rotated 60 deg about shaft (v0.2)", "D")):
        d = np.array(data[key])
        ax[0].scatter(d[:, 0], d[:, 1], s=14, marker=mk, label=lab)
    ax[0].axhline(2000, color="r", lw=1, label="BMI270 +-2000 dps")
    ax[0].axhline(4000, color="purple", lw=1, ls="--", label="LSM6DSV320X +-4000 dps")
    ax[0].set_xlabel("driver head speed (mph)")
    ax[0].set_ylabel("largest single-axis gyro rate (deg/s)")
    ax[0].set_title("Gyro: does any axis saturate before impact?")
    ax[0].legend(fontsize=8)
    for key, lab, mk in (("acc_butt", "butt-end mount", "o"), ("acc_shaft", "shaft mount (below grip)", "^")):
        d = np.array(data[key])
        ax[1].scatter(d[:, 0], d[:, 1], s=14, marker=mk, label=lab)
    ax[1].axhline(16, color="r", lw=1, label="BMI270 +-16 g")
    ax[1].set_xlabel("driver head speed (mph)")
    ax[1].set_ylabel("largest single-axis acceleration (g), excl. impact shock")
    ax[1].set_title("Accelerometer: mount position matters")
    ax[1].legend(fontsize=8)
    fig.tight_layout()
    fig.savefig(path, dpi=110)
    plt.close(fig)
    return {k: np.array(v) for k, v in data.items()}


def fig_errors(rows, path, designs):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    gl = [g for g in GOLFERS]
    cols = [("err_head_speed_mph", "head speed |err| p95 (%)", 5),
            ("err_face_angle_open_deg", "face angle |err| p95 (deg)", 2),
            ("err_downswing_s", "downswing time |err| p95 (ms)", 10)]
    fig, ax = plt.subplots(1, 3, figsize=(15, 4.3))
    x = np.arange(len(gl))
    wdt = 0.8 / len(designs)
    g = group([r for r in rows if r["club"] == "driver" and r["variant"] == "normal"],
              ["design", "golfer"])
    for j, (col, lab, lim) in enumerate(cols):
        for k, d in enumerate(designs):
            vals = [stats([r.get(col, np.nan) for r in g.get((d, gg), [])])["p95"] for gg in gl]
            ax[j].bar(x + k * wdt, vals, wdt, label=d)
        ax[j].axhline(lim, color="r", lw=1, ls="--", label="requirement")
        ax[j].set_xticks(x + wdt * (len(designs) - 1) / 2, gl, rotation=25, fontsize=8)
        ax[j].set_title(lab, fontsize=10)
        ax[j].set_yscale("log")
    ax[0].legend(fontsize=8)
    fig.suptitle("Driver, by golfer level (95th-percentile absolute error, lower is better)")
    fig.tight_layout()
    fig.savefig(path, dpi=110)
    plt.close(fig)


# ---------------------------------------------------------------- report
def fmt(v, nd=1):
    return "-" if v is None or not np.isfinite(v) else f"{v:.{nd}f}"


def table_errors(rows, keys, title):
    lines = [f"### {title}", "",
             "| " + " | ".join(keys) + " | n | detect | gyro sat | acc sat | "
             + " | ".join(f"{lab} ({u})" for _, lab, u in ERR_COLS) + " |",
             "|" + "---|" * (len(keys) + 4 + len(ERR_COLS))]
    for gk, rs in group(rows, keys).items():
        det = np.mean([r["detected"] for r in rs]) * 100
        gs = np.mean([r.get("q_gyro_unrecovered_ms", 0) > 0 for r in rs if r["detected"]] or [0]) * 100
        as_ = np.mean([r.get("q_accel_saturated_ms", 0) > 0 for r in rs if r["detected"]] or [0]) * 100
        cells = []
        for col, _, u in ERR_COLS:
            s = stats([r.get(col, np.nan) for r in rs if r["detected"]])
            nd = 2 if col == "err_tempo_ratio" else 1
            cells.append(f"{fmt(s['bias'], nd)} / {fmt(s['p95'], nd)}")
        lines.append("| " + " | ".join(map(str, gk)) + f" | {len(rs)} | {det:.0f}% | {gs:.0f}% | "
                     f"{as_:.0f}% | " + " | ".join(cells) + " |")
    lines.append("")
    lines.append("Cells show **bias / 95th-percentile |error|**. Gyro sat = share of swings with "
                 "gyro samples that were clipped *and could not be reconstructed* between takeaway "
                 "and impact; acc sat = share with any clipped accelerometer sample.")
    lines.append("")
    return lines


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--n", type=int, default=30)
    ap.add_argument("--quick", action="store_true")
    ap.add_argument("--workers", type=int, default=None)
    args = ap.parse_args()
    n = args.n
    OUT.mkdir(exist_ok=True)
    (OUT / "figures").mkdir(exist_ok=True)
    t0 = time.time()

    jobs = []
    jobs += make_jobs(MAIN_DESIGNS, GOLFER_CLUBS, n, 100)
    jobs += make_jobs(list(FACTORS.values()), FACTOR_GOLFERS, n, 100)
    for d in (V02, V03):
        for variant in ("practice", "waggle", "fifo_gap"):
            jobs += make_jobs([d], [("male_avg", "driver")], n, 9000, variant)
        for kind in NONSWING:
            for i in range(n):
                jobs.append(("nonswing", kind, "driver", d, 20000 + i))
    print(f"running {len(jobs)} simulations ...", flush=True)
    rows = run_jobs(jobs, args.workers)
    print(f"done in {time.time() - t0:.0f} s", flush=True)

    keys = sorted({k for r in rows for k in r})
    with open(OUT / "runs.csv", "w", newline="", encoding="utf-8") as fh:
        wr = csv.DictWriter(fh, fieldnames=keys)
        wr.writeheader()
        wr.writerows(rows)

    normal = [r for r in rows if r["variant"] == "normal"]
    lines = ["# Simulation results", "",
             f"Generated {time.strftime('%Y-%m-%d %H:%M')} - {len(rows)} simulated recordings, "
             f"{n} Monte-Carlo swings per cell. Each swing has its own random swing variation "
             "and its own random sensor errors (bias, gain, cross-axis, mount misalignment, "
             "ODR error, noise).", ""]

    lines += ["## 1. Factor study, iteration 1 (one change at a time from v0.1)", ""]
    fac = [r for r in normal if (r["golfer"], r["club"]) in FACTOR_GOLFERS
           and r["design"] in FACTORS]
    lines += table_errors(fac, ["design", "golfer"], "Driver, beginner / average / scratch")
    lines += ["Iteration 3 (shaft clamp) factor study: see `shaft_study.md`.", ""]

    names = [d.name for d in MAIN_DESIGNS]
    for i, dname in enumerate(names):
        lines += [f"## {i + 2}. Design {dname} across golfers and clubs", ""]
        lines += table_errors([r for r in normal if r["design"] == dname],
                              ["golfer", "club"], f"{dname}")

    # requirement verification (PR-3 uses each design's own speed method)
    k = len(names) + 2
    lines += [f"## {k}. Requirement check (95th-percentile |error| against the limit)", ""]
    hdr = ["PR-1 tempo", "PR-3 speed", "PR-4 face", "PR-5 backswing", "PR-2 detect"]
    for dname in names:
        lines += [f"### {dname}", "", "| golfer | club | true speed (mph) | " + " | ".join(hdr) + " |",
                  "|---|---|---|" + "---|" * len(hdr)]
        for (g, c), rs in group([r for r in normal if r["design"] == dname],
                                ["golfer", "club"]).items():
            sp = np.mean([r["truth_speed_mph"] for r in rs])
            if c == "putter":
                chk = check_requirements(rs, putt=True)
                cells = [f"{chk['PR-7 putt tempo'][0]} ({chk['PR-7 putt tempo'][1]})", "n/a",
                         f"{chk['PR-7 putt face'][0]} ({chk['PR-7 putt face'][1]})", "n/a",
                         f"{chk['PR-2 detect'][0]} ({chk['PR-2 detect'][1]})"]
            else:
                chk = check_requirements(rs)
                cells = [f"{chk[h][0]} ({chk[h][1]})" for h in hdr]
            lines.append(f"| {g} | {c} | {sp:.0f} | " + " | ".join(cells) + " |")
        lines.append("")

    # robustness
    lines += [f"## {k + 1}. Detector robustness (PR-2, FR-2, FR-9)", "",
              "| design | case | n | counted as a swing | impact flagged | low confidence |",
              "|---|---|---|---|---|---|"]
    for (d, v), rs in group([r for r in rows if r["variant"] != "normal"],
                            ["design", "variant"]).items():
        det = np.mean([r["detected"] for r in rs]) * 100
        imp = np.mean([r.get("impact_detected", False) for r in rs if r["detected"]] or [0]) * 100
        low = np.mean([r.get("q_confidence") == "low" for r in rs if r["detected"]] or [0]) * 100
        lines.append(f"| {d} | {v} | {len(rs)} | {det:.0f}% | {imp:.0f}% | {low:.0f}% |")
    lines.append("")

    print("figures ...", flush=True)
    fig_example(OUT / "figures" / "fig1_example_swing_v03.png")
    sat = fig_saturation(OUT / "figures" / "fig2_saturation_vs_speed.png", n_per=4 if args.quick else 12)
    fig_errors(rows, OUT / "figures" / "fig3_errors_by_golfer.png", names)

    # saturation thresholds (first speed where the limit is exceeded)
    lines += [f"## {k + 2}. Saturation thresholds (truth sweep, driver)", ""]
    for key, lim in (("gyro_butt_0", 2000), ("gyro_butt_45", 2000), ("gyro_butt_60", 2000),
                     ("gyro_butt_0", 4000), ("acc_butt", 16), ("acc_shaft", 16)):
        d = sat[key]
        over = d[d[:, 1] > lim]
        under = d[d[:, 1] <= lim]
        lo = over[:, 0].min() if len(over) else np.nan
        hi = under[:, 0].max() if len(under) else np.nan
        lines.append(f"* `{key}` limit {lim}: first exceed at **{fmt(lo, 0)} mph**; "
                     f"fastest swing still inside the limit {fmt(hi, 0)} mph")
    lines.append("")
    (OUT / "summary.md").write_text("\n".join(lines), encoding="utf-8")
    meta = dict(n=n, runs=len(rows), seconds=round(time.time() - t0))
    (OUT / "meta.json").write_text(json.dumps(meta), encoding="utf-8")
    print("\n".join(lines))


if __name__ == "__main__":
    main()

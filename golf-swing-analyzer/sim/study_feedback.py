"""UX-3 population study: does the adaptive zone keep learners at a 50-80 % success rate?

One simulated learner (web/demo_history.json) cannot answer this: with 12 putts a
session, even a perfect controller that holds a true 65 % success chance lands
outside 50-80 % in about one session in four (binomial noise). So the requirement
is tested on a population of learners, and judged against that ideal baseline.

Population (assumptions, see docs/04_presentation_design.md section 9):
  * every learner follows the export_progress.py beginner model (8 weekly sessions,
    28 driver swings + 12 putts each), with individual differences:
      - learning time constant tau ~ U(2, 5) sessions (demo learner: 3),
      - own starting tempo (backswing time x (1 + N(0, 6 %))) and face bias (+ N(0, 2 deg)),
      - day-to-day form: spread x exp(N(0, 0.15)) per session;
  * every swing runs through the full Part 1 chain (swing model -> BMI270 model ->
    v0.3 analysis), so the measured tempo/face carry real sensor and algorithm error;
  * the zone logic is the real firmware file lib/swing_core/feedback.cpp, compiled
    for the PC (variants are copies with the constants replaced).

    python study_feedback.py                 # build population (cached) + evaluate variants
    python study_feedback.py --learners 160  # bigger population
"""
from __future__ import annotations

import argparse
import csv
import itertools
import json
import re
import subprocess
import sys
import tempfile
from concurrent.futures import ProcessPoolExecutor
from math import comb
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
CORE = ROOT / "firmware" / "lib" / "swing_core"
HOST = ROOT / "firmware" / "test_host" / "feedback_main.cpp"
OUT = Path(__file__).resolve().parent / "out"
POP = OUT / "fb_population.csv"
N_SESSIONS, N_DRIVER, N_PUTT = 8, 28, 12
BAND = (0.50, 0.80)


# ---------------------------------------------------------------- population
def _learner(i: int):
    """All swings of learner i through the full chain (runs in a worker process)."""
    from export_progress import lerp, run
    from swingsim.config import GOLFERS, PUTT

    rng = np.random.default_rng(1000 + i)
    tau = rng.uniform(2.0, 5.0)
    back_k = 1 + rng.normal(0, 0.06)
    face_b = rng.normal(0, 2.0)
    rows = []
    for k in range(N_SESSIONS):
        s = 1 - np.exp(-k / tau) if k else 0.0
        form = float(np.exp(rng.normal(0, 0.15)))   # spread multiplier for the day
        base = GOLFERS["beginner"]
        for _ in range(N_DRIVER):
            back = lerp(1.12 * back_k, 0.92, s) * (1 + rng.normal(0, lerp(0.10, 0.035, s) * form))
            down = lerp(0.42, 0.31, s) * (1 + rng.normal(0, lerp(0.07, 0.025, s) * form))
            sw = base.with_(
                head_speed_mph=lerp(62, 78, s) * (1 + rng.normal(0, lerp(0.05, 0.02, s))),
                backswing_s=back, downswing_s=down,
                club_top_deg=lerp(195, 240, s) * (1 + rng.normal(0, 0.04)),
                face_impact_open_deg=lerp(4.0 + face_b, 0.8, s) + rng.normal(0, lerp(5.0, 1.8, s) * form),
                roll_rate_impact_dps=lerp(600, 900, s) * (1 + rng.normal(0, 0.15)),
                address_s=1.5 + rng.uniform(-0.3, 0.6), ball=rng.random() > 0.08)
            r = run(sw, rng)
            if r is not None:
                rows.append((i, k, "driver", "full", r.metrics["tempo_ratio"], r.metrics["face_angle_open_deg"],
                             int(bool(r.metrics["impact"])), back / down, sw.face_impact_open_deg))
        for _ in range(N_PUTT):
            back = lerp(0.56 * back_k, 0.62, s) * (1 + rng.normal(0, lerp(0.09, 0.035, s) * form))
            down = lerp(0.33, 0.31, s) * (1 + rng.normal(0, lerp(0.07, 0.03, s) * form))
            sw = PUTT.with_(
                backswing_s=back, downswing_s=down,
                club_top_deg=PUTT.club_top_deg * (1 + rng.normal(0, 0.1)),
                face_impact_open_deg=lerp(1.5 + face_b / 2, 0.2, s) + rng.normal(0, lerp(2.0, 0.7, s) * form),
                address_s=1.5 + rng.uniform(-0.3, 0.6))
            r = run(sw, rng)
            if r is not None:
                rows.append((i, k, "putter", "putt", r.metrics["tempo_ratio"], r.metrics["face_angle_open_deg"],
                             int(bool(r.metrics["impact"])), back / down, sw.face_impact_open_deg))
    return rows


def build_population(n: int):
    OUT.mkdir(exist_ok=True)
    have = 0
    if POP.exists():
        with POP.open() as f:
            have = len({r["learner"] for r in csv.DictReader(f)})
    if have >= n:
        return
    todo = list(range(have, n))
    print(f"population: simulating learners {have}..{n - 1} through the full chain ...", flush=True)
    mode = "a" if have else "w"
    with POP.open(mode, newline="\n") as f, ProcessPoolExecutor(max_workers=12) as ex:
        w = csv.writer(f, lineterminator="\n")
        if not have:
            w.writerow(["learner", "session", "club", "kind", "ratio", "face", "impact", "true_ratio", "true_face"])
        for j, rows in enumerate(ex.map(_learner, todo, chunksize=1)):
            w.writerows(rows)
            f.flush()
            if (j + 1) % 10 == 0:
                print(f"  {have + j + 1}/{n} learners", flush=True)


def load_population(n: int):
    """Rows of the first n learners, with tempo and face rounded as in the swing record
    (ratio 0.01, face 0.1 deg): the precision the phone sees."""
    with POP.open() as f:
        rows = [r for r in csv.DictReader(f) if int(r["learner"]) < n]
    for r in rows:
        r["ratio"] = f"{float(r['ratio']):.2f}"
        r["face"] = f"{float(r['face']):.1f}"
    return rows


def export_for_browser(rows, hits, e):
    """web/dev/fb_pop.csv (inputs) + fb_pop_expected.json (C++ results), so the browser
    test runs the JS twin over the same population and must get the same numbers."""
    dev = ROOT / "web" / "dev"
    with (dev / "fb_pop.csv").open("w", newline="\n") as f:
        f.write("learner,session,club,kind,ratio,face,impact\n")
        f.writelines(f"{r['learner']},{r['session']},{r['club']},{r['kind']},{r['ratio']},{r['face']},{r['impact']}\n"
                     for r in rows)
    (dev / "fb_pop_expected.json").write_text(json.dumps(
        {"learners": len({r["learner"] for r in rows}), "swings": len(rows), "in_zone": int(sum(hits)),
         "driver": e["driver"], "putter": e["putter"], "first10": e["first10"]}, indent=1), encoding="utf-8")
    print(f"exported {len(rows)} swings -> web/dev/fb_pop.csv, fb_pop_expected.json")


# ---------------------------------------------------------------- controller variants
# Sources: "prod" = firmware/lib/swing_core (what ships), or a snapshot / candidate in
# sim/fb_candidates/<name>. A variant = (source, constants to replace in its .cpp).
CANDIDATES = Path(__file__).resolve().parent / "fb_candidates"


def source_dir(src: str) -> Path:
    return CORE if src == "prod" else CANDIDATES / src


def variant_source(src_name: str, params: dict) -> tuple[str, str]:
    """(feedback.cpp, feedback.h) of the source with the given constants replaced."""
    texts = [(source_dir(src_name) / f).read_text(encoding="utf-8") for f in ("feedback.cpp", "feedback.h")]
    for key, val in params.items():
        found = 0
        for i, src in enumerate(texts):
            if key in ("kTempo", "kFace"):
                texts[i], n = re.subn(rf"({key}\[2\] = )\{{.*?\}}\}};", lambda m: f"{m.group(1)}{val};", src)
            else:
                texts[i], n = re.subn(rf"\b{key} = [0-9.]+", f"{key} = {val}", src)
            found += n
        if found != 1:
            raise ValueError(f"constant {key} found {found} times in {src_name}")
    return texts[0], texts[1]


def run_controller(rows, src_name: str, params: dict, tag: str):
    tmp = Path(tempfile.gettempdir()) / "gs_fb_study"
    tmp.mkdir(exist_ok=True)
    srcdir = tmp / tag
    srcdir.mkdir(exist_ok=True)
    cpp, h = variant_source(src_name, params)
    (srcdir / "feedback.cpp").write_text(cpp, encoding="utf-8")
    (srcdir / "feedback.h").write_text(h, encoding="utf-8")
    exe = srcdir / "host.exe"
    subprocess.run([sys.executable, "-m", "ziglang", "c++", "-std=c++17", "-O2", "-I", str(srcdir),
                    str(srcdir / "feedback.cpp"), str(HOST), "-o", str(exe)], check=True)
    fin = srcdir / "in.csv"
    fin.write_text("".join(f"L{r['learner']}-{r['club']},{r['kind']},{r['ratio']},{r['face']},{r['impact']}\n"
                           for r in rows), encoding="ascii")
    out = subprocess.run([str(exe), str(fin)], capture_output=True, text=True, check=True).stdout
    return [int(line.split(",")[0]) for line in out.strip().splitlines()[1:]]


# ---------------------------------------------------------------- evaluation
def ideal_share(n: int, p: float = 0.65) -> float:
    """Share of n-swing cells inside BAND for an ideal controller (true success chance p)."""
    lo, hi = BAND
    return sum(comb(n, k) * p ** k * (1 - p) ** (n - k) for k in range(n + 1) if lo <= k / n <= hi)


def evaluate(rows, hits):
    cells = {}
    for r, h in zip(rows, hits):
        c = cells.setdefault((int(r["learner"]), int(r["session"]), r["club"]), [0, 0])
        c[0] += 1
        c[1] += h
    res = {}
    for club in ("driver", "putter"):
        per_s = []
        for k in range(N_SESSIONS):
            rates = [h / n for (l, s, c), (n, h) in cells.items() if c == club and s == k]
            per_s.append(float(np.mean(rates)))
        cl = [(n, h / n) for (l, s, c), (n, h) in cells.items() if c == club]
        share = float(np.mean([BAND[0] <= p <= BAND[1] for _, p in cl]))
        ideal = float(np.mean([ideal_share(n) for n, _ in cl]))
        low = float(np.mean([p < BAND[0] for _, p in cl]))
        res[club] = dict(mean_by_session=per_s, share=share, ideal=ideal, rel=share / ideal, low=low)
    return res


def passes(e):
    return all(0.55 <= m <= 0.75 for c in e.values() for m in c["mean_by_session"]) and \
        all(c["rel"] >= 0.90 for c in e.values())


def show(name, e):
    ok = "PASS" if passes(e) else "fail"
    parts = []
    for club, c in e.items():
        ms = " ".join(f"{100 * m:3.0f}" for m in c["mean_by_session"])
        parts.append(f"{club[:3]} mean/session [{ms}] in-band {100 * c['share']:3.0f}% "
                     f"(ideal {100 * c['ideal']:2.0f}%, rel {c['rel']:.2f}, low {100 * c['low']:2.0f}%)")
    print(f"{ok} {name:<26} " + "\n" + "\n".join("     " + p for p in parts), flush=True)


NARROW_LIMITS = dict(kTempo="{{3.0, 0.40, 0.10, 0.50}, {2.0, 0.25, 0.08, 0.35}}",
                     kFace="{{0.0, 5.0, 1.5, 7.0}, {0.0, 2.5, 0.8, 3.5}}")
START_WIDE = dict(kTempo="{{3.0, 0.60, 0.10, 0.60}, {2.0, 0.45, 0.08, 0.45}}",
                  kFace="{{0.0, 9.0, 1.5, 9.0}, {0.0, 4.5, 0.8, 4.5}}")
VARIANTS = {  # name: (source, constant overrides); names without commas (--variants a,b)
    "v0.2 step controller": ("v02", {}),
    "v0.2 centred every 3": ("v02", dict(kLo=0.55, kHi=0.75, kEvery=3)),
    "v0.3 shipped": ("prod", {}),
    "cov w15": ("v03", {}),
    "cov w15 v0.2 limits": ("v03", NARROW_LIMITS),
    "cov w10": ("v03", dict(kZoneWindow=10)),
    "cov w10 smooth 0.5": ("v03", dict(kZoneWindow=10, kSmooth=0.5)),
    "cov w10 minN 3": ("v03", dict(kZoneWindow=10, kMinN=3)),
    "cov w10 start wide": ("v03", dict(kZoneWindow=10, **START_WIDE)),
    "cov w10 start wide minN 3": ("v03", dict(kZoneWindow=10, kMinN=3, **START_WIDE)),
    "cov w10 start wide q .79": ("v03", dict(kZoneWindow=10, kQ=0.79, **START_WIDE)),
    "cov w10 start wide minN 3 q .79": ("v03", dict(kZoneWindow=10, kMinN=3, kQ=0.79, **START_WIDE)),
}


def first_swings(rows, hits, k=10):
    """Mean success over each learner's first k swings with each club (first impression)."""
    seen, res = {}, {"driver": [], "putter": []}
    for r, h in zip(rows, hits):
        key = (r["learner"], r["club"])
        seen[key] = seen.get(key, 0) + 1
        if seen[key] <= k:
            res[r["club"]].append(h)
    return {c: float(np.mean(v)) for c, v in res.items()}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--learners", type=int, default=120)
    ap.add_argument("--variants", default="all", help="comma list of variant names or 'all'")
    ap.add_argument("--export", action="store_true", help="write the shipped variant's population for tests.html")
    a = ap.parse_args()
    build_population(a.learners)
    rows = load_population(a.learners)
    print(f"{a.learners} learners, {len(rows)} swings")
    tr = np.array([float(r["ratio"]) - float(r["true_ratio"]) for r in rows])
    tf = np.array([float(r["face"]) - float(r["true_face"]) for r in rows if r["impact"] == "1"])
    print(f"measurement error vs swing model: tempo ratio {tr.mean():+.3f} +- {tr.std():.3f}, "
          f"face {tf.mean():+.2f} +- {tf.std():.2f} deg")
    print("ideal-controller in-band share: driver n=28 %.0f%%, putter n=12 %.0f%%"
          % (100 * ideal_share(28), 100 * ideal_share(12)))
    names = list(VARIANTS) if a.variants == "all" else a.variants.split(",")
    summary = {}
    for j, name in enumerate(names):
        src, params = VARIANTS[name]
        if src == "prod" and "kZoneWindow" not in (CORE / "feedback.h").read_text(encoding="utf-8"):
            print(f"skip {name}: production feedback.cpp is not v0.3 yet")
            continue
        hits = run_controller(rows, src, params, f"v{j}")
        e = evaluate(rows, hits)
        e["first10"] = first_swings(rows, hits)
        show(name, {c: e[c] for c in ("driver", "putter")})
        print(f"     first 10 swings: driver {100 * e['first10']['driver']:.0f}%, "
              f"putter {100 * e['first10']['putter']:.0f}%", flush=True)
        summary[name] = e
        if src == "prod" and not params and a.export:
            export_for_browser(rows, hits, e)
    (OUT / "fb_study.json").write_text(json.dumps(summary, indent=1), encoding="utf-8")


if __name__ == "__main__":
    main()

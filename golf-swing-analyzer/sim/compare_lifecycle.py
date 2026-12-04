"""Build the C++ lifecycle detector on the host and compare it with the Python reference
(sim/swingsim/lifecycle.py; docs/09 §5 step C2).

    python compare_lifecycle.py            # double build: window bounds and classes must match exactly
    python compare_lifecycle.py --float    # float build (what the ESP32 runs): bounds within 2 samples
    python compare_lifecycle.py --keep DIR # also keep the vectors and both outputs in DIR

The scenarios are built here from the simulator (seeded, so the same every run) instead of
being stored: they are the cases of sim/tests/test_lifecycle.py. Needs `ziglang` for a C++
compiler (pip install ziglang).
"""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
import tempfile
from pathlib import Path

import numpy as np

from swingsim.analysis import AnalysisConfig, SwingResult, club_trace
from swingsim.config import BMI270_CRT, CLUBS, GOLFERS, MOUNTS, SensorSetup
from swingsim.imu import simulate_imu
from swingsim.kinematics import simulate_nonswing, simulate_swing
from swingsim.lc_scenarios import address_creep, concat, cut, forward_press, keep_moving, steady_turning, top_pause
from swingsim.lifecycle import LifecycleConfig, analyze_window, capture_stream, window_recording
from swingsim.scenarios import golfer_swing, jitter

ROOT = Path(__file__).resolve().parents[1]
CORE = ROOT / "firmware" / "lib" / "swing_core"
HOST = ROOT / "firmware" / "test_host"

SETUP = SensorSetup(imu=BMI270_CRT, odr_hz=1600, mount=MOUNTS["shaft60"], mount_cal_residual_deg=0.7)
KW = dict(sat_reconstruct=True, speed_method="omega", club_lever=True,
          impact_jerk_g_per_ms=6.0, impact_gyro_drop_dps_per_ms=80.0)   # the firmware's v0.3 settings

# (absolute tolerance double build, float build)
MET_TOL = {"backswing_s": (5e-4, 2e-3), "downswing_s": (5e-4, 2e-3), "tempo_ratio": (2e-3, 1e-2),
           "follow_through_s": (7e-4, 2e-3), "total_s": (7e-4, 2e-3), "backswing_deg": (0.01, 0.1),
           "speed_mph": (0.02, 0.3), "face_deg": (0.02, 0.2), "peak_rate_dps": (1e-3, 0.05)}
TRACE_TOL = (4e-5, 2e-3)      # quaternion components (int16 step 3e-5; float build drifts)
EVT_TOL = (7e-4, 2e-3)        # s (one sample is 0.63 ms; the finish search may land one sample apart)


def _sim(sw, seed, setup=SETUP):
    tr = simulate_swing(sw, setup.mount, seed=seed)
    return tr, simulate_imu(tr, setup, seed=seed + 1)


def scenarios():
    """name -> (recording, club, {position: seconds} manual arms)."""
    out = {}
    for g, club, seed in [("beginner", "driver", 3), ("male_avg", "driver", 4), ("scratch", "driver", 5),
                          ("male_avg", "7iron", 6), ("male_avg", "putter", 7), ("tour", "driver", 8)]:
        sw = jitter(golfer_swing(g, club), np.random.default_rng(seed))
        out[f"{g}_{club}"] = (_sim(sw, seed)[1], club, None)
    out["practice"] = (_sim(GOLFERS["male_avg"].with_(ball=False), 9)[1], "driver", None)
    out["waggle_swing"] = (_sim(GOLFERS["male_avg"].with_(waggle=True), 10)[1], "driver", None)
    out["short_address"] = (_sim(GOLFERS["male_avg"].with_(address_s=0.12), 11)[1], "driver", None)
    rng = np.random.default_rng(12)
    tr, rec = _sim(GOLFERS["male_avg"], 12)
    out["top_pause"] = (top_pause(tr, rec, 0.8, rng), "driver", None)
    out["press_pause"] = (forward_press(tr, top_pause(tr, rec, 0.6, rng), rng), "driver", None)
    sw = GOLFERS["male_avg"]
    out["fifo_gap"] = (_sim(sw, 13, SETUP.with_(fifo_gap_s=0.12, fifo_gap_at_s=sw.backswing_s + 0.1))[1], "driver", None)
    for kind, seed in [("waggle", 14), ("half_motion", 15), ("walk", 16), ("walk", 17), ("ground_tap", 18)]:
        tr = simulate_nonswing(kind, "driver", SETUP.mount, seed=seed)
        out[f"ns_{kind}_{seed}"] = (simulate_imu(tr, SETUP, seed=seed + 1), "driver", None)
    # two quick swings: the second takeaway 0.3 s into the first one's rest
    _, r1 = _sim(GOLFERS["male_avg"], 19)
    w1 = capture_stream(r1, LifecycleConfig(fs=r1.fs))[0]
    r1 = cut(r1, 0, (w1.k0 - int(r1.k[0])) + w1.finish + int(0.30 * r1.fs))
    out["quick_pair"] = (concat(r1, _sim(GOLFERS["male_avg"].with_(address_s=0.05), 20)[1]), "driver", None)
    _, r = _sim(GOLFERS["male_avg"], 21)
    out["timeout_then_swing"] = (concat(steady_turning(r, 10.0, np.random.default_rng(21)), r), "driver", None)
    # lc-0.2 (docs/10 §11): no rest after the swing, then the next swing; a creeping address
    tr, r = _sim(GOLFERS["male_avg"], 23)
    w = capture_stream(r, LifecycleConfig(fs=r.fs))[0]
    moving = keep_moving(r, (w.k0 - int(r.k[0])) + w.finish, 4.0, np.random.default_rng(23))
    out["follow_then_swing"] = (concat(moving, _sim(GOLFERS["male_avg"], 24)[1]), "driver", None)
    out["creeping_address"] = (address_creep(tr, r, np.random.default_rng(25)), "driver", None)
    _, r = _sim(GOLFERS["male_avg"], 22)
    out["manual_swing"] = (r, "driver", {200: 3.5})
    out["manual_still"] = (cut(r, 0, int(1.4 * r.fs)), "driver", {10: 1.0})
    return out


def write_vector(path: Path, rec, club: str, manual):
    cfg = AnalysisConfig.for_mode(CLUBS[club], SETUP.mount, **KW)
    m = SETUP.mount
    hdr = [
        f"# fs {rec.fs!r}",
        f"# lsb {rec.gyro_lsb_per_dps!r} {rec.acc_lsb_per_g!r}",
        f"# range {rec.gyro_range_dps!r} {rec.acc_range_g!r}",
        "# R_cs " + " ".join(repr(float(x)) for x in rec.R_cs_nominal.ravel()),
        f"# mount {m.roll_deg!r} {m.radial_offset_m!r} {m.along_shaft_from_hands_m!r}",
        f"# club {CLUBS[club].hands_to_head_m!r} {int(CLUBS[club].putter)}",
        f"# flags {int(cfg.sat_reconstruct)} {int(cfg.speed_method == 'rigid')}",
        f"# impact {cfg.impact_jerk_g_per_ms!r} {cfg.impact_gyro_drop_dps_per_ms!r}",
        f"# lever {cfg.hands_lever_m!r}",
        f"# lc {int(CLUBS[club].putter)}",
    ] + [f"# manual {a} {s!r}" for a, s in (manual or {}).items()]
    rows = np.column_stack([rec.k, rec.gyro, rec.acc]).astype(np.int64)
    with open(path, "w", encoding="ascii", newline="\n") as fh:
        fh.write("\n".join(hdr) + "\n")
        np.savetxt(fh, rows, fmt="%d")


def python_windows(rec, club: str, manual):
    cfg = LifecycleConfig.for_club(CLUBS[club].putter, fs=rec.fs)
    acfg = AnalysisConfig.for_mode(CLUBS[club], SETUP.mount, **KW)
    out = []
    for w in capture_stream(rec, cfg, manual=manual):
        wrec = window_recording(w, rec)
        r = analyze_window(wrec, w, acfg, cfg)
        trace = None
        if "v03" in r and r["cls"] in ("full_swing", "partial_swing", "putt"):
            trace = club_trace(wrec, acfg, SwingResult(ok=True, frame=r["v03"]["frame"]))
        out.append(dict(k0=w.k0, n=len(w.k), onset=w.onset, finish=w.finish, end=w.reason,
                        peak_dps=w.peak_dps, downswing=w.downswing, analysis=r, trace=trace))
    return out


def build(use_float: bool) -> Path:
    exe = Path(tempfile.gettempdir()) / ("lifecycle_host_f.exe" if use_float else "lifecycle_host_d.exe")
    cmd = [sys.executable, "-m", "ziglang", "c++", "-std=c++17", "-O2", "-Wall", "-ffp-contract=off",
           "-I", str(CORE), str(CORE / "swing_core.cpp"), str(CORE / "lifecycle.cpp"),
           str(CORE / "swing_json.cpp"), str(CORE / "lifecycle_json.cpp"), str(HOST / "lifecycle_main.cpp"), "-o", str(exe)]
    if not use_float:
        cmd.insert(5, "-DSWING_REAL_DOUBLE")
    subprocess.run(cmd, check=True)
    return exe


def _same_text(py, cpp):
    """Equal, or the C++ text is the Python one cut at its buffer size."""
    if py is None or cpp is None:
        return py is cpp
    return py == cpp or (len(cpp) >= 100 and py.startswith(cpp))


def compare(name, exp, got, col, fs) -> list[str]:
    errs = []
    if len(exp) != len(got):
        return [f"{len(exp)} windows in Python, {len(got)} in C++: "
                f"{[e['end'] for e in exp]} vs {[g['end'] for g in got]}"]
    slack = 0 if col == 0 else 2
    for i, (e, g) in enumerate(zip(exp, got)):
        a = e["analysis"]
        w = f"window {i}"
        for key in ("k0", "n", "onset", "finish"):
            if abs(e[key] - g[key]) > slack:
                errs.append(f"{w} {key}: {e[key]} vs {g[key]}")
        for key in ("end", "downswing"):
            if e[key] != g[key]:
                errs.append(f"{w} {key}: {e[key]} vs {g[key]}")
        if abs(e["peak_dps"] - g["peak_dps"]) > (1e-9 if col == 0 else 0.01):
            errs.append(f"{w} peak_dps: {e['peak_dps']} vs {g['peak_dps']}")
        for key, gk in (("cls", "cls"), ("cls_conf", "cls_conf"), ("address", "address")):
            if a[key] != g[gk]:
                errs.append(f"{w} {key}: {a[key]} vs {g[gk]}")
        if not _same_text(a["cls_reason"], g["cls_reason"]):
            errs.append(f"{w} cls_reason: {a['cls_reason']!r} vs {g['cls_reason']!r}")
        if a["metrics"]["downswing_s"].get("endpoint") != g["endpoint"]:
            errs.append(f"{w} endpoint: {a['metrics']['downswing_s'].get('endpoint')} vs {g['endpoint']}")
        for ev, pe in a["events"].items():
            ge = g["events"][ev]
            if (pe["t"] is None) != (ge["t"] is None):
                errs.append(f"{w} event {ev}: {pe['t']} vs {ge['t']}")
            elif pe["t"] is not None:
                if abs(pe["t"] - ge["t"]) > EVT_TOL[col]:
                    errs.append(f"{w} event {ev}: {pe['t']} vs {ge['t']:.6f}")
                if pe["conf"] != ge["conf"]:
                    errs.append(f"{w} event {ev} conf: {pe['conf']} vs {ge['conf']}")
            elif not _same_text(pe["reason"], ge["reason"]):
                errs.append(f"{w} event {ev} reason: {pe['reason']!r} vs {ge['reason']!r}")
        for key, (t_d, t_f) in MET_TOL.items():
            pm, gm = a["metrics"][key], g["metrics"][key]
            if pm["status"] != gm["status"]:
                errs.append(f"{w} {key} status: {pm['status']} vs {gm['status']}")
            elif pm["v"] is not None and abs(pm["v"] - gm["v"]) > max((t_d, t_f)[col], 6e-5):
                errs.append(f"{w} {key}: {pm['v']} vs {gm['v']:.6f}")
        pa = a["metrics"]["peak_rate_axes_dps"]
        if (pa["v"] is None) != (g["peak_axes"] is None) or (
                pa["v"] is not None and (max(abs(x - y) for x, y in zip(pa["v"], g["peak_axes"])) > 0.051
                                         or pa["clipped"] != g["peak_axes_clipped"])):
            errs.append(f"{w} peak axes: {pa} vs {g['peak_axes']} {g['peak_axes_clipped']}")
        if list(a["clip"]) != list(g["clip"]):
            errs.append(f"{w} clip phases: {list(a['clip'])} vs {list(g['clip'])}")
        else:
            for ph, ms in a["clip"].items():
                cms = [c * 1000.0 / fs for c in g["clip"][ph]]
                if max(abs(x - y) for x, y in zip(ms, cms)) > (0.051 if col == 0 else 0.7):
                    errs.append(f"{w} clip {ph}: {ms} vs {[round(x, 1) for x in cms]}")
        if a["loss"] != g["loss"]:
            errs.append(f"{w} loss: {a['loss']} vs {g['loss']}")
        # the record sent to the phone
        rec = g["record"]
        if rec is None:
            errs.append(f"{w} record did not fit")
            continue
        swing = a["cls"] in ("full_swing", "partial_swing", "putt")
        if rec["t"] != ("swing" if swing else "reject") or rec["schema"] != 2 or rec["cls"] != a["cls"]:
            errs.append(f"{w} record type: {rec['t']} {rec['schema']} {rec['cls']}")
        if swing and abs(rec["tempo"]["ratio"] - a["metrics"]["tempo_ratio"]["v"]) > 0.0051 + (t_f if col else 0):
            errs.append(f"{w} record tempo {rec['tempo']['ratio']}")
        # the club trace for the 3D view (int16 on the wire)
        pt, gt = e["trace"], g["trace"]
        if (pt is None) != (gt is None):
            errs.append(f"{w} trace: {'none' if pt is None else 'yes'} vs {'none' if gt is None else 'yes'}")
        elif pt is not None:
            if (len(pt["q"]), pt["step"]) != (gt["n"], gt["step"]):
                errs.append(f"{w} trace size: {len(pt['q'])} x {pt['step']} vs {gt['n']} x {gt['step']}")
            elif abs(pt["t0"] - gt["t0"]) > 1e-9 or abs(pt["dt"] - gt["dt"]) > 1e-12:
                errs.append(f"{w} trace time: {pt['t0']} {pt['dt']} vs {gt['t0']} {gt['dt']}")
            else:
                dq = np.abs(np.array(gt["q"]).reshape(-1, 4) / 32767.0 - pt["q"]).max()
                if dq > TRACE_TOL[col]:
                    errs.append(f"{w} trace q: max difference {dq:.2e}")
    return errs


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--float", action="store_true")
    ap.add_argument("--keep", type=Path)
    args = ap.parse_args(argv)
    exe = build(args.float)
    col = 1 if args.float else 0
    tmp = Path(tempfile.mkdtemp(prefix="lc_vec_"))
    vec_dir = args.keep or tmp
    vec_dir.mkdir(parents=True, exist_ok=True)
    failures = 0
    longest = 0
    for name, (rec, club, manual) in scenarios().items():
        vec = vec_dir / f"{name}.txt"
        write_vector(vec, rec, club, manual)
        exp = python_windows(rec, club, manual)
        run = subprocess.run([str(exe), str(vec)], capture_output=True, text=True, check=True)
        got = json.loads(run.stdout)
        longest = max(longest, int(run.stderr.split("longest record ")[1].split()[0]))
        if args.keep:
            (vec_dir / f"{name}.py.json").write_text(json.dumps(exp, indent=1, default=lambda o: o.tolist() if hasattr(o, "tolist") else float(o)))
            (vec_dir / f"{name}.cpp.json").write_text(json.dumps(got, indent=1))
        errs = compare(name, exp, got, col, rec.fs)
        summary = " ".join(f"{e['end']}/{e['analysis']['cls']}" for e in exp)
        print(f"{'FAIL' if errs else 'ok  '} {name:22s} {summary}")
        for e in errs[:8]:
            print("       ", e)
        failures += bool(errs)
    print(f"\nlongest record {longest} bytes (buffer 2048)")
    print("ALL MATCH" + (" (float build)" if args.float else "") if not failures else f"{failures} FAILED")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())

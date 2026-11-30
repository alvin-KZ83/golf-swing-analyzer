"""Build the C++ swing_core on the host and compare it with the Python reference (SR-8).

    python compare_cpp.py            # double build (exact port check)
    python compare_cpp.py --float    # float build (what the ESP32 runs)

Needs the `ziglang` package (pip install ziglang) for a C++ compiler.
"""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CORE = ROOT / "firmware" / "lib" / "swing_core"
HOST = ROOT / "firmware" / "test_host"
VEC = HOST / "vec"

# tolerance per metric: (absolute, unit) - float build gets the "float" column
TOL = {
    "backswing_s": (0.0005, 0.001), "downswing_s": (0.0005, 0.001), "tempo_ratio": (0.002, 0.005),
    "backswing_deg": (0.01, 0.1), "head_speed_mph": (0.02, 0.2), "head_speed_omega_mph": (0.02, 0.2),
    "head_speed_rigid_mph": (0.02, 0.2), "hand_speed_mps": (0.01, 0.05),
    "club_rate_impact_dps": (0.5, 1.0), "club_rate_peak_dps": (0.5, 1.0),
    "peak_before_impact_ms": (0.7, 0.7), "roll_rate_impact_dps": (0.5, 1.0),
    "face_twist_open_deg": (0.02, 0.1), "face_angle_open_deg": (0.02, 0.1),
    "shaft_angle_address_deg": (0.01, 0.05),
}
EVT_TOL = (0.0005, 0.001)  # s
# --capture: the live capture keeps a slightly different slice of the still address,
# so the gyro-bias estimate differs a little -> "measurement-equivalent" tolerances
# (far below the requirement limits: PR-1 10 ms, PR-4 2 deg, PR-3 5 %)
CAP_TOL = {k: 2.0 if k.endswith("_s") else 0.5 for k in TOL}
CAP_TOL.update({"backswing_s": 0.002, "downswing_s": 0.002, "tempo_ratio": 0.01,
                "head_speed_mph": 0.3, "head_speed_omega_mph": 0.3, "head_speed_rigid_mph": 0.3,
                "hand_speed_mps": 0.05, "club_rate_impact_dps": 2.0, "club_rate_peak_dps": 2.0,
                "roll_rate_impact_dps": 2.0, "peak_before_impact_ms": 1.0})
CAP_EVT_TOL = 0.002


def build(use_float: bool) -> Path:
    exe = Path(tempfile.gettempdir()) / ("swing_host_f.exe" if use_float else "swing_host_d.exe")
    cmd = [sys.executable, "-m", "ziglang", "c++", "-std=c++17", "-O2", "-I", str(CORE),
           str(CORE / "swing_core.cpp"), str(CORE / "swing_capture.cpp"),
           str(CORE / "swing_json.cpp"), str(HOST / "main.cpp"), "-o", str(exe)]
    if not use_float:
        cmd.insert(5, "-DSWING_REAL_DOUBLE")
    subprocess.run(cmd, check=True)
    return exe


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--float", action="store_true")
    ap.add_argument("--capture", action="store_true",
                    help="stream through the online capture (firmware path); compare detected swings")
    args = ap.parse_args()
    exe = build(args.float)
    col = 1 if args.float else 0
    worst = {}
    failures = 0
    for vec in sorted(VEC.glob("*.txt")):
        exp = json.loads(vec.with_suffix(".exp.json").read_text())
        cmd = [str(exe)] + (["--capture"] if args.capture else []) + [str(vec)]
        out = subprocess.run(cmd, capture_output=True, text=True, check=True).stdout
        got = json.loads(out)
        name = vec.stem
        if args.capture:
            # the capture may skip small motions that the full analysis rejects:
            # compare the detected swings only, and check each formatted record
            exp = [r for r in exp if r["ok"]]
            got = [r for r in got if r["ok"]]
            for g in got:
                rec = g["record"]
                assert rec and rec["schema"] == 1 and abs(rec["tempo"]["ratio"] - g["metrics"]["tempo_ratio"]) < 0.006
        if [r["ok"] for r in exp] != [r["ok"] for r in got]:
            print(f"FAIL {name}: ok flags python={[r['ok'] for r in exp]} cpp={[r['ok'] for r in got]}")
            print("     reasons:", [r["reason"] for r in exp], [r["reason"] for r in got])
            failures += 1
            continue
        bad = []
        for e, g in zip(exp, got):
            if not e["ok"]:
                continue
            for k, (ta, tf) in TOL.items():
                d = abs(e["metrics"][k] - g["metrics"][k])
                worst[k] = max(worst.get(k, 0), d)
                lim = CAP_TOL[k] if args.capture else (tf if args.float else ta)
                if d > lim:
                    bad.append(f"{k}: py={e['metrics'][k]:.4f} cpp={g['metrics'][k]:.4f}")
            for k in ("t_start", "t_top", "t_impact", "t_return"):
                d = abs(e["events"][k] - g["events"][k])
                worst[k] = max(worst.get(k, 0), d)
                if d > (CAP_EVT_TOL if args.capture else EVT_TOL[col]):
                    bad.append(f"{k}: py={e['events'][k]:.5f} cpp={g['events'][k]:.5f}")
            if e["metrics"]["impact"] != g["metrics"]["impact"]:
                bad.append("impact flag")
            if e["quality"]["confidence"] != g["quality"]["confidence"]:
                bad.append(f"confidence {e['quality']['confidence']} vs {g['quality']['confidence']}")
            if e["quality"]["gaps"] != g["quality"]["gaps"]:
                bad.append("gaps")
        status = "ok  " if not bad else "FAIL"
        failures += bool(bad)
        print(f"{status} {name:24s} results={len(got)} ok={sum(r['ok'] for r in got)}"
              + ("" if not bad else "\n     " + "\n     ".join(bad)))
    print("\nlargest |C++ - Python| difference per quantity:")
    for k, v in worst.items():
        print(f"  {k:26s} {v:.3g}")
    print(f"\n{'ALL MATCH' if failures == 0 else f'{failures} vector(s) differ'} "
          f"({'float' if args.float else 'double'} build)")
    sys.exit(1 if failures else 0)


if __name__ == "__main__":
    main()

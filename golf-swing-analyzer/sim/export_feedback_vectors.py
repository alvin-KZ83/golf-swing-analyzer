"""UX-11: build the C++ feedback logic on the PC and run it over the simulated
progression history; the browser test page (web/dev/tests.html) runs the JS twin
on the same input and must reproduce every verdict and zone width.

    python export_feedback_vectors.py
Writes web/dev/fb_in.csv and web/dev/fb_expected.csv.
"""
from __future__ import annotations

import json
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CORE = ROOT / "firmware" / "lib" / "swing_core"
DEV = ROOT / "web" / "dev"


def main():
    hist = json.loads((ROOT / "web" / "demo_history.json").read_text(encoding="utf-8"))
    order = {s["id"]: i for i, s in enumerate(hist["sessions"])}
    swings = sorted(hist["swings"], key=lambda r: (order[r["session"]], r["ts"], r["id"]))
    DEV.mkdir(parents=True, exist_ok=True)
    lines = []
    for r in swings:
        kind = "putt" if r["club"] == "putter" or r["mode"] == "putt" else "full"
        lines.append(f"{r['club']},{kind},{r['tempo']['ratio']},{r['face']['angle_deg']},{int(r['impact'])}")
    fin = DEV / "fb_in.csv"
    fin.write_text("\n".join(lines) + "\n", encoding="ascii", newline="\n")

    exe = Path(tempfile.gettempdir()) / "feedback_host.exe"
    subprocess.run([sys.executable, "-m", "ziglang", "c++", "-std=c++17", "-O2", "-I", str(CORE),
                    str(CORE / "feedback.cpp"), str(ROOT / "firmware" / "test_host" / "feedback_main.cpp"),
                    "-o", str(exe)], check=True)
    out = subprocess.run([str(exe), str(fin)], capture_output=True, text=True, check=True).stdout
    (DEV / "fb_expected.csv").write_text(out.replace("\r\n", "\n"), encoding="ascii", newline="\n")
    rows = out.strip().splitlines()[1:]
    print(f"{len(lines)} swings -> C++ verdicts: {sum(r.startswith('1') for r in rows)} in zone")


if __name__ == "__main__":
    main()

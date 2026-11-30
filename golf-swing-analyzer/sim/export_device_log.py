"""D-5: build the firmware screen code (firmware/src/ui.cpp) on the PC against a fake
M5 canvas that logs every draw call, run it over web/dev/device_scenarios.txt and
write web/dev/device_cpp_log.txt. The device mock (web/dev/device.html) draws the
same scenarios with its JS twin and must produce the identical log.

    python export_device_log.py
"""
from __future__ import annotations

import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
FW = ROOT / "firmware"
DEV = ROOT / "web" / "dev"


def main():
    exe = Path(tempfile.gettempdir()) / "ui_host.exe"
    subprocess.run([sys.executable, "-m", "ziglang", "c++", "-std=c++17", "-O1", "-Wall",
                    "-I", str(FW / "test_host" / "fake_m5"), "-I", str(FW / "src"),
                    str(FW / "src" / "ui.cpp"), str(FW / "test_host" / "ui_main.cpp"), "-o", str(exe)], check=True)
    out = subprocess.run([str(exe), str(DEV / "device_scenarios.txt")], capture_output=True, text=True,
                         check=True).stdout
    (DEV / "device_cpp_log.txt").write_text(out.replace("\r\n", "\n"), encoding="utf-8", newline="\n")
    blocks = out.count("== ")
    print(f"{blocks} scenarios, {len(out.splitlines()) - blocks} draw calls -> web/dev/device_cpp_log.txt")


if __name__ == "__main__":
    main()

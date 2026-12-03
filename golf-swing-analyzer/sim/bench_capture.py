"""Capture StickS3 bench runs over USB and report them (docs/08_bringup.md, docs/03 §7).

    python sim/bench_capture.py --port COM5 bench 1600 30          # Gate A run -> log + report
    python sim/bench_capture.py --port COM5 bench 400 60 --out sixface.log
    python sim/bench_capture.py --port COM5 regs                    # register readback line
    python sim/bench_capture.py --port COM5 log 10                  # record 10 s of serial output
    python sim/bench_capture.py --list                              # list serial ports

It sends the command, writes every line it receives to a log file (logs/ by default), stops at
`bench_end`, checks the CRC and prints sim/raw_report.py's report. Opening the port does not
reset the stick (DTR and RTS stay low). Needs pyserial (installed with PlatformIO, or
`pip install pyserial`).
"""
from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import raw_report as rr  # noqa: E402


def open_port(port: str, baud: int = 115200):
    import serial
    s = serial.Serial()
    s.port = port
    s.baudrate = baud          # ignored by the StickS3's USB CDC, used by USB-serial chips
    s.timeout = 0.2
    s.dtr = False              # set before open: DTR/RTS edges can reset an ESP32
    s.rts = False
    s.open()
    return s


def run(ser, command: str | None, until: str | None, timeout_s: float, log_path: Path,
        echo=print) -> list[str]:
    """Send `command`, record lines to log_path until a line starts with `until` (or timeout)."""
    lines: list[str] = []
    buf = b""
    ser.reset_input_buffer()
    if command:
        ser.write((command + "\n").encode())
    t_end = time.monotonic() + timeout_s
    log_path.parent.mkdir(parents=True, exist_ok=True)
    with open(log_path, "w", newline="\n") as f:
        while time.monotonic() < t_end:
            chunk = ser.read(4096)
            if not chunk:
                continue
            buf += chunk
            *done, buf = buf.split(b"\n")
            for raw in done:
                line = raw.decode("utf-8", errors="replace").rstrip("\r")
                f.write(line + "\n")
                lines.append(line)
                if not line.startswith(("p,", "s,")):
                    echo(line)
                elif len(lines) % 5000 == 0:
                    echo(f"... {len(lines)} lines")
                if until and line.startswith(until):
                    return lines
    if buf:
        lines.append(buf.decode("utf-8", errors="replace"))
    return lines


def main(argv=None, ser=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--port", help="serial port, e.g. COM5 or /dev/ttyACM0")
    ap.add_argument("--list", action="store_true", help="list serial ports and exit")
    ap.add_argument("--out", type=Path, help="log file (default logs/<command>_<time>.log)")
    ap.add_argument("cmd", nargs="?", choices=["bench", "regs", "log"])
    ap.add_argument("args", nargs="*", type=float)
    a = ap.parse_args(argv)
    if a.list:
        from serial.tools import list_ports
        for p in list_ports.comports():
            print(f"{p.device:<14} {p.description}  (VID:PID {p.vid or 0:04x}:{p.pid or 0:04x})")
        return 0
    if not a.cmd or (ser is None and not a.port):
        ap.error("give --port and a command (bench HZ SECONDS | regs | log SECONDS)")
    stamp = time.strftime("%Y%m%d_%H%M%S")
    if a.cmd == "bench":
        if len(a.args) != 2:
            ap.error("bench HZ SECONDS")
        hz, secs = int(a.args[0]), a.args[1]
        command, until = f"bench {hz} {secs:g}", "bench_end"
        timeout = secs + 30 + secs * hz * 40 / 1.0e6     # run + dump (~40 B per sample line)
        out = a.out or Path("logs") / f"bench_{hz}hz_{stamp}.log"
    elif a.cmd == "regs":
        command, until, timeout = "regs", "regs ", 5.0
        out = a.out or Path("logs") / f"regs_{stamp}.log"
    else:
        command, until, timeout = None, None, (a.args[0] if a.args else 10.0)
        out = a.out or Path("logs") / f"serial_{stamp}.log"
    own = ser is None
    ser = ser or open_port(a.port)
    try:
        lines = run(ser, command, until, timeout, out)
    finally:
        if own:
            ser.close()
    print(f"saved {len(lines)} lines -> {out}")
    if a.cmd != "bench":
        return 0
    runs = rr.parse_bench_dumps("\n".join(lines))
    if not runs:
        print("no bench dump received: is the stick on, and is no other program holding the port?")
        return 1
    st = rr.bench_stats(runs[-1])
    print(rr.bench_markdown(0, st))
    return 0 if st["crc_ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())

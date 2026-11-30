"""Builds and runs the firmware's pure-C++ host tests (no device needed)."""
import subprocess
import sys
import tempfile
from pathlib import Path

import pytest

FW = Path(__file__).resolve().parents[2] / "firmware"


def _build_and_run(name, sources):
    exe = Path(tempfile.gettempdir()) / f"{name}.exe"
    try:
        subprocess.run([sys.executable, "-m", "ziglang", "c++", "-std=c++17", "-O1", "-Wall",
                        "-I", str(FW / "src"), "-I", str(FW / "lib" / "swing_core"),
                        *map(str, sources), "-o", str(exe)],
                       check=True, capture_output=True, text=True)
    except FileNotFoundError:
        pytest.skip("ziglang not installed")
    except subprocess.CalledProcessError as e:
        pytest.fail(e.stderr)
    return subprocess.run([str(exe)], capture_output=True, text=True)


def test_p3_memory_budget():
    core = FW / "lib" / "swing_core"
    r = _build_and_run("p3_memory_test", [core / "swing_core.cpp", core / "swing_capture.cpp",
                                          FW / "test_host" / "p3_memory_test.cpp"])
    print(r.stdout)
    assert r.returncode == 0, r.stdout
    assert "ALL PASS" in r.stdout


def test_lsm6_fifo_assembler():
    r = _build_and_run("lsm6_fifo_test", [FW / "src" / "lsm6_fifo.cpp", FW / "test_host" / "lsm6_fifo_test.cpp"])
    assert r.returncode == 0, r.stdout
    assert "ALL PASS" in r.stdout


def test_bmi270_fifo_and_bench_dump():
    """StickS3 P0 code (docs/06_benchmark.md §6): FIFO parser, bench ODR codes, register
    readback check, bench dump framing and CRC32 (firmware/src/bmi270_fifo.h, bench_dump.h)."""
    r = _build_and_run("bmi270_test", [FW / "test_host" / "bmi270_test.cpp"])
    print(r.stdout)
    assert r.returncode == 0, r.stdout
    assert "ALL PASS" in r.stdout

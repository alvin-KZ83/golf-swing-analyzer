"""Experiment step 1 (docs/10_experiment.md): the firmware's .gsx writer and USB transfer
(firmware/src/exp/exp_format.h, checked by test_host/exp_test.cpp) against the Python reader
(swingsim/gsx.py)."""
import subprocess
import sys
import zlib
from pathlib import Path

import numpy as np
import pytest

from swingsim import gsx

FW = Path(__file__).resolve().parents[2] / "firmware"


@pytest.fixture(scope="module")
def synthetic(tmp_path_factory):
    """Builds and runs exp_test; returns (file bytes, transfer text)."""
    pytest.importorskip("ziglang")
    d = tmp_path_factory.mktemp("exp")
    exe = d / "exp_test.exe"
    r = subprocess.run([sys.executable, "-m", "ziglang", "c++", "-std=c++17", "-O1", "-Wall", "-I", str(FW / "src"),
                        str(FW / "test_host" / "exp_test.cpp"), "-o", str(exe)], capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    r = subprocess.run([str(exe), str(d / "t.gsx"), str(d / "t.txt")], capture_output=True, text=True)
    print(r.stdout)
    assert r.returncode == 0 and "ALL PASS" in r.stdout, r.stdout
    return (d / "t.gsx").read_bytes(), (d / "t.txt").read_text()


def _pattern(i, a):  # exp_test.cpp pattern()
    return ((i * 37 + a * 4099) % 60001) - 30000


def test_reader_matches_writer(synthetic):
    data, _ = synthetic
    rec = gsx.read(data)
    assert rec.meta["format"] == "gsx" and rec.meta["v"] == 1 and rec.meta["rec"] == 7
    i = np.arange(2000)[:, None]
    a = np.arange(6)[None, :]
    assert rec.imu.shape == (2000, 6)
    assert np.array_equal(rec.imu, _pattern(i, a))
    assert np.allclose(rec.gyro_dps, rec.imu[:, :3] / 16.384)
    assert np.allclose(rec.accel_g, rec.imu[:, 3:] / 2048)
    # one gap of 5 frames after frame 1200
    k = rec.frame_k()
    assert k[0] == 1000 and k[1199] == 2199 and k[1200] == 2205 and k[-1] == 3004
    assert len(rec.polls) == 300 and rec.polls["k_end"][299] == 1000 + 7 * 299
    assert rec.polls["fifo_bytes"][4] == 52 and rec.polls["frames"][4] == 4
    n = np.arange(16000)
    assert np.array_equal(rec.mic, ((n * 113) % 65536 - 32768).astype(np.int16))
    assert len(rec.mic_blocks) == 62 and rec.mic_blocks["flags"][0] == 1 and rec.mic_blocks["flags"][1] == 0
    assert rec.mic_blocks["n_end"][-1] == 62 * 256
    # slow sensors and events use the names from META
    t, v = rec.slow_series("imu_temp_c")
    assert list(v) == [31.25] and t[0] == 0.0
    assert list(rec.slow_series("battery_mv")[1]) == [4012.0]
    assert rec.event_list() == [(0.0, "start", 0), (2.6, "green_on", 0), (5.0, "stop", 0)]
    assert rec.event_time_s("green_on") == pytest.approx(2.6)
    assert rec.extra == {"XTRA": b"future"}  # unknown sections are kept, not fatal


def test_transfer_roundtrip(synthetic):
    data, text = synthetic
    # log lines around the transfer, CRLF endings: both must be tolerated
    noisy = "exp: sending\r\n{\"t\":\"exp_info\"}\n" + text.replace("\n", "\r\n") + "exp: done\n"
    files = gsx.parse_transfer(noisy)
    assert len(files) == 1
    f = files[0]
    assert (f.id, f.name, f.data) == (7, "r0007.gsx", data)
    assert f.crc32 == zlib.crc32(data)
    lines = [ln for ln in text.splitlines() if ln.startswith("d ")]
    assert len(lines) == -(-len(data) // 768) and all(len(ln) <= 2 + 1024 for ln in lines)


def test_transfer_errors(synthetic):
    _, text = synthetic
    lines = text.splitlines()
    d = [i for i, ln in enumerate(lines) if ln.startswith("d ")]
    dropped = "\n".join(lines[:d[3]] + lines[d[3] + 1:])
    with pytest.raises(ValueError, match="bytes received|lines received"):
        gsx.parse_transfer(dropped)
    bad = list(lines)
    s = bad[d[5]]
    bad[d[5]] = s[:10] + ("A" if s[10] != "A" else "B") + s[11:]
    with pytest.raises(ValueError, match="CRC"):
        gsx.parse_transfer("\n".join(bad))
    with pytest.raises(ValueError, match="incomplete"):
        gsx.parse_transfer("\n".join(lines[:-1]))


def test_reader_rejects_damage(synthetic):
    data, _ = synthetic
    with pytest.raises(ValueError, match="magic"):
        gsx.read(b"GSX0" + data[4:])
    with pytest.raises(ValueError, match="truncated"):
        gsx.read(data[:-3])


def test_clock_fit_recovers_rates():
    """The stamps come after the samples (read latency 0.2-2 ms, random): the fitted line follows
    their lower edge, so rate and timing come out right."""
    rng = np.random.default_rng(3)
    k = np.cumsum(rng.integers(5, 9, size=2000)) + 12345
    true = 5_000_000 + k * 1e6 / 1598.7  # the BMI270's own clock is a little off nominal
    t = true + rng.uniform(200, 2000, size=k.size)
    c = gsx.fit_clock(k, t)
    assert c.rate_hz == pytest.approx(1598.7, rel=2e-5)
    assert np.max(np.abs(c.time_us(k) - true - 200)) < 150
    assert 500 < c.late_us_median < 1300

    # a recording whose IMU and mic stamps come from that clock: both time axes start at t0
    polls = np.zeros(k.size, gsx.POLL)
    polls["t_us"], polls["k_end"], polls["frames"] = t, k, 7
    nb = 300
    blocks = np.zeros(nb, gsx.MIC_CHUNK)
    blocks["n_end"] = 256 * (np.arange(nb) + 1)
    blocks["t_us"] = 5_100_000 + (blocks["n_end"] - 1) * 1e6 / 16003.0 + rng.uniform(100, 900, nb)
    imu = np.zeros((int(k[-1] - 12345 - 100), 6), np.int16)
    gaps = np.array([(0, 12345 + 100, 0, 0)], gsx.GAP)
    rec = gsx.Recording({"t0_us": 5_100_000, "mic": {"rate_hz": 16000}}, imu, gaps, polls,
                        np.zeros(256 * nb, np.int16), blocks, np.zeros(0, gsx.SLOW), np.zeros(0, gsx.EVENT))
    ti = rec.imu_time_s()
    assert ti[0] == pytest.approx((5_000_000 + 12445 * 1e6 / 1598.7 - 5_100_000) / 1e6, abs=3e-4)  # frame k=12445
    assert rec.mic_clock().rate_hz == pytest.approx(16003.0, rel=1e-4)
    assert rec.mic_time_s()[0] == pytest.approx(0.0, abs=3e-4)

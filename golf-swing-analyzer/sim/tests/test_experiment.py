"""Experiment step 1 (docs/10_experiment.md): the firmware's .gsx writer and USB transfer
(firmware/src/exp/exp_format.h, checked by test_host/exp_test.cpp) against the Python reader
(swingsim/gsx.py)."""
import io
import json
import shutil
import subprocess
import sys
import tempfile
import wave
import zipfile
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


# ---------------------------------------------------------------- the download page (web/experiment.js)
WEB = Path(__file__).resolve().parents[2] / "web"
_NODE = shutil.which("node")


def _has_playwright():
    if not _NODE:
        return False
    return subprocess.run([_NODE, "-e", "require('playwright')"], capture_output=True).returncode == 0


def _check_zip(zbytes, gsx_bytes):
    """The ZIP the page saves: valid, every file there, and the same data as the Python reader."""
    z = zipfile.ZipFile(io.BytesIO(zbytes))
    assert z.testzip() is None  # CRCs
    names = set(z.namelist())
    want = {"README.txt"} | {f"r0007/r0007{s}" for s in (".gsx", "_imu.csv", "_raw.csv", "_raw.json", "_mic.wav",
                                                       "_events.csv", "_slow.csv", "_meta.json")}
    assert names == want, names ^ want
    assert z.read("r0007/r0007.gsx") == gsx_bytes
    rec = gsx.read(gsx_bytes)
    with wave.open(io.BytesIO(z.read("r0007/r0007_mic.wav"))) as w:
        assert (w.getnchannels(), w.getsampwidth(), w.getframerate(), w.getnframes()) == (1, 2, 16000, len(rec.mic))
        assert np.array_equal(np.frombuffer(w.readframes(w.getnframes()), "<i2"), rec.mic)
    imu = np.genfromtxt(io.StringIO(z.read("r0007/r0007_imu.csv").decode()), delimiter=",", names=True)
    assert len(imu) == len(rec.imu)
    assert np.array_equal(imu["seq"], rec.frame_k())
    assert np.allclose(imu["ax_g"], rec.accel_g[:, 0], atol=1e-5) and np.allclose(imu["gz_dps"], rec.gyro_dps[:, 2], atol=1e-3)
    assert np.allclose(imu["t_s"], rec.imu_time_s(), atol=2e-6)
    assert list(imu["gap"].nonzero()[0]) == [1200] and imu["gap"][1200] == 5
    ev = z.read("r0007/r0007_events.csv").decode().splitlines()
    assert ev == ["t_s,event,arg", "0.000000,start,0", "2.600000,green_on,0", "5.000000,stop,0"]
    sl = z.read("r0007/r0007_slow.csv").decode().splitlines()
    assert sl[0] == "t_s,sensor,value" and sl[1] == "0.000000,imu_temp_c,31.25" and len(sl) == 4
    meta = json.loads(z.read("r0007/r0007_meta.json"))
    assert meta["rec"] == 7 and meta["derived"]["imu"]["frames"] == 2000 and meta["derived"]["imu"]["lost"] == 5
    assert meta["derived"]["mic"]["clock"]["rate_hz"] == pytest.approx(rec.mic_clock().rate_hz, rel=1e-6)
    assert meta["derived"]["unknown_sections"] == ["XTRA"]
    # the brief's raw CSV reads back in sim/raw_report.py with the right samples and sequence
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    import raw_report as rr
    d = Path(tempfile.mkdtemp())
    (d / "r0007_raw.csv").write_bytes(z.read("r0007/r0007_raw.csv"))
    (d / "r0007_raw.json").write_bytes(z.read("r0007/r0007_raw.json"))
    ex = rr.read_swing_export(d / "r0007_raw.csv")
    assert np.array_equal(ex.seq, rec.frame_k())
    assert np.array_equal(ex.raw, rec.imu)  # both in firmware order gx gy gz ax ay az
    assert ex.swing_id == 7 and list(np.flatnonzero(ex.flags & (1 << 15))) == [1200]
    assert ex.meta["raw"]["samples_lost"] == 5 and ex.meta["record_kind"] == "experiment"


@pytest.mark.skipif(_NODE is None, reason="node not installed")
def test_page_functions_match_python(synthetic, tmp_path):
    """experiment.js in Node: transfer decoding, .gsx reader, clock fits and the ZIP it builds."""
    data, text = synthetic
    (tmp_path / "t.txt").write_text(text)
    script = ("require(process.argv[1]);require(process.argv[2]);const fs=require('fs');"
              "const X=GSExperiment;const tc=new X.TransferCollector();let file=null;"
              "for(const l of fs.readFileSync(process.argv[3],'utf8').split('\\n')){const r=tc.line(l);if(r&&r.type==='done')file=r.file;}"
              "const rec=X.parseGsx(file.data);const d=X.derive(rec);"
              "const b=X.buildFiles(file.name,file.data,{session:'synthetic'});"
              "fs.writeFileSync(process.argv[4],X.zip([{name:'README.txt',data:X.README}].concat(b.files),new Date(2026,11,4,10,0,0)));"
              "process.stdout.write(JSON.stringify({name:file.name,crc:file.crc32,n:rec.nFrames,k0:d.k[0],kl:d.k[rec.nFrames-1],"
              "imu:d.imuClock,mic:d.micClock,micT0:d.micT0,t0:d.t0_us,summary:b.summary,"
              "crc123:X.crc32(new TextEncoder().encode('123456789'))}));")
    r = subprocess.run([_NODE, "-e", script, str(WEB / "raw_export.js"), str(WEB / "experiment.js"), str(tmp_path / "t.txt"),
                        str(tmp_path / "out.zip")], capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    js = json.loads(r.stdout)
    rec = gsx.read(data)
    assert js["crc123"] == 0xCBF43926 and js["crc"] == zlib.crc32(data) and js["name"] == "r0007.gsx"
    assert (js["n"], js["k0"], js["kl"]) == (2000, 1000, 3004)
    for key, c in (("imu", rec.imu_clock()), ("mic", rec.mic_clock())):
        assert js[key]["period_us"] == pytest.approx(c.period_us, rel=1e-9)
        assert js[key]["t_us0"] == pytest.approx(c.t_us0, abs=1e-3)
        assert js[key]["late_us_max"] == pytest.approx(c.late_us_max, abs=1e-3)
    assert js["summary"]["lost"] == 5
    _check_zip((tmp_path / "out.zip").read_bytes(), data)


@pytest.mark.skipif(not _has_playwright(), reason="node + playwright not installed")
def test_page_with_fake_stick(synthetic, tmp_path):
    """experiment.html in Chromium against a simulated stick on a fake serial port: connect, sets
    the clock, lists, downloads all as a ZIP, deletes after a confirmation; no page errors."""
    data, text = synthetic
    (tmp_path / "t.gsx").write_bytes(data)
    (tmp_path / "t.txt").write_text(text)
    r = subprocess.run([_NODE, str(WEB / "dev" / "experiment_e2e.js"), str(tmp_path / "t.gsx"), str(tmp_path / "t.txt"),
                        str(tmp_path)], capture_output=True, text=True, timeout=120)
    assert r.returncode == 0, r.stderr
    res = json.loads(r.stdout.strip().splitlines()[-1])
    print(json.dumps(res, indent=1)[:3000])
    assert "failure" not in res, res
    assert res["errors"] == []
    assert res["commands"][:2] == ["exp info", res["commands"][1]] and res["commands"][1].startswith("exp time 20")
    assert "exp ls" in res["commands"] and "exp get 7" in res["commands"] and "exp rm all" in res["commands"]
    assert "firmware 0.4.0-exp1" in res["info"] and "battery 88%" in res["info"]
    assert res["rows"][0][1:6] == ["#7", "2026-12-04 10:15:00", "5.0 s", "stop", "0.1 MB"]
    assert res["rowsAfterDownload"] == ["downloaded"]
    assert res["zipName"].startswith("golfsense_experiment_") and res["zipName"].endswith(".zip")
    assert "Delete 1 recording" in res["dialog"] and "0 recordings on the stick" in res["stateAfterDelete"]
    _check_zip((tmp_path / "download.zip").read_bytes(), data)

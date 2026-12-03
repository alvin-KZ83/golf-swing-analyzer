"""Tests of sim/raw_report.py (P0 step d, docs/06_benchmark.md §6).

ALL DATA HERE IS SYNTHETIC: simulator recordings and hand-made dumps. These tests check that
the tool parses and counts correctly; they are not physical validation of the StickS3.
"""
import json
import shutil
import subprocess
import sys
from pathlib import Path

import numpy as np
import pytest

import raw_report as rr
from swingsim.analysis import AnalysisConfig, analyze
from swingsim.config import BMI270_CRT, CLUBS, MOUNTS, SensorSetup
from swingsim.imu import simulate_imu
from swingsim.kinematics import simulate_swing
from swingsim.scenarios import golfer_swing, jitter

ROOT = Path(__file__).resolve().parents[2]
V03 = SensorSetup(imu=BMI270_CRT, odr_hz=1600, mount=MOUNTS["shaft60"], mount_cal_residual_deg=0.7)


def _header(hz=400, **kw):
    h = dict(v=1, fw="0.4.0", board="M5Stack StickS3", imu="BMI270", hz_req=hz, seconds=2.0, lsb_g=16.384,
             lsb_a=2048.0, range_dps=2000, range_g=16, order="gx,gy,gz,ax,ay,az", set_ok=True, cfg_ok=True,
             init_status=1, regs="00=24", odr_meas=float(hz), skipped=0, i2c_fail=0, junk=0, fifo_hwm=0,
             poll_gap_max_us=0, n_frames=0, n_polls=0, full=False)
    h.update(kw)
    return h


def _still_run(hz, seconds, rate_err=0.01, lost=(), seed=0, pose=(0, 0, 2048)):
    """SYNTHETIC still bench run: noise, a rate error, polls every ~4 ms with jitter."""
    rng = np.random.default_rng(seed)
    fs = hz * (1 + rate_err)
    n = int(seconds * fs)
    k = np.arange(n)
    keep = np.ones(n, bool)
    for a, b in lost:
        keep[a:b] = False
    raw = np.column_stack([rng.normal(0, 8, (n, 3)), np.array(pose) + rng.normal(0, 4, (n, 3))]).round()
    t_poll = np.cumsum(np.full(int(seconds / 0.004), 4000.0) + rng.normal(0, 150, int(seconds / 0.004)))
    t_poll = 1_000_000 + t_poll - t_poll[0]
    k_end = np.minimum(np.floor((t_poll - 1_000_000) * 1e-6 * fs).astype(int), n)
    frames = np.diff(np.concatenate([[0], k_end]))
    polls = np.column_stack([t_poll.astype(np.int64), frames * 13, frames, k_end, np.zeros_like(k_end)])
    return polls, k[keep], raw[keep].astype(int), fs


def test_bench_dump_from_the_firmware_writer():
    """The C++ writer's dump (test_host/bmi270_test --dump) parses, with its CRC (synthetic)."""
    exe = Path(__import__("tempfile").gettempdir()) / "bmi270_test_rr.exe"
    try:
        subprocess.run([sys.executable, "-m", "ziglang", "c++", "-std=c++17", "-O1",
                        "-I", str(ROOT / "firmware" / "src"), str(ROOT / "firmware" / "test_host" / "bmi270_test.cpp"),
                        "-o", str(exe)], check=True, capture_output=True, text=True)
    except FileNotFoundError:
        pytest.skip("ziglang not installed")
    text = subprocess.run([str(exe), "--dump"], capture_output=True, text=True, check=True).stdout
    runs = rr.parse_bench_dumps("boot noise\r\n" + text.replace("\n", "\r\n") + "after\n")
    assert len(runs) == 1 and runs[0].crc_ok, runs[0].crc_note
    r = runs[0]
    assert r.header["hz_req"] == 400 and r.header["regs"].startswith("00=24 02=00 21=01 40=aa")
    st = rr.bench_stats(r)
    assert st["samples"] == 5 and st["gaps"] == 1 and st["lost"] == 2
    c = st["clipping"]
    assert (c["gx"]["clip_pos"], c["gx"]["clip_neg"], c["gy"]["clip_neg"]) == (1, 1, 1)
    assert c["ax"]["clip_pos"] == 1 and c["ax"]["near_neg"] == 1 and c["gz"]["near_pos"] == 1
    assert c["gx"]["longest_clip"] == 2   # +32767 then -32768 in consecutive samples
    # one changed character fails the CRC
    bad = text.replace("s,6,5,6,7", "s,6,5,6,8")
    assert not rr.parse_bench_dumps(bad)[0].crc_ok


def test_bench_stats_synthetic():
    """SYNTHETIC 400 Hz still run with a +1 % rate error and 10 lost samples (0.5 %)."""
    polls, k, raw, fs = _still_run(400, 5.0, rate_err=0.01, lost=[(1000, 1010)])
    text = "hello\n" + rr.write_bench_dump(_header(400), polls, k, raw) + "bench: done\n"
    (run,) = rr.parse_bench_dumps(text)
    assert run.crc_ok
    st = rr.bench_stats(run)
    assert st["rate_hz"] == pytest.approx(fs, rel=0.003)
    assert st["lost"] == 10 and st["gaps"] == 1 and st["loss_frac"] == pytest.approx(10 / int(5 * fs), rel=1e-6)
    assert st["loss_target_met"] is True
    _, k2, raw2, _ = _still_run(400, 5.0, lost=[(1000, 1040)])         # 2 %: misses the target
    assert rr.bench_stats(rr.BenchRun({}, polls, k2, raw2, True, "ok"))["loss_target_met"] is False
    assert st["poll_ms"]["mean"] == pytest.approx(4.0, abs=0.05) and 0.05 < st["poll_ms"]["sd"] < 0.3
    assert st["static"]["az"]["mean"] == pytest.approx(1000.0, abs=1.0)        # mg
    assert st["static"]["gx"]["sd"] == pytest.approx(8 / 16.384, rel=0.1)      # dps
    assert all(v["clip_pos"] == 0 for v in st["clipping"].values())
    # a foreign line inside the dump is ignored, the CRC still holds
    lines = text.split("\n")
    lines.insert(50, "E (1234) some log line")
    (run2,) = rr.parse_bench_dumps("\n".join(lines))
    assert run2.crc_ok and run2.foreign_lines == 1


def _swing_export(tmp_path, golfer="male_avg", club="driver", seed=3, gap=False):
    """SYNTHETIC swing, written in the app's export format (CSV + JSON)."""
    sw = jitter(golfer_swing(golfer, club), np.random.default_rng(seed))
    setup = V03.with_(fifo_gap_s=0.012, fifo_gap_at_s=0.2) if gap else V03
    rec = simulate_imu(simulate_swing(sw, setup.mount, seed=seed), setup, seed=seed + 1)
    raw = np.column_stack([rec.gyro, rec.acc]).astype(int)
    csv = rr.write_swing_export(raw, rec.k, rec.fs, "synthetic", 42, k0=123456)
    p = tmp_path / "golfsense_raw_42.csv"
    p.write_text(csv)
    md = dict(schema_version=1, club_id=club, measured_odr_hz=rec.fs, gyro_range_dps=2000, acc_range_g=16,
              R_club_sensor=rec.R_cs_nominal.tolist(), mount_calibrated=True,
              raw=dict(seq_is_absolute=True, gaps_complete=True, lsb_per_dps=16.384, lsb_per_g=2048.0))
    p.with_suffix(".json").write_text(json.dumps(md))
    return p, rec


def test_swing_export_roundtrip_and_phases(tmp_path):
    """SYNTHETIC: export -> report gives the same analysis as the recording itself."""
    p, rec = _swing_export(tmp_path, gap=True)
    ex = rr.read_swing_export(p)
    st, rec2, ev = rr.swing_stats(ex)
    assert st["lost"] > 0 and len(st["gaps"]) == len(rec.gaps)
    assert st["flags_match"] and st["time_from_seq"] and st["seq_absolute"]
    ref = [r for r in analyze(rec, AnalysisConfig.for_mode(CLUBS["driver"], MOUNTS["shaft60"], **rr.V03_KW)) if r.ok]
    assert ev is not None and ref
    for key in ("t_start", "t_top", "t_impact"):
        assert ev[key] == pytest.approx(ref[0].events[key], abs=1e-9)
    assert st["analysis"]["metrics"]["face_angle_open_deg"] == pytest.approx(
        ref[0].metrics["face_angle_open_deg"], abs=1e-9)
    assert "calibrated" in st["mount"]
    # without R_club_sensor the report falls back to the nominal mount and says so
    ex.meta.pop("R_club_sensor")
    st2, _, _ = rr.swing_stats(ex)
    assert st2["mount"].startswith("nominal")
    by = st["clipping_by_phase"]
    assert set(by) == set(rr.PHASES)
    assert sum(by[p_]["samples"] for p_ in by) == st["samples"]
    assert all(v["clip_pos"] + v["clip_neg"] == 0 for v in by["address"]["axes"].values())
    assert st["address"]["quiet_design"] > 0.9
    rr.plot_swing(tmp_path / "s.png", rec2, ev, "synthetic")
    assert (tmp_path / "s.png").stat().st_size > 10_000


def test_tour_driver_clips_in_the_downswing(tmp_path):
    """SYNTHETIC tour driver: the gyro clips in the downswing, not at address (design R1)."""
    p, _ = _swing_export(tmp_path, golfer="tour", seed=5)
    st, _, ev = rr.swing_stats(rr.read_swing_export(p))
    assert ev is not None
    down = st["clipping_by_phase"]["downswing"]["axes"]
    assert sum(down[a]["clip_pos"] + down[a]["clip_neg"] for a in ("gx", "gy", "gz")) > 0
    assert st["analysis"]["quality"]["gyro_saturated_ms"] > 0


@pytest.mark.skipif(shutil.which("node") is None, reason="node not installed")
def test_app_export_matches_python_writer(tmp_path):
    """web/raw_export.js and raw_report.write_swing_export give the same CSV (synthetic payload)."""
    _, rec = _swing_export(tmp_path, gap=True, seed=8)
    raw = np.column_stack([rec.gyro, rec.acc]).astype(np.int16)
    k = np.asarray(rec.k, dtype=np.int64)
    d = np.diff(k)
    gaps = [[int(i + 1), int(d[i] - 1)] for i in np.flatnonzero(d > 1)]
    payload = tmp_path / "payload.bin"
    payload.write_bytes(raw.astype("<i2").tobytes())
    meta = dict(t="raw_begin", id=42, n=len(raw), fs=rec.fs, lsb_g=16.384, lsb_a=2048.0, fmt="i16x6",
                k0=123456, gaps=gaps, gaps_more=0, rng_g=2000, rng_a=16, odr_req=1600)
    script = (f"require({json.dumps(str(ROOT / 'web' / 'raw_export.js'))});"
              "const fs=require('fs');const b=fs.readFileSync(process.argv[1]);"
              "const meta=JSON.parse(process.argv[2]);"
              "process.stdout.write(GSRawExport.build(meta,new Uint8Array(b.buffer,b.byteOffset,b.length),"
              "{session:'synthetic'}).csv);")
    js = subprocess.run(["node", "-e", script, str(payload), json.dumps(meta)], capture_output=True,
                        text=True, check=True).stdout
    py = rr.write_swing_export(raw.astype(int), k, rec.fs, "synthetic", 42, k0=123456)
    assert js == py


def test_six_face_recovers_offsets_and_scales():
    """SYNTHETIC six-face run: known offsets and scales, poses separated by motion."""
    rng = np.random.default_rng(4)
    off = np.array([30.0, -45.0, 12.0])          # counts
    scale = np.array([2048 * 1.004, 2048 * 0.997, 2048 * 1.001])
    fs = 400.0
    chunks = []
    for a in range(3):
        for sg in (1, -1):
            g = np.zeros(3)
            g[a] = sg
            n = int(3.0 * fs)
            acc = off + scale * g + rng.normal(0, 4, (n, 3))
            chunks.append(np.column_stack([rng.normal(0, 8, (n, 3)), acc]))
            m = int(0.5 * fs)  # handling between poses: rotation
            chunks.append(np.column_stack([np.full((m, 3), 200 * 16.384), np.tile(off + scale * g, (m, 1))]))
    raw = np.vstack(chunks).round().astype(int)
    r = rr.six_face([(raw, fs)])
    assert r["missing"] == []
    assert np.allclose(r["offset_counts"], off, atol=1.0)
    assert np.allclose(np.array(r["scale_error_pct"]), (scale / 2048 - 1) * 100, atol=0.05)
    assert all(abs(p["norm_err_mg"]) < 1.0 for p in r["poses"])
    # with one face missing, nothing is fitted
    r2 = rr.six_face([(raw[: int(len(raw) * 0.8)], fs)])
    assert r2["missing"] and "offset_mg" not in r2


def test_cli_writes_report(tmp_path):
    """SYNTHETIC: the command line writes report.md, summary.json and the plots."""
    p, _ = _swing_export(tmp_path)
    out = tmp_path / "out"
    assert rr.main(["swing", str(p), "--out", str(out)]) == 0
    assert (out / "report.md").read_text().startswith("## Swing 42")
    assert json.loads((out / "summary.json").read_text())["club"] == "driver"
    assert (out / "swing_42.png").exists()
    polls, k, raw, _ = _still_run(800, 2.0)
    log = tmp_path / "serial.log"
    log.write_text(rr.write_bench_dump(_header(800), polls, k, raw))
    assert rr.main(["bench", str(log), "--out", str(out)]) == 0
    assert "Bench run 1: 800 Hz" in (out / "report.md").read_text()


def test_report_shows_the_lifecycle_view_and_reads_rejects(tmp_path):
    """SYNTHETIC: the report adds the lifecycle class next to the device's, and reads a
    rejected motion's export (swing_id "reject_<n>", docs/03 §3.1)."""
    p, rec = _swing_export(tmp_path)
    ex = rr.read_swing_export(p)
    ex.meta["swing_record"] = dict(t="swing", schema=2, cls="full_swing", end="finish", cls_reason=None)
    st, _, _ = rr.swing_stats(ex)
    assert st["lifecycle"]["cls"] == "full_swing" and st["device"]["cls"] == "full_swing"
    assert st["lifecycle"]["metrics"]["tempo_ratio"] == pytest.approx(
        st["analysis"]["metrics"]["tempo_ratio"], abs=0.05)
    text = rr.swing_markdown(st)
    assert "Lifecycle analysis" in text and "the device said full_swing" in text
    # the same samples exported as a reject
    lines = p.read_text().splitlines()
    csv = "\n".join([lines[0]] + [",".join([r[0], "reject_3", *r[2:]]) for r in (ln.split(",") for ln in lines[1:])]) + "\n"
    q = tmp_path / "golfsense_raw_reject_3.csv"
    q.write_text(csv)
    q.with_suffix(".json").write_text(p.with_suffix(".json").read_text())
    ex2 = rr.read_swing_export(q)
    assert ex2.swing_id == "reject_3"
    st2, _, _ = rr.swing_stats(ex2)
    assert "reject_3" in rr.swing_markdown(st2)

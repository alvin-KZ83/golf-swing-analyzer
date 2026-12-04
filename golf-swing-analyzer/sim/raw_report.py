"""Raw-data report for the StickS3 (P0, docs/06_benchmark.md §6 d).

Reads what the P0 firmware and app produce and reports what Gates A, B and D need:

    python sim/raw_report.py bench  serial.log [--out DIR]
        Bench runs ("bench <hz> <s>" dumps, docs/03_interfaces.md §7) in a serial log: CRC,
        register readback, measured rate, poll jitter, FIFO fill, gaps and loss, per-axis
        clipping and near-rail counts by sign with the longest run, static mean and SD.
    python sim/raw_report.py swing  golfsense_raw_42.csv [--json golfsense_raw_42.json]
                                    [--club driver] [--out DIR]
        A raw swing export (docs/03 §3.1): time base and gaps, the reference analysis
        (swingsim/analysis.py with the firmware's v0.3 settings), clipping and near-rail by axis,
        sign and phase (address / backswing / downswing / after impact), a per-axis plot.
    python sim/raw_report.py sixface serial.log [more.log ...] [--out DIR]
        Six-face accelerometer calibration from still poses in bench runs: offset and scale
        per axis, residuals per pose, gyro bias.

Every number is computed from the file; nothing is filled in or interpolated. Thresholds
marked "proposed" are the brief's initial targets, not results. Synthetic test data lives in
sim/tests/test_raw_report.py and is labelled synthetic there; it is never physical evidence.
"""
from __future__ import annotations

import argparse
import json
import sys
import zlib
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))

from swingsim.analysis import AnalysisConfig, analyze  # noqa: E402
from swingsim.config import CLUBS, MOUNTS  # noqa: E402
from swingsim.imu import ImuRecording, mount_rotation  # noqa: E402
from swingsim.lifecycle import LifecycleConfig, Window, analyze_window  # noqa: E402

AXES = ("gx", "gy", "gz", "ax", "ay", "az")   # firmware order (FIFO payload)
CSV_AXES = ("ax", "ay", "az", "gx", "gy", "gz")  # the brief's CSV order
CLIP = 0.999      # the firmware's clip test (swing_core.cpp): |count| >= 99.9 % of full scale
NEAR = 0.95       # near-rail warning (brief §6.2)
FIFO_BYTES = 2048  # BMI270 FIFO (datasheet §4.7; design §3.2)
FRAME_BYTES = 13   # header + gyro + accel
LOSS_TARGET = 0.01  # Gate A: < 1 % sample loss (proposed, brief §12)
# The firmware's analysis settings for the StickS3 (same as sim/export_vectors.py V03_KW)
V03_KW = dict(sat_reconstruct=True, speed_method="omega", club_lever=True,
              impact_jerk_g_per_ms=6.0, impact_gyro_drop_dps_per_ms=80.0)
V03_MOUNT = MOUNTS["shaft60"]  # app_config.h: 60 deg roll, 13 mm, 0.205 m below the hands


# --------------------------------------------------------------------------- bench dumps
@dataclass
class BenchRun:
    header: dict
    polls: np.ndarray            # (P, 5) int64: t_us, fifo_bytes, frames, k_end, flags
    k: np.ndarray                # (M,) sample index
    raw: np.ndarray              # (M, 6) raw counts gx gy gz ax ay az
    crc_ok: bool
    crc_note: str
    foreign_lines: int = 0       # other serial output inside the dump (not in the CRC)


def _ints(lines: list[str], ncol: int) -> np.ndarray:
    if not lines:
        return np.zeros((0, ncol), dtype=np.int64)
    return np.array([[int(v) for v in ln[2:].split(",")] for ln in lines], dtype=np.int64)


def parse_bench_dumps(text: str) -> list[BenchRun]:
    """Every bench run in a serial log. The CRC covers bench_begin and the p/s lines, as the
    firmware computes it (bench_dump.h); other lines are counted as foreign, not used."""
    runs: list[BenchRun] = []
    cur = None

    def finish(end):
        hdr = cur["header"]
        polls = _ints(cur["p"], 5)
        s = _ints(cur["s"], 7)
        if end is None:
            ok, note = False, "no bench_end line (dump cut off)"
        else:
            got = f"{cur['crc'] & 0xFFFFFFFF:08x}"
            ok = end.get("crc32") == got and end.get("lines") == cur["lines"]
            note = "ok" if ok else (f"CRC32 {got} vs {end.get('crc32')}, lines {cur['lines']} vs "
                                    f"{end.get('lines')}")
        if hdr is None:
            ok, note, hdr = False, "bench_begin header is not valid JSON", {}
        runs.append(BenchRun(header=hdr, polls=polls, k=s[:, 0], raw=s[:, 1:7].astype(np.int32),
                             crc_ok=ok, crc_note=note, foreign_lines=cur["foreign"]))

    for line in text.splitlines():
        if line.startswith("bench_begin "):
            if cur is not None:
                finish(None)
            try:
                hdr = json.loads(line[len("bench_begin "):])
            except json.JSONDecodeError:
                hdr = None
            cur = dict(header=hdr, p=[], s=[], crc=zlib.crc32((line + "\n").encode()), lines=1, foreign=0)
        elif cur is None:
            continue
        elif line.startswith(("p,", "s,")):
            (cur["p"] if line[0] == "p" else cur["s"]).append(line)
            cur["crc"] = zlib.crc32((line + "\n").encode(), cur["crc"])
            cur["lines"] += 1
        elif line.startswith("bench_end "):
            try:
                end = json.loads(line[len("bench_end "):])
            except json.JSONDecodeError:
                end = {}
            finish(end)
            cur = None
        else:
            cur["foreign"] += 1
    if cur is not None:
        finish(None)
    return runs


def write_bench_dump(header: dict, polls: np.ndarray, k: np.ndarray, raw: np.ndarray) -> str:
    """Writes the firmware's dump format (bench_dump.h). For tests and tooling checks only."""
    lines = ["bench_begin " + json.dumps(header, separators=(",", ":"))]
    lines += ["p," + ",".join(str(int(v)) for v in row) for row in polls]
    lines += ["s," + ",".join(str(int(v)) for v in (kk, *row)) for kk, row in zip(k, raw)]
    body = "".join(ln + "\n" for ln in lines)
    return body + f'bench_end {{"crc32":"{zlib.crc32(body.encode()):08x}","lines":{len(lines)}}}\n'


# --------------------------------------------------------------------------- statistics
def _runs(mask: np.ndarray) -> list[tuple[int, int]]:
    """[start, end) of every run of True."""
    m = np.concatenate([[False], np.asarray(mask, bool), [False]])
    d = np.flatnonzero(np.diff(m.astype(np.int8)))
    return list(zip(d[::2].tolist(), d[1::2].tolist()))


def _longest(mask: np.ndarray) -> int:
    r = _runs(mask)
    return max((e - s for s, e in r), default=0)


def full_scale_counts(range_dps: float, lsb_dps: float, range_g: float, lsb_g: float) -> np.ndarray:
    """Full scale in counts per axis, firmware order."""
    return np.array([range_dps * lsb_dps] * 3 + [range_g * lsb_g] * 3, dtype=float)


def clip_stats(raw: np.ndarray, fs_counts: np.ndarray) -> dict:
    """Per axis: samples at the rail (clip test) and near it (>= 95 %), by sign, longest runs."""
    out = {}
    for a, name in enumerate(AXES):
        v = raw[:, a].astype(float)
        clip = np.abs(v) >= CLIP * fs_counts[a]
        near = np.abs(v) >= NEAR * fs_counts[a]
        out[name] = dict(clip_pos=int(np.sum(clip & (v > 0))), clip_neg=int(np.sum(clip & (v < 0))),
                         near_pos=int(np.sum(near & (v > 0))), near_neg=int(np.sum(near & (v < 0))),
                         longest_clip=_longest(clip), longest_near=_longest(near))
    return out


def index_gaps(k: np.ndarray) -> dict:
    """Gaps and anomalies in a sample-index sequence."""
    d = np.diff(k)
    gap_i = np.flatnonzero(d > 1) + 1
    return dict(n=int(len(k)), gaps=[[int(i), int(d[i - 1] - 1)] for i in gap_i],
                lost=int(np.sum(d[d > 1] - 1)), non_increasing=int(np.sum(d <= 0)))


def bench_stats(run: BenchRun) -> dict:
    h = run.header
    fs_counts = full_scale_counts(h.get("range_dps", 2000), h.get("lsb_g", 16.384),
                                  h.get("range_g", 16), h.get("lsb_a", 2048.0))
    st: dict = dict(hz_req=h.get("hz_req"), seconds=h.get("seconds"), crc_ok=run.crc_ok,
                    crc_note=run.crc_note, foreign_lines=run.foreign_lines,
                    cfg_ok=h.get("cfg_ok"), set_ok=h.get("set_ok"), init_status=h.get("init_status"),
                    regs=h.get("regs"), odr_meas_fw=h.get("odr_meas"), skipped_fw=h.get("skipped"),
                    i2c_fail_fw=h.get("i2c_fail"), junk_fw=h.get("junk"), full=h.get("full"))
    g = index_gaps(run.k)
    total = g["n"] + g["lost"]
    st.update(samples=g["n"], gaps=len(g["gaps"]), lost=g["lost"], non_increasing=g["non_increasing"],
              loss_frac=(g["lost"] / total) if total else None)
    st["loss_target_met"] = None if st["loss_frac"] is None else bool(st["loss_frac"] < LOSS_TARGET)
    P = run.polls
    if len(P) >= 2:
        t = P[:, 0].astype(float)
        dt = np.diff(t) / 1000.0
        busy = np.flatnonzero(P[:, 2] > 0)
        rate = None
        if len(busy) >= 2 and t[busy[-1]] > t[busy[0]]:
            rate = float((P[busy[-1], 3] - P[busy[0], 3]) / ((t[busy[-1]] - t[busy[0]]) * 1e-6))
        st.update(polls=int(len(P)), duration_s=float((t[-1] - t[0]) * 1e-6), rate_hz=rate,
                  poll_ms=dict(mean=float(dt.mean()), sd=float(dt.std(ddof=1)) if len(dt) > 1 else 0.0,
                               p50=float(np.percentile(dt, 50)), p95=float(np.percentile(dt, 95)),
                               p99=float(np.percentile(dt, 99)), max=float(dt.max())),
                  fifo_bytes=dict(max=int(P[:, 1].max()), p95=float(np.percentile(P[:, 1], 95))),
                  frames_per_poll=dict(mean=float(P[:, 2].mean()), max=int(P[:, 2].max())),
                  failed_reads=int(np.sum(P[:, 4] & 1)))
        if rate:
            st["fifo_max_ms"] = st["fifo_bytes"]["max"] / FRAME_BYTES / rate * 1000
            st["fifo_full_ms"] = FIFO_BYTES / FRAME_BYTES / rate * 1000
    else:
        st.update(polls=int(len(P)), rate_hz=None)
    if len(run.raw):
        unit = np.array([h.get("lsb_g", 16.384)] * 3 + [h.get("lsb_a", 2048.0) / 1000.0] * 3)  # dps, mg
        x = run.raw / unit
        st["static"] = {a: dict(mean=float(x[:, i].mean()), sd=float(x[:, i].std())) for i, a in enumerate(AXES)}
        st["static_units"] = "gyro dps, accel mg"
        st["clipping"] = clip_stats(run.raw, fs_counts)
    return st


# --------------------------------------------------------------------------- swing exports
@dataclass
class SwingExport:
    session: str
    swing_id: int | str      # "reject_<n>" for a rejected motion (StickS3 lifecycle)
    seq: np.ndarray          # (M,) sample index (absolute if meta says so)
    t_us: np.ndarray         # (M,) device time
    raw: np.ndarray          # (M, 6) firmware order gx gy gz ax ay az
    flags: np.ndarray        # (M,)
    meta: dict = field(default_factory=dict)


def read_swing_export(csv_path: Path, json_path: Path | None = None) -> SwingExport:
    lines = Path(csv_path).read_text().splitlines()
    head = lines[0].split(",")
    want = "session_id,swing_id,seq,t_sensor_us,t_host_us,ax_raw,ay_raw,az_raw,gx_raw,gy_raw,gz_raw,flags"
    if ",".join(head) != want:
        raise ValueError(f"not a raw swing export (header {lines[0]!r})")
    rows = [ln.split(",") for ln in lines[1:] if ln.strip()]
    session = rows[0][0] if rows else ""
    sid = rows[0][1] if rows else "-1"
    swing_id = int(sid) if sid.lstrip("-").isdigit() else sid
    seq = np.array([int(r[2]) for r in rows], dtype=np.int64)
    t_us = np.array([int(r[3]) if r[3] else -1 for r in rows], dtype=np.int64)
    csv_vals = np.array([[int(v) for v in r[5:11]] for r in rows], dtype=np.int32).reshape(-1, 6)
    raw = csv_vals[:, [3, 4, 5, 0, 1, 2]]
    flags = np.array([int(r[11]) for r in rows], dtype=np.int64)
    if json_path is None:
        cand = Path(csv_path).with_suffix(".json")
        json_path = cand if cand.exists() else None
    meta = json.loads(Path(json_path).read_text()) if json_path else {}
    return SwingExport(session, swing_id, seq, t_us, raw, flags, meta)


def export_flags(raw: np.ndarray, fs_counts: np.ndarray, gap_first: np.ndarray) -> np.ndarray:
    """The app's flag bits (web/raw_export.js): bits 0-5 clipped, 8-13 near rail, CSV axis order;
    bit 15 first sample after a gap."""
    order = [3, 4, 5, 0, 1, 2]
    f = np.zeros(len(raw), dtype=np.int64)
    for b, a in enumerate(order):
        m = np.abs(raw[:, a].astype(float))
        f |= (m >= CLIP * fs_counts[a]).astype(np.int64) << b
        f |= (m >= NEAR * fs_counts[a]).astype(np.int64) << (8 + b)
    return f | (gap_first.astype(np.int64) << 15)


def write_swing_export(raw: np.ndarray, k: np.ndarray, fs: float, session: str, swing_id: int,
                       k0: int = 0, lsb_g: float = 16.384, lsb_a: float = 2048.0,
                       rng_g: float = 2000, rng_a: float = 16) -> str:
    """Writes the app's CSV (web/raw_export.js) for samples at window indices k (gaps = jumps).
    For tests and tooling checks only."""
    k = np.asarray(k, dtype=np.int64)
    seq = k0 + (k - k[0])
    gap_first = np.concatenate([[False], np.diff(seq) > 1])
    flags = export_flags(raw, full_scale_counts(rng_g, lsb_g, rng_a, lsb_a), gap_first)
    out = ["session_id,swing_id,seq,t_sensor_us,t_host_us,ax_raw,ay_raw,az_raw,gx_raw,gy_raw,gz_raw,flags"]
    for s, r, fl in zip(seq, raw, flags):
        t = int(np.floor(s * 1e6 / fs + 0.5))  # JS Math.round (all values here are >= 0)
        out.append(f"{session},{swing_id},{s},{t},,{r[3]},{r[4]},{r[5]},{r[0]},{r[1]},{r[2]},{fl}")
    return "\n".join(out) + "\n"


def swing_recording(ex: SwingExport, fs: float | None = None) -> ImuRecording:
    m = ex.meta or {}
    raw_md = m.get("raw", {})
    if fs is None:
        fs = m.get("measured_odr_hz")
    if not fs and len(ex.seq) > 1 and ex.t_us[-1] > ex.t_us[0]:
        fs = (ex.seq[-1] - ex.seq[0]) / ((ex.t_us[-1] - ex.t_us[0]) * 1e-6)
    if not fs:
        raise ValueError("no sample rate (metadata missing and no usable t_sensor_us)")
    k = ex.seq - ex.seq[0]
    g = index_gaps(ex.seq)
    lsb_g = raw_md.get("lsb_per_dps") or 16.384
    lsb_a = raw_md.get("lsb_per_g") or 2048.0
    R = m.get("R_club_sensor")
    R = np.array(R, dtype=float) if R is not None else mount_rotation(V03_MOUNT.roll_deg)
    return ImuRecording(k=k.astype(float), gyro=ex.raw[:, :3].astype(float), acc=ex.raw[:, 3:].astype(float),
                        fs=float(fs), gyro_lsb_per_dps=lsb_g, acc_lsb_per_g=lsb_a,
                        gyro_range_dps=m.get("gyro_range_dps") or 2000.0, acc_range_g=m.get("acc_range_g") or 16.0,
                        R_cs_nominal=R, t0_truth=0.0, fs_true=float(fs),
                        gaps=[tuple(x) for x in g["gaps"]])


PHASES = ("address", "backswing", "downswing", "after_impact")


def phase_of(t: np.ndarray, ev: dict | None) -> np.ndarray:
    """Phase index per sample: address < takeaway <= backswing < top <= downswing <= impact < after."""
    ph = np.full(len(t), -1)
    if not ev:
        return ph
    ph[t < ev["t_start"]] = 0
    ph[(t >= ev["t_start"]) & (t < ev["t_top"])] = 1
    ph[(t >= ev["t_top"]) & (t <= ev["t_impact"])] = 2
    ph[t > ev["t_impact"]] = 3
    return ph


def swing_stats(ex: SwingExport, club: str | None = None) -> tuple[dict, ImuRecording, dict | None]:
    m = ex.meta or {}
    rec = swing_recording(ex)
    club = club or m.get("club_id") or "driver"
    if club not in CLUBS:
        raise ValueError(f"unknown club {club!r} (one of {', '.join(CLUBS)})")
    fs_counts = full_scale_counts(rec.gyro_range_dps, rec.gyro_lsb_per_dps, rec.acc_range_g, rec.acc_lsb_per_g)
    g = index_gaps(ex.seq)
    st: dict = dict(session=ex.session, swing_id=ex.swing_id, club=club, samples=g["n"], gaps=g["gaps"],
                    lost=g["lost"], non_increasing=g["non_increasing"], fs=rec.fs,
                    seq_absolute=bool(m.get("raw", {}).get("seq_is_absolute", False)),
                    gaps_complete=m.get("raw", {}).get("gaps_complete"))
    if m.get("R_club_sensor") is None:
        st["mount"] = "nominal 60° roll, simulator axes (the export carries no R_cs)"
    else:
        st["mount"] = ("the device's calibrated R_cs (SR-9)" if m.get("mount_calibrated")
                       else "the device's nominal R_cs (this club was not calibrated)")
    kw = dict(V03_KW)
    st["lever"] = "simulator default per club [A]"
    if m.get("speed_lever_m"):     # the lever the device used (FR-11 fit or the default)
        kw.pop("club_lever")
        kw["hands_lever_m"] = float(m["speed_lever_m"])
        st["lever"] = f"the device's {kw['hands_lever_m']:.3f} m"
    gap_first = np.concatenate([[False], np.diff(ex.seq) > 1])
    st["flags_match"] = bool(np.array_equal(export_flags(ex.raw, fs_counts, gap_first), ex.flags))
    t_from_seq = np.floor(ex.seq * 1e6 / rec.fs + 0.5).astype(np.int64)
    st["time_from_seq"] = bool(np.all(np.abs(t_from_seq - ex.t_us) <= 1)) if np.all(ex.t_us >= 0) else None
    cfg = AnalysisConfig.for_mode(CLUBS[club], V03_MOUNT, **kw)
    if m.get("putt_mode") and not CLUBS[club].putter:
        st["note"] = "putt mode on a full-swing club: analysed with full-swing settings"
    res = analyze(rec, cfg)
    ok = [r for r in res if r.ok]
    st["analysis"] = ([dict(ok=r.ok, reason=r.reason) for r in res if not r.ok] if not ok else
                      dict(events=ok[0].events, metrics=ok[0].metrics,
                           quality={k: v for k, v in ok[0].quality.items() if k != "bias_dps"},
                           more_swings=len(ok) - 1))
    # the lifecycle detector's view (docs/09 §5): the whole export analysed as one manual window,
    # next to what the device said (the schema-2 record in the metadata, if any)
    lc_cfg = LifecycleConfig.for_club(CLUBS[club].putter, fs=rec.fs)
    win = Window(samples=ex.raw, k=rec.k.astype(np.int64), k0=int(ex.seq[0]), onset=0, finish=-1, reason="manual",
                 peak_dps=0.0, downswing=False)
    lw = analyze_window(rec, win, cfg, lc_cfg)
    st["lifecycle"] = dict(
        cls=lw["cls"], cls_conf=lw["cls_conf"], cls_reason=lw["cls_reason"], address=lw["address"],
        events={k: (v["t"] if v["t"] is not None else "– " + str(v["reason"])) for k, v in lw["events"].items()},
        metrics={k: v["v"] for k, v in lw["metrics"].items() if k in ("tempo_ratio", "follow_through_s", "total_s",
                                                                      "backswing_deg", "peak_rate_dps")})
    dr = m.get("swing_record") or {}
    if dr.get("schema") == 2:
        st["device"] = dict(kind=dr.get("t"), cls=dr.get("cls"), end=dr.get("end"), reason=dr.get("cls_reason"))
    ev = ok[0].events if ok else None
    t = rec.t
    ph = phase_of(t, ev)
    st["clipping"] = clip_stats(ex.raw, fs_counts)
    if ev:
        by = {}
        for p, name in enumerate(PHASES):
            sel = ph == p
            cs = clip_stats(ex.raw[sel], fs_counts) if np.any(sel) else None
            by[name] = dict(samples=int(np.sum(sel)), ms=float(np.sum(sel) / rec.fs * 1000),
                            axes=cs)
        st["clipping_by_phase"] = by
        a0 = ph == 0
        if np.any(a0):  # address stillness against both candidate thresholds (R-4)
            w = np.linalg.norm(ex.raw[a0, :3] / rec.gyro_lsb_per_dps, axis=1)
            fa = np.abs(np.linalg.norm(ex.raw[a0, 3:] / rec.acc_lsb_per_g, axis=1) - 1.0)
            st["address"] = dict(s=float(np.sum(a0) / rec.fs), gyro_rms_dps=float(np.sqrt(np.mean(w ** 2))),
                                 quiet_design=float(np.mean((w < 8.0) & (fa < 0.08))),
                                 quiet_brief=float(np.mean((w < 5.0) & (fa < 0.1))))
    return st, rec, ev


# --------------------------------------------------------------------------- six-face
def still_segments(raw: np.ndarray, fs: float, lsb_g: float = 16.384, lsb_a: float = 2048.0,
                   min_s: float = 2.0, trim_s: float = 0.25) -> list[tuple[int, int]]:
    """Still runs (|w| < 5 dps, | |a| - 1 g | < 0.15 g) of at least min_s, trimmed at both ends."""
    w = np.linalg.norm(raw[:, :3] / lsb_g, axis=1)
    a = np.linalg.norm(raw[:, 3:] / lsb_a, axis=1)
    quiet = (w < 5.0) & (np.abs(a - 1.0) < 0.15)
    tr = int(trim_s * fs)
    return [(s + tr, e - tr) for s, e in _runs(quiet) if (e - s) - 2 * tr >= int(min_s * fs)]


def six_face(runs: list[tuple[np.ndarray, float]], lsb_g: float = 16.384, lsb_a: float = 2048.0) -> dict:
    """Offset and scale per accelerometer axis from six still poses (+X/-X, +Y/-Y, +Z/-Z).
    runs: (raw (M, 6) firmware order, fs) per bench run. The longest still run per face is used."""
    poses: dict[tuple[int, int], dict] = {}
    gyro_means = []
    for raw, fs in runs:
        for s, e in still_segments(raw, fs, lsb_g, lsb_a):
            m = raw[s:e, 3:].astype(float).mean(axis=0)
            ax = int(np.argmax(np.abs(m)))
            key = (ax, 1 if m[ax] > 0 else -1)
            gyro_means.append(raw[s:e, :3].astype(float).mean(axis=0) / lsb_g)
            if key not in poses or e - s > poses[key]["n"]:
                poses[key] = dict(n=e - s, mean=m, s=(e - s) / fs, sd=raw[s:e, 3:].astype(float).std(axis=0))
    names = "xyz"
    missing = [f"{'+' if sg > 0 else '-'}{names[a]}" for a in range(3) for sg in (1, -1) if (a, sg) not in poses]
    out: dict = dict(faces_found=len(poses), missing=missing)
    if gyro_means:
        out["gyro_bias_dps"] = np.mean(gyro_means, axis=0).tolist()
    if missing:
        return out
    off = np.array([(poses[(a, 1)]["mean"][a] + poses[(a, -1)]["mean"][a]) / 2 for a in range(3)])
    scl = np.array([(poses[(a, 1)]["mean"][a] - poses[(a, -1)]["mean"][a]) / 2 for a in range(3)])
    out["offset_mg"] = (off / lsb_a * 1000).tolist()
    out["offset_counts"] = off.tolist()
    out["scale_counts_per_g"] = scl.tolist()
    out["scale_error_pct"] = ((scl / lsb_a - 1) * 100).tolist()
    res = []
    for (a, sg), p in sorted(poses.items()):
        c = (p["mean"] - off) / scl
        others = [i for i in range(3) if i != a]
        res.append(dict(face=f"{'+' if sg > 0 else '-'}{names[a]}", still_s=p["s"],
                        norm_err_mg=float((np.linalg.norm(c) - 1) * 1000),
                        off_axis_mg=[float(c[i] * 1000) for i in others],
                        noise_mg=(p["sd"] / lsb_a * 1000).tolist()))
    out["poses"] = res
    return out


# --------------------------------------------------------------------------- output
def _fmt(v, nd=2):
    if v is None:
        return "–"
    if isinstance(v, bool):
        return "yes" if v else "NO"
    if isinstance(v, float):
        return f"{v:.{nd}f}"
    return str(v)


def clip_table(cs: dict) -> list[str]:
    out = ["| Axis | clipped + | clipped − | near-rail + | near-rail − | longest clip | longest near |",
           "|---|---|---|---|---|---|---|"]
    for a in AXES:
        c = cs[a]
        out.append(f"| {a} | {c['clip_pos']} | {c['clip_neg']} | {c['near_pos']} | {c['near_neg']} | "
                   f"{c['longest_clip']} | {c['longest_near']} |")
    return out


def bench_markdown(i: int, st: dict) -> str:
    L = [f"## Bench run {i + 1}: {st['hz_req']} Hz requested, {_fmt(st['seconds'], 1)} s",
         "", f"* CRC: {'ok' if st['crc_ok'] else 'FAILED: ' + st['crc_note']}"
         + (f"; {st['foreign_lines']} other serial lines inside the dump (ignored)" if st["foreign_lines"] else ""),
         f"* Register readback: {_fmt(st['cfg_ok'])} (`{st['regs']}`), INTERNAL_STATUS {st['init_status']}, "
         f"ODR writes {_fmt(st['set_ok'])}",
         f"* Measured rate: {_fmt(st.get('rate_hz'), 2)} Hz (k over esp_timer between the first and last "
         f"busy poll); firmware's own estimate {_fmt(st['odr_meas_fw'], 2)} Hz",
         f"* Samples {st['samples']}, gaps {st['gaps']}, lost {st['lost']} "
         f"({_fmt(None if st['loss_frac'] is None else 100 * st['loss_frac'], 3)} %; Gate A target < 1 % "
         f"(proposed): {_fmt(st['loss_target_met'])}); index going backwards {st['non_increasing']}; "
         f"firmware counters: skipped {st['skipped_fw']}, I2C failures {st['i2c_fail_fw']}, "
         f"resync bytes {st['junk_fw']}" + ("; a buffer filled early" if st.get("full") else "")]
    if st.get("poll_ms"):
        p = st["poll_ms"]
        L.append(f"* Polls {st['polls']} over {_fmt(st['duration_s'], 2)} s: interval mean {_fmt(p['mean'])} ms, "
                 f"SD {_fmt(p['sd'], 3)} ms, p95 {_fmt(p['p95'])}, p99 {_fmt(p['p99'])}, max {_fmt(p['max'])} ms; "
                 f"failed reads {st['failed_reads']}")
        L.append(f"* FIFO fill: max {st['fifo_bytes']['max']} B"
                 + (f" = {_fmt(st['fifo_max_ms'], 1)} ms of data (full at {_fmt(st['fifo_full_ms'], 0)} ms)"
                    if st.get("fifo_max_ms") else "")
                 + f"; frames per poll mean {_fmt(st['frames_per_poll']['mean'])}, max {st['frames_per_poll']['max']}")
    if st.get("static"):
        L += ["", f"Mean and SD over the run ({st['static_units']}; only meaningful if the unit was still):", "",
              "| " + " | ".join(AXES) + " |", "|" + "---|" * 6,
              "| " + " | ".join(f"{st['static'][a]['mean']:.3f} ± {st['static'][a]['sd']:.3f}" for a in AXES) + " |",
              "", "Clipping (samples):", ""] + clip_table(st["clipping"])
    return "\n".join(L) + "\n"


def swing_markdown(st: dict) -> str:
    L = [f"## Swing {st['swing_id']} (session {st['session']}, club {st['club']})", "",
         f"* {st['samples']} samples at {_fmt(st['fs'], 3)} Hz; gaps {len(st['gaps'])} ({st['lost']} samples lost)"
         f"{'' if st['gaps_complete'] in (True, None) else ' — gap list incomplete'}; "
         f"seq absolute: {_fmt(st['seq_absolute'])}; times from seq: {_fmt(st['time_from_seq'])}; "
         f"flags match the counts: {_fmt(st['flags_match'])}",
         f"* Mount for the analysis: {st['mount']}"]
    an = st["analysis"]
    if isinstance(an, list):
        L.append("* Analysis: no swing found: " + ("; ".join(r["reason"] for r in an) or "no still address + motion"))
    else:
        e, m, q = an["events"], an["metrics"], an["quality"]
        L.append(f"* Events (s): takeaway {e['t_start']:.4f}, top {e['t_top']:.4f}, impact {e['t_impact']:.4f} "
                 f"({'shock' if m['impact'] else 'virtual: return through address'})")
        L.append(f"* Tempo {m['tempo_ratio']:.2f} (back {m['backswing_s']:.3f} s, down {m['downswing_s']:.3f} s); "
                 f"speed proxy {m['head_speed_mph']:.1f} mph (ω model, lever: {st['lever']}); face {m['face_angle_open_deg']:.1f}° "
                 f"(relative to address); confidence {q['confidence']}")
        L.append(f"* Firmware-style totals (takeaway → impact): gyro clipped {q['gyro_saturated_ms']:.1f} ms, "
                 f"not rebuilt {q['gyro_unrecovered_ms']:.1f} ms; accel clipped {q['accel_saturated_ms']:.1f} ms")
    lc = st.get("lifecycle")
    if lc:
        dv = st.get("device")
        L.append(f"* Lifecycle analysis (lc, whole export as one window): **{lc['cls']}** ({lc['cls_conf']})"
                 + (f": {lc['cls_reason']}" if lc["cls_reason"] else "")
                 + (f"; the device said {dv['cls']} (end {dv['end']}"
                    + (f": {dv['reason']}" if dv["reason"] else "") + ")" if dv else ""))
        L.append("* Lifecycle events (s): " + ", ".join(
            f"{k} {v:.4f}" if isinstance(v, float) else f"{k} {v}" for k, v in lc["events"].items()))
        L.append("* Lifecycle metrics: " + ", ".join(f"{k} {_fmt(v, 3)}" for k, v in lc["metrics"].items()))
    if st.get("address"):
        a = st["address"]
        L.append(f"* Address {a['s']:.2f} s: gyro RMS {a['gyro_rms_dps']:.2f} dps; quiet by the design's test "
                 f"(8 dps, 0.08 g) {100 * a['quiet_design']:.0f} %, by the brief's (5 dps, 0.1 g) "
                 f"{100 * a['quiet_brief']:.0f} %")
    L += ["", "Clipping over the whole window (samples):", ""] + clip_table(st["clipping"])
    if st.get("clipping_by_phase"):
        L += ["", "Clipped samples by phase (+/−):", "",
              "| Phase | ms | " + " | ".join(AXES) + " |", "|---|---|" + "---|" * 6]
        for name, d in st["clipping_by_phase"].items():
            cs = d["axes"]
            cells = [f"{cs[a]['clip_pos']}/{cs[a]['clip_neg']}" if cs else "–" for a in AXES]
            L.append(f"| {name} | {d['ms']:.0f} | " + " | ".join(cells) + " |")
    return "\n".join(L) + "\n"


def sixface_markdown(r: dict) -> str:
    L = ["## Six-face accelerometer calibration", "",
         f"* Faces found: {r['faces_found']} of 6" + (f"; missing {', '.join(r['missing'])}" if r["missing"] else "")]
    if r.get("gyro_bias_dps"):
        L.append("* Gyro bias over the still poses (dps): " + ", ".join(f"{v:.3f}" for v in r["gyro_bias_dps"]))
    if r["missing"]:
        return "\n".join(L) + "\n"
    L += ["", "| Axis | offset (mg) | scale (counts/g) | scale error (%) |", "|---|---|---|---|"]
    for i, a in enumerate("xyz"):
        L.append(f"| {a} | {r['offset_mg'][i]:.1f} | {r['scale_counts_per_g'][i]:.1f} | {r['scale_error_pct'][i]:.3f} |")
    L += ["", "Residuals after the fit (norm error = |a| − 1 g; off-axis = the other two axes):", "",
          "| Face | still (s) | norm error (mg) | off-axis (mg) |", "|---|---|---|---|"]
    for p in r["poses"]:
        L.append(f"| {p['face']} | {p['still_s']:.1f} | {p['norm_err_mg']:.2f} | "
                 f"{', '.join(f'{v:.1f}' for v in p['off_axis_mg'])} |")
    return "\n".join(L) + "\n"


def plot_swing(path: Path, rec: ImuRecording, ev: dict | None, title: str) -> None:
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    t = rec.t
    fs_counts = full_scale_counts(rec.gyro_range_dps, rec.gyro_lsb_per_dps, rec.acc_range_g, rec.acc_lsb_per_g)
    data = np.column_stack([rec.gyro, rec.acc])
    unit = [rec.gyro_lsb_per_dps] * 3 + [rec.acc_lsb_per_g] * 3
    fig, axs = plt.subplots(6, 1, figsize=(10, 11), sharex=True)
    brk = np.flatnonzero(np.diff(np.asarray(rec.k)) > 1) + 1   # break the line at gaps (lost data)
    for a, ax in enumerate(axs):
        y = data[:, a] / unit[a]
        ax.plot(np.insert(t, brk, np.nan), np.insert(y, brk, np.nan), lw=0.7, color="#1f4e79")
        clip = np.abs(data[:, a]) >= CLIP * fs_counts[a]
        if np.any(clip):
            ax.plot(t[clip], y[clip], ".", ms=2.5, color="#b00020", label="clipped")
        for s in (1, -1):
            ax.axhline(s * fs_counts[a] / unit[a], color="#b00020", lw=0.6, ls="--")
            ax.axhline(s * NEAR * fs_counts[a] / unit[a], color="#c77700", lw=0.5, ls=":")
        if ev:
            for k_, c in (("t_start", "#555"), ("t_top", "#555"), ("t_impact", "#000")):
                ax.axvline(ev[k_], color=c, lw=0.6)
        ax.set_ylabel(f"{AXES[a]} ({'dps' if a < 3 else 'g'})")
    axs[-1].set_xlabel("device time from the first sample (s)")
    axs[0].set_title(title + ("" if ev else " (no swing found by the analysis)"))
    fig.tight_layout()
    fig.savefig(path, dpi=110)
    plt.close(fig)


def plot_bench(path: Path, run: BenchRun, title: str) -> None:
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    P = run.polls
    if len(P) < 2:
        return
    t = (P[:, 0] - P[0, 0]) * 1e-6
    fig, axs = plt.subplots(2, 1, figsize=(10, 5), sharex=True)
    axs[0].plot(t[1:], np.diff(P[:, 0]) / 1000.0, lw=0.6)
    axs[0].set_ylabel("poll interval (ms)")
    axs[1].plot(t, P[:, 1], lw=0.6)
    axs[1].axhline(FIFO_BYTES, color="#b00020", ls="--", lw=0.6)
    axs[1].set_ylabel("FIFO fill (bytes)")
    axs[1].set_xlabel("time (s)")
    axs[0].set_title(title)
    fig.tight_layout()
    fig.savefig(path, dpi=110)
    plt.close(fig)


def _jsonable(o):
    if isinstance(o, dict):
        return {k: _jsonable(v) for k, v in o.items()}
    if isinstance(o, (list, tuple)):
        return [_jsonable(v) for v in o]
    if isinstance(o, np.generic):
        return o.item()
    return o


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    b = sub.add_parser("bench", help="bench runs in a serial log")
    b.add_argument("log", type=Path)
    s = sub.add_parser("swing", help="a raw swing export (CSV + JSON)")
    s.add_argument("csv", type=Path)
    s.add_argument("--json", type=Path)
    s.add_argument("--club", choices=sorted(CLUBS))
    f = sub.add_parser("sixface", help="six-face accelerometer calibration from bench runs")
    f.add_argument("logs", type=Path, nargs="+")
    for p in (b, s, f):
        p.add_argument("--out", type=Path, help="write report.md, summary.json and plots here")
    a = ap.parse_args(argv)
    if a.out:
        a.out.mkdir(parents=True, exist_ok=True)

    if a.cmd == "bench":
        runs = parse_bench_dumps(a.log.read_text(errors="replace"))
        if not runs:
            print("no bench run (bench_begin) in", a.log)
            return 1
        sts = [bench_stats(r) for r in runs]
        md = "".join(bench_markdown(i, st) + "\n" for i, st in enumerate(sts))
        if a.out:
            for i, r in enumerate(runs):
                plot_bench(a.out / f"bench_{i + 1}.png", r, f"bench run {i + 1}: {r.header.get('hz_req')} Hz")
        summary = sts
        bad = not all(st["crc_ok"] for st in sts)
    elif a.cmd == "swing":
        ex = read_swing_export(a.csv, a.json)
        st, rec, ev = swing_stats(ex, a.club)
        md = swing_markdown(st)
        if a.out:
            plot_swing(a.out / f"swing_{ex.swing_id}.png", rec, ev, f"swing {ex.swing_id} ({st['club']})")
        summary, bad = st, False
    else:
        runs = []
        for lg in a.logs:
            for r in parse_bench_dumps(lg.read_text(errors="replace")):
                if not r.crc_ok:
                    print(f"skipping a run in {lg}: {r.crc_note}")
                    continue
                fs = (bench_stats(r).get("rate_hz") or r.header.get("hz_req") or 1600)
                runs.append((r.raw, float(fs)))
        res = six_face(runs)
        md = sixface_markdown(res)
        summary, bad = res, bool(res["missing"])
    print(md)
    if a.out:
        (a.out / "report.md").write_text(md)
        (a.out / "summary.json").write_text(json.dumps(_jsonable(summary), indent=2) + "\n")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())

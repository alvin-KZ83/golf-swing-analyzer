"""Experiment step 1 report (docs/10_experiment.md): what each StickS3 sensor recorded.

    python sim/exp_report.py RECORDINGS... [--club driver] [--out DIR]

RECORDINGS are .gsx files, folders holding them, or the ZIP saved by web/experiment.html.
For each recording: one figure with every sensor on one time axis (seconds from the button
press, the countdown shaded), a timing figure (impact or passage, and the stop click, all
sensors), and a section in report.md:
  * what the normal StickS3 firmware would have done with it (the lifecycle capture and analysis,
    lc-0.2, replayed on the recording: windows, class, takeaway, top, passage or contact, tempo),
    model-free phases as a cross-check, the half second before the takeaway (stillness, the
    "Ready" display) and the stick's roll about the shaft estimated from the data;
  * IMU: frames, loss, measured rate, FIFO reads; at address (the countdown) the bias and noise
    per axis and the gravity direction; in the swing the peaks, clipping and the impact jolt;
  * microphone: measured rate, DC offset, noise floor at address, loudest sound, clipping, the
    downswing "whoosh" against the floor, and a ball strike if there is one (onset, frequency);
  * timing between the sensors: impact jolt (IMU) against the impact sound (mic), and the stop
    press (button event, IMU jolt, mic click);
  * slow sensors (temperatures, battery, USB, charging) and the events.
A summary of all recordings ends report.md; summary.json holds every number.

Every number is computed from the recording; nothing is interpolated or filled in. The IMU is in
the StickS3's axes (X along the stick, toward the grip on the club); the replay assumes the
firmware's nominal mount (`--roll`, default 270°, the user's attachment in docs/10 §11) unless
told otherwise: angles that depend on it (face, 3D) are approximate. Right-handed. Synthetic test data lives in sim/tests/test_experiment.py and is labelled
synthetic there; it is never physical evidence.
"""
from __future__ import annotations

import argparse
import json
import sys
import zipfile
from dataclasses import replace
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))

import raw_report as rr  # noqa: E402
from swingsim import gsx  # noqa: E402
from swingsim.analysis import AnalysisConfig  # noqa: E402
from swingsim.config import CLUBS  # noqa: E402
from swingsim.imu import ImuRecording, mount_rotation, sticks3_axes  # noqa: E402
from swingsim.lifecycle import LifecycleCapture, LifecycleConfig, analyze_window, window_recording  # noqa: E402

STILL_DPS = 8.0          # |w| below this counts as still (the lifecycle's address test, docs/09)
SWING_DPS = 30.0         # |w| above this counts as motion when the analysis finds no takeaway
PRESS_SETTLE_S = 0.3     # skip this long after the start press (the stick is still moving from it)
ENV_MS = 1.0             # microphone envelope frame
ROLL_DEG = 270.0         # the StickS3 firmware's nominal roll since lc-0.2 (app_config.h kMountRollDeg)
FIRMWARE_ODR = 1600.0    # the rate the firmware's capture assumes (app_config.h kOdrNominal)
STRIKE_RISE_DB = 15.0    # a ball strike: a 1 ms frame this far over the 10 ms before it,
STRIKE_HP_HZ = 1000.0    # ... above this frequency (the whoosh's gusts are under ~300 Hz)
SWING_CLASSES = ("full_swing", "partial_swing", "putt")


# --------------------------------------------------------------------------- input
def load_inputs(paths) -> list[tuple[str, bytes]]:
    out = []
    for p in map(Path, paths):
        if p.is_dir():
            out += [(f.name, f.read_bytes()) for f in sorted(p.rglob("*.gsx"))]
        elif p.suffix.lower() == ".zip":
            with zipfile.ZipFile(p) as z:
                out += [(Path(n).name, z.read(n)) for n in sorted(z.namelist()) if n.lower().endswith(".gsx")]
        else:
            out.append((p.name, p.read_bytes()))
    return out


# --------------------------------------------------------------------------- helpers
def _f(v, nd=2):
    return None if v is None or not np.isfinite(v) else round(float(v), nd)


def _span(t: np.ndarray, a: float, b: float) -> np.ndarray:
    return (t >= a) & (t < b)


def jerk_g_per_ms(acc_g: np.ndarray, t: np.ndarray) -> np.ndarray:
    """|change of the acceleration vector| per ms between frames (0 for the first)."""
    if len(t) < 2:
        return np.zeros(len(t))
    d = np.linalg.norm(np.diff(acc_g, axis=0), axis=1) / np.maximum(np.diff(t) * 1000, 1e-6)
    return np.concatenate([[0.0], d])


def envelope(x: np.ndarray, t: np.ndarray, rate: float) -> tuple[np.ndarray, np.ndarray]:
    """RMS per ENV_MS frame: (frame centre times, rms as a fraction of full scale)."""
    n = max(1, int(round(rate * ENV_MS / 1000)))
    m = len(x) // n
    if m == 0:
        return np.zeros(0), np.zeros(0)
    xx = x[: m * n].reshape(m, n)
    return t[: m * n].reshape(m, n).mean(axis=1), np.sqrt(np.mean(xx ** 2, axis=1))


def db(v):
    return 20 * np.log10(np.maximum(v, 1e-9))


def sound_onset(x, t, t_peak, floor_rms, before_s=0.03):
    """First sample within before_s of a loud peak above max(25 % of its level, 6x the floor)."""
    w = _span(t, t_peak - before_s, t_peak + 0.002)
    if not np.any(w):
        return None
    xs, ts = np.abs(x[w]), t[w]
    thr = max(0.25 * xs.max(), 6 * floor_rms)
    i = np.flatnonzero(xs >= thr)
    return float(ts[i[0]]) if len(i) else None


def main_freq(x, rate, i0, ms=20.0):
    n = int(rate * ms / 1000)
    seg = x[i0:i0 + n]
    if len(seg) < 32:
        return None
    sp = np.abs(np.fft.rfft((seg - seg.mean()) * np.hanning(len(seg))))
    f = np.fft.rfftfreq(len(seg), 1 / rate)
    sp[f < 100] = 0
    return float(f[int(np.argmax(sp))])


# --------------------------------------------------------------------------- the StickS3 and its firmware
def smooth(x: np.ndarray, n: int) -> np.ndarray:
    n = max(1, int(n))
    return np.convolve(x, np.ones(n) / n, mode="same")


def stick_mount(roll_deg: float) -> np.ndarray:
    """R_club_sensor of the StickS3 at `roll_deg` about the shaft (X along the shaft toward the grip),
    as the firmware builds it (main.cpp buildConfig)."""
    return sticks3_axes(mount_rotation(roll_deg))


def roll_from_data(up: np.ndarray, takeaway_gz_dps: float | None) -> float | None:
    """The stick's roll about the shaft from gravity at address (the face normal is horizontal, so
    club x = (0, sin r, cos r) in sensor axes is perpendicular to "up"), the 180° ambiguity settled
    by the takeaway (right-handed: club y = (0, -cos r, sin r) turns positive). Approximate: the
    face normal tilts with the shaft's lean at address, and a few degrees of lean move the
    estimate by about 10° (the simulator's swings: 16°)."""
    r = float(np.degrees(np.arctan2(-up[2], up[1])) % 180.0)
    if takeaway_gz_dps is None:
        return r
    # club y rate = -cos(r) gy + sin(r) gz; on the takeaway the z term dominates at r ~ 90 / 270
    s = np.sin(np.radians(r))
    return r if s * takeaway_gz_dps > 0 else (r + 180.0) % 360.0


def stick_recording(rec: gsx.Recording, roll_deg: float) -> ImuRecording:
    """The recording's IMU as the firmware sees it: StickS3 axes, its measured rate, gaps."""
    im = rec.imu_meta
    c = rec.imu_clock()
    fs = c.rate_hz if c else float(im.get("odr_hz", 1600))
    k = rec.frame_k().astype(float)
    k -= k[0]
    d = np.diff(k)
    gaps = [(int(i) + 1, int(d[i]) - 1) for i in np.flatnonzero(d > 1)]
    return ImuRecording(k=k, gyro=rec.imu[:, :3].astype(float), acc=rec.imu[:, 3:].astype(float), fs=fs,
                        gyro_lsb_per_dps=float(im.get("lsb_per_dps", 16.384)),
                        acc_lsb_per_g=float(im.get("lsb_per_g", 2048.0)),
                        gyro_range_dps=float(im.get("range_dps", 2000)), acc_range_g=float(im.get("range_g", 16)),
                        R_cs_nominal=stick_mount(roll_deg), t0_truth=0.0, fs_true=fs, gaps=gaps)


def replay_firmware(irec: ImuRecording, t_first: float, club: str, roll_deg: float) -> tuple[list[dict], np.ndarray]:
    """What the normal StickS3 firmware (lifecycle capture + analysis, lc-0.2) would have done with
    the recording: its windows, each with the schema-2 record, times in seconds from the press.
    A window still open at the end of the recording is closed there ("eof": the experiment stops
    a few seconds after the swing). Also returns the firmware's "Ready" display per sample."""
    putter = CLUBS[club].putter
    cap = LifecycleCapture(LifecycleConfig.for_club(putter, fs=FIRMWARE_ODR))   # the firmware arms at the nominal rate
    an_cfg = LifecycleConfig.for_club(putter, fs=irec.fs)                       # and analyses at the measured one
    acfg = AnalysisConfig.for_mode(CLUBS[club], replace(rr.V03_MOUNT, roll_deg=roll_deg), **rr.V03_KW)
    s = np.column_stack([irec.gyro, irec.acc]).astype(np.int64)
    k = irec.k.astype(np.int64)
    wins, ready = [], np.zeros(len(s), bool)
    for i in range(len(s)):
        cap.push(int(k[i]), s[i].tolist())
        ready[i] = cap.is_ready
        while (w := cap.take()) is not None:
            wins.append(w)
    if cap.state in (cap.ACTIVE, cap.POST):
        cap._emit(cap.onset - cap.n_pre, cap.pos, "eof", cap.onset)
        wins.append(cap.take())
    out = []
    for w in wins:
        r = analyze_window(window_recording(w, irec), w, acfg, an_cfg)
        t_w = t_first + (w.k0 - int(k[0])) / irec.fs
        ev = {nm: (None if e["t"] is None else round(t_w + e["t"], 4)) for nm, e in r["events"].items()}
        out.append(dict(from_s=round(t_w, 4), to_s=round(t_w + len(w.k) / irec.fs, 4), end=w.reason, cls=r["cls"],
                        cls_reason=r["cls_reason"], address=r["address"], events_s=ev,
                        why_missing={nm: e["reason"] for nm, e in r["events"].items() if e["t"] is None},
                        metrics={nm: m.get("v") for nm, m in r["metrics"].items() if nm != "peak_rate_axes_dps"},
                        bias_zero=(r.get("v03") or {}).get("frame", {}).get("bias_zero")))
    return out, ready


def simple_phases(t: np.ndarray, gyro: np.ndarray, t_from: float, fs: float) -> dict | None:
    """Model-free phases (a cross-check, no address needed): the rotation across the shaft (StickS3
    Y and Z), 25 ms mean. Peak = the fastest sample after t_from; top = the slowest moment in the
    0.4 s before the downswing's rate (walking back from the peak) falls under 20 % of the peak;
    takeaway = walking back from the backswing's fastest point until the rate is under 40, then
    under 15 deg/s. The ratio is backswing / (top to the peak rate), not the analysis's tempo
    (top to impact or passage)."""
    wp = np.hypot(gyro[:, 1], gyro[:, 2])
    ws = smooth(wp, round(0.025 * fs))
    sel = t >= t_from
    if not np.any(sel) or wp[sel].max() < 300:
        return None
    i_from = int(np.argmax(sel))
    i_pk = int(np.argmax(np.where(sel, wp, -1)))
    j1 = i_pk
    while j1 > i_from and ws[j1] > 0.2 * wp[i_pk]:
        j1 -= 1
    j0 = max(int(np.searchsorted(t, t[j1] - 0.4)), i_from)
    if j1 - j0 < 10:
        return None
    i_top = j0 + int(np.argmin(ws[j0:j1 + 1]))
    h0 = max(int(np.searchsorted(t, t[i_top] - 1.5)), i_from)
    if i_top - h0 < 10:
        return None
    i_hump = h0 + int(np.argmax(ws[h0:i_top]))
    j = i_hump
    while j > i_from and ws[j] > 40:
        j -= 1
    while j > i_from and ws[j] > 15:
        j -= 1
    tb, tp = float(t[i_top] - t[j]), float(t[i_pk] - t[i_top])
    return dict(onset_s=_f(t[j], 4), top_s=_f(t[i_top], 4), peak_s=_f(t[i_pk], 4), peak_dps=_f(wp[i_pk], 1),
                backswing_peak_dps=_f(ws[i_hump], 1), backswing_s=_f(tb, 3), top_to_peak_s=_f(tp, 3),
                ratio=_f(tb / tp if tp > 0 else None, 2))


def ready_stats(t: np.ndarray, wmag: np.ndarray, amag: np.ndarray, ready: np.ndarray, t_on: float,
                t_green: float | None, fs: float) -> dict:
    """The half second before the takeaway: how still the club was, and whether the firmware's
    "Ready" display was on."""
    rms = np.sqrt(smooth(wmag ** 2, round(0.05 * fs)))
    pre = _span(t, t_on - 0.55, t_on - 0.05)
    i_end = int(np.searchsorted(t, t_on - 0.05)) - 1
    still = {}
    for thr in (3, 8, 15, 30):
        j = i_end
        while j >= 0 and rms[j] < thr:
            j -= 1
        still[f"under_{thr}"] = _f((i_end - j) / fs, 2)
    on = np.flatnonzero(ready[: max(i_end, 0)])
    out = dict(gyro_rms_dps=_f(np.sqrt(np.mean(wmag[pre] ** 2)), 1) if np.any(pre) else None,
               gyro_max_dps=_f(wmag[pre].max(), 1) if np.any(pre) else None,
               acc_dev_max_g=_f(np.abs(amag[pre] - 1).max(), 3) if np.any(pre) else None,
               still_before_s=still, green_to_onset_s=_f(t_on - t_green, 3) if t_green is not None else None,
               ready_off_before_onset_s=_f(t_on - t[on[-1]], 2) if len(on) else None)
    if t_green is not None:
        cd = _span(t, PRESS_SETTLE_S, t_green)
        out["countdown_still_fraction"] = _f(np.mean(rms[cd] < STILL_DPS), 2) if np.any(cd) else None
    return out


def highpass(x: np.ndarray, rate: float, f_hz: float) -> np.ndarray:
    """Zero every frequency under f_hz (FFT; the recordings are seconds long)."""
    sp = np.fft.rfft(x)
    sp[np.fft.rfftfreq(len(x), 1 / rate) < f_hz] = 0
    return np.fft.irfft(sp, len(x))


def strike_sound(x, tm, t_pass: float, floor_rms: float | None, rate: float) -> dict | None:
    """A ball strike: above STRIKE_HP_HZ, a 1 ms frame >= STRIKE_RISE_DB over the median of the
    10 ms before it, from 50 ms before to 80 ms after the passage. The whoosh rises more slowly
    and its gusts are low (in the recorded practice swings, 100-150 Hz)."""
    te, env = envelope(highpass(x, rate, STRIKE_HP_HZ), tm, rate)
    s = np.flatnonzero(_span(te, t_pass - 0.05, t_pass + 0.08))
    best, i_b = 0.0, None
    for i in s:
        if i < 10:
            continue
        rise = db(env[i]) - db(np.median(env[i - 10:i]))
        if rise > best:
            best, i_b = rise, int(i)
    if i_b is None or best < STRIKE_RISE_DB:
        return None
    i_pk = i_b + int(np.argmax(env[i_b:i_b + 6]))
    on = sound_onset(x, tm, te[i_pk], floor_rms or 1e-4)
    return dict(peak_dbfs=_f(db(env[i_pk]), 1), band=f"above {STRIKE_HP_HZ:g} Hz", peak_t_s=_f(te[i_pk], 4), onset_t_s=_f(on, 4), rise_db=_f(best, 1),
                above_floor_db=_f(db(env[i_pk]) - db(floor_rms), 1) if floor_rms else None,
                main_freq_hz=_f(main_freq(x, rate, int(np.searchsorted(tm, on))) if on else None, 0))


# --------------------------------------------------------------------------- one recording
def analyse(name: str, data: bytes, club: str = "driver", roll: float = ROLL_DEG) -> tuple[dict, dict]:
    """(stats, arrays for the plots)."""
    rec = gsx.read(data)
    m = rec.meta
    im, mm = rec.imu_meta, m.get("mic", {})
    st: dict = dict(name=name, rec=m.get("rec"), fw=m.get("fw"), rtc_start=m.get("rtc_start"), end=m.get("end"),
                    dur_s=m.get("dur_s"), reset_reason=m.get("reset_reason"))
    ev = rec.event_list()
    st["events"] = [dict(t_s=round(t, 4), event=n, arg=a) for t, n, a in ev]
    t_green = rec.event_time_s("green_on")
    stops = [t for t, n, _ in ev if n in ("stop", "timeout")]
    t_stop = stops[-1] if stops else None
    reds = [(t, a) for t, n, a in ev if n == "red_on"]
    offs = {a: t for t, n, a in ev if n == "light_off"}
    st["countdown"] = dict(red=[[round(t, 3), round(offs.get(a, np.nan), 3)] for t, a in reds],
                           green=_f(t_green, 3), stop=_f(t_stop, 3))

    # ---- IMU
    t = rec.imu_time_s()
    gyro, acc = rec.gyro_dps, rec.accel_g
    wmag, amag = np.linalg.norm(gyro, axis=1), np.linalg.norm(acc, axis=1)
    c = rec.imu_clock()
    k = rec.frame_k()
    imu: dict = dict(frames=len(rec.imu), lost=int(rec.gaps["lost"].sum()) if len(rec.gaps) else 0,
                     gaps=int(np.sum(rec.gaps["lost"] > 0)) if len(rec.gaps) else 0,
                     odr_nominal_hz=im.get("odr_hz"), rate_hz=_f(c.rate_hz if c else None, 2),
                     clock_late_ms_median=_f(c.late_us_median / 1000 if c else None, 3),
                     clock_late_ms_max=_f(c.late_us_max / 1000 if c else None, 3),
                     t_first_s=_f(t[0] if len(t) else None, 4), t_last_s=_f(t[-1] if len(t) else None, 4),
                     cfg_ok=im.get("cfg_ok"), full=im.get("full"))
    if len(rec.polls) > 1:
        pi = np.diff(rec.polls["t_us"]) / 1000
        imu["polls"] = dict(n=len(rec.polls), interval_ms_median=_f(np.median(pi), 2),
                            interval_ms_p99=_f(np.percentile(pi, 99), 2), interval_ms_max=_f(pi.max(), 2),
                            fifo_bytes_max=int(rec.polls["fifo_bytes"].max()),
                            frames_per_read_max=int(rec.polls["frames"].max()))
    st["imu"] = imu

    # what the normal StickS3 firmware would have done (lifecycle capture + analysis, lc-0.2)
    fs = c.rate_hz if c else float(im.get("odr_hz", 1600))
    ana_ev, ready = None, np.zeros(len(t), bool)
    if len(t) > 100:
        windows, ready = replay_firmware(stick_recording(rec, roll), float(t[0]), club, roll)
    else:
        windows = []
    st["firmware"] = dict(alg="lc-0.2", roll_deg=roll, club=club, windows=windows)
    main_w = next((w for w in windows if w["cls"] in SWING_CLASSES), None)
    if main_w:
        e = main_w["events_s"]
        ana_ev = dict(t_start=e["onset"], t_top=e["top"], t_passage=e["passage"],
                      t_impact=e["contact"] if e["contact"] is not None else e["passage"])
        st["analysis"] = dict(found=True, cls=main_w["cls"], end=main_w["end"], address=main_w["address"],
                              contact=e["contact"] is not None, events_s=ana_ev, metrics=main_w["metrics"])
    else:
        st["analysis"] = dict(found=False, reasons=[f"{w['end']}, {w['cls']}: {w['cls_reason']}" for w in windows]
                              or ["no motion captured"])
    st["phases"] = simple_phases(t, gyro, t_green if t_green is not None else PRESS_SETTLE_S, fs)

    # address: after the start press settles, until green (or the takeaway, if earlier)
    a0 = PRESS_SETTLE_S
    a1 = t_green if t_green is not None else (a0 + 2.0)
    if ana_ev:
        a1 = min(a1, ana_ev["t_start"] - 0.2)
    sel = _span(t, a0, a1)
    if np.sum(sel) > 0.5 * (im.get("odr_hz") or 1600):
        g, ac = gyro[sel], acc[sel]
        am = ac.mean(axis=0)
        up = am / np.linalg.norm(am)
        st["address"] = dict(
            from_s=round(a0, 3), to_s=round(float(a1), 3), samples=int(np.sum(sel)),
            still=bool(wmag[sel].max() < STILL_DPS), gyro_max_dps=_f(wmag[sel].max(), 2),
            gyro_bias_dps=[_f(v, 3) for v in g.mean(axis=0)], gyro_noise_dps=[_f(v, 3) for v in g.std(axis=0)],
            gyro_rms_dps=_f(np.sqrt(np.mean(wmag[sel] ** 2)), 3),
            acc_mean_g=[_f(v, 4) for v in am], acc_noise_mg=[_f(v * 1000, 2) for v in ac.std(axis=0)],
            acc_norm_g=_f(np.linalg.norm(am), 4),
            # gravity in sensor axes: the angle of each sensor axis from straight up
            axis_from_up_deg=[_f(np.degrees(np.arccos(np.clip(u, -1, 1))), 1) for u in up],
        )
        t_on = ana_ev["t_start"] if ana_ev else (st["phases"] or {}).get("onset_s")
        gz = None
        if t_on is not None:
            ts_ = _span(t, t_on, t_on + 0.15)
            gz = float(gyro[ts_, 2].mean()) if np.any(ts_) else None
        st["address"]["roll_from_data_deg"] = _f(roll_from_data(up, gz), 1)
    t_on = ana_ev["t_start"] if ana_ev else (st["phases"] or {}).get("onset_s")
    if t_on is not None:
        st["ready"] = ready_stats(t, wmag, amag, ready, t_on, t_green, fs)
    # swing: the takeaway (or the first motion after address) to the stop press
    s0 = ana_ev["t_start"] - 0.1 if ana_ev else None
    if s0 is None:
        mv = np.flatnonzero((t > a1) & (wmag > SWING_DPS))
        s0 = float(t[mv[0]]) - 0.1 if len(mv) else None
    s1 = (t_stop - 0.05) if t_stop is not None else (float(t[-1]) if len(t) else None)
    jerk = jerk_g_per_ms(acc, t)
    t_jolt = None
    if s0 is not None and s1 is not None and s1 > s0:
        sw_sel = _span(t, s0, s1)
        i_w, i_a = np.argmax(np.where(sw_sel, wmag, -1)), np.argmax(np.where(sw_sel, amag, -1))
        fsc = rr.full_scale_counts(float(im.get("range_dps", 2000)), float(im.get("lsb_per_dps", 16.384)),
                                   float(im.get("range_g", 16)), float(im.get("lsb_per_g", 2048.0)))
        cs = rr.clip_stats(rec.imu[sw_sel], fsc)
        # the impact jolt: the sharpest change of acceleration from the peak rotation on
        # (near the analysis' impact if it found one)
        j0 = (ana_ev["t_impact"] - 0.05) if ana_ev else float(t[i_w]) - 0.15
        j1 = (ana_ev["t_impact"] + 0.05) if ana_ev else min(float(t[i_w]) + 0.25, s1)
        js = _span(t, j0, j1)
        if np.any(js):
            i_j = int(np.argmax(np.where(js, jerk, -1)))
            t_jolt = float(t[i_j])
        st["swing"] = dict(
            from_s=round(s0, 3), to_s=round(s1, 3),
            peak_rate_dps=_f(wmag[i_w], 1), peak_rate_t_s=_f(t[i_w], 4),
            peak_rate_axes_dps=[_f(np.abs(gyro[sw_sel, j]).max(), 1) for j in range(3)],
            peak_acc_g=_f(amag[i_a], 2), peak_acc_t_s=_f(t[i_a], 4),
            peak_acc_axes_g=[_f(np.abs(acc[sw_sel, j]).max(), 2) for j in range(3)],
            clipped={ax: v["clip_pos"] + v["clip_neg"] for ax, v in cs.items()},
            longest_clip={ax: v["longest_clip"] for ax, v in cs.items()},
            near_rail={ax: v["near_pos"] + v["near_neg"] for ax, v in cs.items()},
            impact_jolt_t_s=_f(t_jolt, 4), impact_jolt_g_per_ms=_f(jerk[i_j], 2) if t_jolt is not None else None,
        )

    # ---- microphone
    rate = rec.mic_rate_hz
    tm = rec.mic_time_s()
    x = rec.mic.astype(float) / 32768.0
    mc = rec.mic_clock()
    mic: dict = dict(samples=len(rec.mic), rate_nominal_hz=rate, rate_hz=_f(mc.rate_hz if mc else None, 2),
                     clock_late_ms_median=_f(mc.late_us_median / 1000 if mc else None, 3),
                     clock_late_ms_max=_f(mc.late_us_max / 1000 if mc else None, 3),
                     t_first_s=_f(tm[0] if len(tm) else None, 4), t_last_s=_f(tm[-1] if len(tm) else None, 4),
                     adc_vol_db=mm.get("adc_vol_db"), gain=mm.get("gain"),
                     restarts=int(np.sum(rec.mic_blocks["flags"] & 1)) if len(rec.mic_blocks) else 0,
                     lost_blocks=int(sum(a for _, n, a in ev if n == "mic_lost")))
    te, env = envelope(x, tm, rate)
    floor_rms = None
    if len(x):
        hi, lo = mm.get("clip_hi", 32751), mm.get("clip_lo", -32752)
        mic["clipped"] = int(np.sum((rec.mic >= hi) | (rec.mic <= lo)))
        ip = int(np.argmax(np.abs(x)))
        mic["peak_dbfs"], mic["peak_t_s"] = _f(db(abs(x[ip])), 1), _f(tm[ip], 4)
        asel = _span(tm, a0, a1)
        if np.sum(asel) > rate * 0.3:
            floor_rms = float(np.sqrt(np.mean((x[asel] - x[asel].mean()) ** 2)))
            mic["dc_offset"] = _f(x[asel].mean() * 32768, 1)
            mic["floor_dbfs"] = _f(db(floor_rms), 1)
        if ana_ev and floor_rms:
            for nm, (u0, u1) in (("backswing", (ana_ev["t_start"], ana_ev["t_top"])),
                                 ("downswing", (ana_ev["t_top"], ana_ev["t_impact"] - 0.005))):
                ss = _span(tm, u0, u1)
                if np.sum(ss) > 16:
                    mic[f"{nm}_dbfs"] = _f(db(np.sqrt(np.mean(x[ss] ** 2))), 1)
                    mic[f"{nm}_above_floor_db"] = _f(db(np.sqrt(np.mean(x[ss] ** 2))) - db(floor_rms), 1)
        if ana_ev and len(te):
            # the downswing whoosh: the loudest 1 ms from the top to 50 ms after the passage
            t_pass = ana_ev["t_passage"] if ana_ev["t_passage"] is not None else ana_ev["t_impact"]
            es = _span(te, ana_ev["t_top"], t_pass + 0.05)
            if np.any(es):
                ie = int(np.argmax(np.where(es, env, -1)))
                t_rate = (st.get("swing") or {}).get("peak_rate_t_s")
                mic["whoosh"] = dict(peak_dbfs=_f(db(env[ie]), 1), peak_t_s=_f(te[ie], 4),
                                     above_floor_db=_f(db(env[ie]) - db(floor_rms), 1) if floor_rms else None,
                                     minus_rate_peak_ms=_f((te[ie] - t_rate) * 1000, 1) if t_rate is not None else None)
            sk = strike_sound(x, tm, t_pass, floor_rms, rate)
            if sk:
                sk["minus_imu_jolt_ms"] = (_f((sk["onset_t_s"] - t_jolt) * 1000, 2)
                                           if sk["onset_t_s"] is not None and t_jolt is not None else None)
            mic["impact"] = sk
            if not sk:
                mic["no_strike"] = (f"no 1 ms rise of {STRIKE_RISE_DB:g} dB above {STRIKE_HP_HZ:g} Hz near "
                                    "the passage (no ball, or the strike was quiet)")
    st["mic"] = mic

    # ---- the stop press: button event, IMU jolt, mic click
    downs = [tt for tt, n, _ in ev if n == "btn_a_down"]
    if t_stop is not None:
        tb = min(downs, key=lambda v: abs(v - t_stop)) if downs else t_stop
        click: dict = dict(button_t_s=_f(tb, 4))
        js = _span(t, tb - 0.1, tb + 0.2)
        if np.any(js):
            i_j = int(np.argmax(np.where(js, jerk, -1)))
            click["imu_jolt_t_s"], click["imu_jolt_g_per_ms"] = _f(t[i_j], 4), _f(jerk[i_j], 3)
        if len(te):
            es = _span(te, tb - 0.1, tb + 0.2)
            if np.any(es):
                ie = int(np.argmax(np.where(es, env, -1)))
                on = sound_onset(x, tm, te[ie], floor_rms or 1e-4)
                click["mic_peak_dbfs"], click["mic_onset_t_s"] = _f(db(env[ie]), 1), _f(on, 4)
                if floor_rms:
                    click["mic_above_floor_db"] = _f(db(env[ie]) - db(floor_rms), 1)
                if on is not None and "imu_jolt_t_s" in click:
                    click["mic_minus_imu_ms"] = _f((on - click["imu_jolt_t_s"]) * 1000, 2)
        if "imu_jolt_t_s" in click:
            click["button_minus_imu_ms"] = _f((tb - click["imu_jolt_t_s"]) * 1000, 1)
        st["stop_press"] = click

    # ---- slow sensors
    slow = {}
    for kind, nm in rec.slow_names().items():
        ts, v = rec.slow_series(nm)
        if len(v):
            slow[nm] = dict(n=len(v), first=_f(v[0], 3), last=_f(v[-1], 3), min=_f(v.min(), 3), max=_f(v.max(), 3))
    st["slow"] = slow

    arrays = dict(t=t, gyro=gyro, acc=acc, wmag=wmag, amag=amag, jerk=jerk, tm=tm, x=x, te=te, env=env, rate=rate,
                  rec=rec, ana_ev=ana_ev, t_jolt=t_jolt, floor=floor_rms, address=(a0, a1))
    return st, arrays


# --------------------------------------------------------------------------- plots
def _marks(ax, st, ana_ev, labels=False):
    for r0, r1 in st["countdown"]["red"]:
        ax.axvspan(r0, r1 if np.isfinite(r1) else r0 + 1, color="#d03b3b", alpha=0.10, lw=0)
    if st["countdown"]["green"] is not None:
        ax.axvline(st["countdown"]["green"], color="#0ca30c", lw=1.0)
    if st["countdown"]["stop"] is not None:
        ax.axvline(st["countdown"]["stop"], color="#555", lw=1.0)
    if ana_ev:
        for kk, ls in (("t_start", "--"), ("t_top", "--"), ("t_impact", "-")):
            ax.axvline(ana_ev[kk], color="#111", lw=0.6, ls=ls)


def plot_overview(path: Path, st: dict, A: dict) -> None:
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    rec = A["rec"]
    fig, axs = plt.subplots(5, 1, figsize=(11, 12.5), sharex=True,
                            gridspec_kw=dict(height_ratios=[1.2, 1.2, 1, 1, 0.8]))
    col = ("#2a78d6", "#e5853b", "#3a9e5c")
    t = A["t"]
    brk = np.flatnonzero(np.diff(rec.frame_k()) > 1) + 1
    tt = np.insert(t, brk, np.nan)
    for j, nm in enumerate("xyz"):
        axs[0].plot(tt, np.insert(A["acc"][:, j], brk, np.nan), lw=0.6, color=col[j], label=f"a{nm}")
        axs[1].plot(tt, np.insert(A["gyro"][:, j], brk, np.nan), lw=0.6, color=col[j], label=f"g{nm}")
    axs[0].plot(tt, np.insert(A["amag"], brk, np.nan), lw=0.8, color="#111", label="|a|")
    axs[1].plot(tt, np.insert(A["wmag"], brk, np.nan), lw=0.8, color="#111", label="|ω|")
    rg, rd = rec.imu_meta.get("range_g", 16), rec.imu_meta.get("range_dps", 2000)
    for s in (1, -1):
        axs[0].axhline(s * rg, color="#b00020", lw=0.6, ls=":")
        axs[1].axhline(s * rd, color="#b00020", lw=0.6, ls=":")
    axs[0].set_ylabel("accelerometer (g)")
    axs[1].set_ylabel("gyro (deg/s)")
    axs[0].legend(loc="upper left", ncol=4, fontsize=8, frameon=False)
    axs[1].legend(loc="upper left", ncol=4, fontsize=8, frameon=False)
    if len(A["x"]):
        axs[2].plot(A["te"], db(A["env"]), lw=0.6, color="#2a78d6")
        axs[2].axhline(0, color="#b00020", lw=0.6, ls=":")
        axs[2].set_ylim(-100, 3)
        axs[3].specgram(A["x"], NFFT=512, Fs=A["rate"], noverlap=384, xextent=(A["tm"][0], A["tm"][-1]),
                        cmap="magma", vmin=-140, vmax=-20)
        axs[3].set_ylim(0, A["rate"] / 2)
    axs[2].set_ylabel("mic level, 1 ms RMS (dBFS)")
    axs[3].set_ylabel("mic frequency (Hz)")
    ax4b = axs[4].twinx()
    for nm, c_, ax_ in (("imu_temp_c", "#d03b3b", axs[4]), ("chip_temp_c", "#e5853b", axs[4]),
                        ("battery_mv", "#2a78d6", ax4b)):
        ts, v = rec.slow_series(nm)
        if len(v):
            ax_.plot(ts, v / (1000 if nm == "battery_mv" else 1), ".-", ms=3, lw=0.8, color=c_, label=nm)
    axs[4].set_ylabel("temperature (°C)")
    ax4b.set_ylabel("battery (V)", color="#2a78d6")
    axs[4].legend(loc="upper left", fontsize=8, frameon=False)
    for ax in axs:
        _marks(ax, st, A["ana_ev"])
    axs[-1].set_xlabel("seconds from the button press (red bands: countdown lights; green: go; grey: stop; "
                       "black: takeaway, top, impact or passage from the firmware replay)")
    found = st.get("analysis", {}).get("found")
    axs[0].set_title(f"{st['name']}: {st.get('dur_s')} s, {st['imu']['frames']} IMU frames "
                     f"({st['imu']['lost']} lost), {st['mic']['samples']} mic samples"
                     + ("" if found else " (the analysis found no swing)"))
    fig.tight_layout()
    fig.savefig(path, dpi=100)
    plt.close(fig)


def plot_timing(path: Path, st: dict, A: dict) -> None:
    """Impact and the stop press, ±80 ms, every sensor on one time axis."""
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    cols = []
    if A["t_jolt"] is not None:
        mi = st["mic"].get("impact") or {}
        cols.append(("impact" if st["analysis"].get("contact") else "passage", A["t_jolt"], A["t_jolt"],
                     mi.get("onset_t_s")))
    sp = st.get("stop_press")
    if sp and sp.get("imu_jolt_t_s") is not None:
        cols.append(("stop press", sp["button_t_s"], sp["imu_jolt_t_s"], sp.get("mic_onset_t_s")))
    if not cols:
        return
    fig, axs = plt.subplots(3, len(cols), figsize=(5.5 * len(cols), 8), squeeze=False)
    for c, (title, tc, tj, tmo) in enumerate(cols):
        w0, w1 = tc - 0.08, tc + 0.08
        s = _span(A["t"], w0, w1)
        axs[0, c].plot(A["t"][s] * 1000, A["amag"][s], ".-", ms=2, lw=0.7, color="#111", label="|a| (g)")
        axs[0, c].plot(A["t"][s] * 1000, A["jerk"][s], lw=0.7, color="#e5853b", label="jerk (g/ms)")
        axs[1, c].plot(A["t"][s] * 1000, A["wmag"][s], ".-", ms=2, lw=0.7, color="#2a78d6", label="|ω| (deg/s)")
        sm = _span(A["tm"], w0, w1)
        axs[2, c].plot(A["tm"][sm] * 1000, A["x"][sm], lw=0.5, color="#52514e", label="mic")
        for r in range(3):
            axs[r, c].axvline(tj * 1000, color="#e5853b", lw=0.8, ls="--")
            if tmo is not None:
                axs[r, c].axvline(tmo * 1000, color="#2a78d6", lw=0.8, ls="--")
            if title == "stop press":
                axs[r, c].axvline(tc * 1000, color="#555", lw=0.8)
            axs[r, c].legend(loc="upper left", fontsize=8, frameon=False)
        axs[0, c].set_title(f"{title}: IMU jolt (orange)" + (", mic onset (blue)" if tmo is not None else "")
                            + (", button event (grey)" if title == "stop press" else ""), fontsize=9)
        axs[2, c].set_xlabel("ms from the button press")
    fig.suptitle(f"{st['name']}: timing between the sensors")
    fig.tight_layout()
    fig.savefig(path, dpi=100)
    plt.close(fig)


# --------------------------------------------------------------------------- report
def _v(v, unit=""):
    if v is None:
        return "–"
    if isinstance(v, bool):
        return "yes" if v else "no"
    if isinstance(v, list):
        return " / ".join(_v(x) for x in v) + unit
    return f"{v}{unit}"


def recording_markdown(st: dict) -> str:
    L = [f"## {st['name']} (recording #{st.get('rec')})", ""]
    L.append(f"Recorded {st.get('rtc_start') or '(stick clock not set)'}, {st.get('dur_s')} s, ended by "
             f"{st.get('end')}; firmware {st.get('fw')}. Figures: `{Path(st['name']).stem}_overview.png`, "
             f"`{Path(st['name']).stem}_timing.png`.")
    L.append("")
    fw = st.get("firmware", {})
    a = st.get("analysis", {})
    L.append(f"**Normal StickS3 firmware, replayed** ({fw.get('alg')}, {fw.get('club')}, mount roll "
             f"{_v(fw.get('roll_deg'))}°): {len(fw.get('windows', []))} window(s).")
    L.append("")
    if fw.get("windows"):
        L += ["| window (s) | ended by | class | address | takeaway | top | passage | contact | finish | tempo |",
              "|---|---|---|---|---|---|---|---|---|---|"]
        for w in fw["windows"]:
            e = w["events_s"]
            L.append(f"| {w['from_s']:.2f}–{w['to_s']:.2f} | {w['end']} | {w['cls']} | {_v(w['address'])} | "
                     f"{_v(e['onset'])} | {_v(e['top'])} | {_v(e['passage'])} | {_v(e['contact'])} | {_v(e['finish'])} | "
                     f"{_v(_f(w['metrics'].get('tempo_ratio'), 2))} |")
        L.append("")
    if a.get("found"):
        mt = a["metrics"]
        L.append(f"The swing: **{a['cls']}**, tempo {_v(_f(mt.get('tempo_ratio'), 2))} (backswing "
                 f"{_v(_f(mt.get('backswing_s'), 3))} s, downswing {_v(_f(mt.get('downswing_s'), 3))} s to the "
                 f"{'contact' if a['contact'] else 'passage'}), backswing {_v(_f(mt.get('backswing_deg'), 0))}°, "
                 f"speed {_v(_f(mt.get('speed_mph'), 1))} mph, face {_v(_f(mt.get('face_deg'), 1))}° (relative to address), "
                 f"peak {_v(_f(mt.get('peak_rate_dps'), 0))} deg/s.")
    else:
        L.append(f"**No swing found:** {'; '.join(map(str, a.get('reasons', [])))}.")
    ph = st.get("phases")
    if ph:
        L.append(f"Model-free cross-check (rotation across the shaft): takeaway {ph['onset_s']} s, top {ph['top_s']} s, "
                 f"peak {ph['peak_dps']} deg/s at {ph['peak_s']} s; backswing {ph['backswing_s']} s, top to peak "
                 f"{ph['top_to_peak_s']} s, ratio {ph['ratio']}.")
    rd = st.get("ready")
    if rd:
        sb = rd["still_before_s"]
        L.append(f"Before the takeaway (last 0.5 s): \\|ω\\| RMS {_v(rd['gyro_rms_dps'])}, max {_v(rd['gyro_max_dps'])} deg/s, "
                 f"\\|a\\| within {_v(rd['acc_dev_max_g'])} g of 1 g; still (50 ms RMS) under 3 / 8 / 15 / 30 deg/s for "
                 f"{_v(sb['under_3'])} / {_v(sb['under_8'])} / {_v(sb['under_15'])} / {_v(sb['under_30'])} s; green → takeaway "
                 f"{_v(rd['green_to_onset_s'])} s; the firmware's \"Ready\" was "
                 + ("never on" if rd["ready_off_before_onset_s"] is None else f"last on {rd['ready_off_before_onset_s']} s before")
                 + ".")
    L.append("")
    im = st["imu"]
    L += ["| IMU | value |", "|---|---|",
          f"| frames, lost (gaps) | {im['frames']}, {im['lost']} ({im['gaps']}) |",
          f"| sample rate measured (nominal) | {_v(im['rate_hz'])} Hz ({_v(im['odr_nominal_hz'])}) |",
          f"| FIFO read stamps after the sample: median, max | {_v(im['clock_late_ms_median'])}, {_v(im['clock_late_ms_max'])} ms |"]
    if "polls" in im:
        p = im["polls"]
        L.append(f"| FIFO reads: interval median, p99, max | {p['interval_ms_median']}, {p['interval_ms_p99']}, "
                 f"{p['interval_ms_max']} ms ({p['n']} reads; most bytes {p['fifo_bytes_max']} of 2048) |")
    ad = st.get("address")
    if ad:
        L += [f"| address {ad['from_s']}–{ad['to_s']} s: still (max \\|ω\\|) | {_v(ad['still'])} ({ad['gyro_max_dps']} deg/s) |",
              f"| gyro bias x / y / z | {_v(ad['gyro_bias_dps'])} deg/s |",
              f"| gyro noise (SD) x / y / z | {_v(ad['gyro_noise_dps'])} deg/s |",
              f"| accel mean x / y / z (norm) | {_v(ad['acc_mean_g'])} g ({ad['acc_norm_g']} g) |",
              f"| accel noise (SD) x / y / z | {_v(ad['acc_noise_mg'])} mg |",
              f"| sensor x / y / z axis from straight up | {_v(ad['axis_from_up_deg'])}° |",
              f"| roll about the shaft from the data (gravity, takeaway) | {_v(ad.get('roll_from_data_deg'))}° |"]
    sw = st.get("swing")
    if sw:
        clip = ", ".join(f"{k_} {v}" for k_, v in sw["clipped"].items() if v) or "none"
        near = ", ".join(f"{k_} {v}" for k_, v in sw["near_rail"].items() if v) or "none"
        L += [f"| swing {sw['from_s']}–{sw['to_s']} s: peak \\|ω\\| | {sw['peak_rate_dps']} deg/s at {sw['peak_rate_t_s']} s "
              f"(axes {_v(sw['peak_rate_axes_dps'])}) |",
              f"| peak \\|a\\| | {sw['peak_acc_g']} g at {sw['peak_acc_t_s']} s (axes {_v(sw['peak_acc_axes_g'])}) |",
              f"| clipped samples (≥ 99.9 % of range) | {clip} |",
              f"| near the rail (≥ 95 %) | {near} |",
              f"| impact jolt (sharpest change of a) | {_v(sw['impact_jolt_t_s'])} s, {_v(sw['impact_jolt_g_per_ms'])} g/ms |"]
    mc = st["mic"]
    L += ["", "| Microphone | value |", "|---|---|",
          f"| samples, rate measured (nominal) | {mc['samples']}, {_v(mc['rate_hz'])} Hz ({mc['rate_nominal_hz']}) |",
          f"| first sample at | {_v(mc['t_first_s'])} s from the press |",
          f"| ADC volume, gain | {_v(mc['adc_vol_db'])} dB, ×{_v(mc['gain'])} |",
          f"| lost blocks, restarts | {mc['lost_blocks']}, {mc['restarts']} |",
          f"| DC offset, floor at address | {_v(mc.get('dc_offset'))} counts, {_v(mc.get('floor_dbfs'))} dBFS |",
          f"| loudest | {_v(mc.get('peak_dbfs'))} dBFS at {_v(mc.get('peak_t_s'))} s; clipped samples {_v(mc.get('clipped'))} |",
          f"| backswing / downswing level above the floor | {_v(mc.get('backswing_above_floor_db'))} / "
          f"{_v(mc.get('downswing_above_floor_db'))} dB |"]
    wh = mc.get("whoosh")
    if wh:
        L.append(f"| downswing whoosh: peak, above floor, − the peak rotation | {_v(wh['peak_dbfs'])} dBFS at "
                 f"{_v(wh['peak_t_s'])} s, {_v(wh['above_floor_db'])} dB, {_v(wh['minus_rate_peak_ms'])} ms |")
    ip = mc.get("impact")
    if ip:
        L.append(f"| strike sound: peak, onset, rise, above floor, main frequency | {_v(ip['peak_dbfs'])} dBFS, "
                 f"{_v(ip['onset_t_s'])} s, {_v(ip['rise_db'])} dB in 1 ms, {_v(ip['above_floor_db'])} dB, "
                 f"{_v(ip['main_freq_hz'])} Hz |")
        L.append(f"| strike sound onset − IMU jolt | {_v(ip['minus_imu_jolt_ms'])} ms |")
    elif mc.get("no_strike"):
        L.append(f"| strike sound | none: {mc['no_strike']} |")
    sp = st.get("stop_press")
    if sp:
        L += ["", "| Stop press | value |", "|---|---|",
              f"| button event | {_v(sp.get('button_t_s'))} s |",
              f"| IMU jolt | {_v(sp.get('imu_jolt_t_s'))} s ({_v(sp.get('imu_jolt_g_per_ms'))} g/ms) |",
              f"| mic click onset (above floor) | {_v(sp.get('mic_onset_t_s'))} s ({_v(sp.get('mic_above_floor_db'))} dB) |",
              f"| mic − IMU | {_v(sp.get('mic_minus_imu_ms'))} ms |",
              f"| button event − IMU jolt | {_v(sp.get('button_minus_imu_ms'))} ms |"]
    if st["slow"]:
        L += ["", "| Slow sensor | n | first | last | min | max |", "|---|---|---|---|---|---|"]
        for nm, s in st["slow"].items():
            L.append(f"| {nm} | {s['n']} | {s['first']} | {s['last']} | {s['min']} | {s['max']} |")
    L += ["", "Events: " + ", ".join(f"{e['event']}{'(' + str(e['arg']) + ')' if e['arg'] else ''} {e['t_s']:.3f}"
                                     for e in st["events"]), ""]
    return "\n".join(L)


def summary_markdown(sts: list[dict]) -> str:
    L = ["## Summary", "",
         "| Rec | s | IMU Hz | lost | mic Hz | roll (data) | before takeaway: \\|ω\\| RMS, still < 8 | green → takeaway "
         "| firmware: windows, class | tempo | model-free ratio | peak \\|ω\\| | peak \\|a\\| | clipped g / a "
         "| mic floor | whoosh above floor | strike | click mic − IMU | button lag |",
         "|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|"]
    for s in sts:
        sw, ad, mc, rd = s.get("swing", {}), s.get("address", {}), s["mic"], s.get("ready") or {}
        cg = sum(v for k_, v in sw.get("clipped", {}).items() if k_.startswith("g")) if sw else None
        ca = sum(v for k_, v in sw.get("clipped", {}).items() if k_.startswith("a")) if sw else None
        a, wins = s.get("analysis", {}), s.get("firmware", {}).get("windows", [])
        sp = s.get("stop_press") or {}
        L.append("| " + " | ".join(_v(v) for v in (
            s.get("rec"), _f(s.get("dur_s"), 2), s["imu"]["rate_hz"], s["imu"]["lost"], mc.get("rate_hz"),
            ad.get("roll_from_data_deg"),
            f"{_v(rd.get('gyro_rms_dps'))}, {_v((rd.get('still_before_s') or {}).get('under_8'))} s",
            rd.get("green_to_onset_s"),
            f"{len(wins)}, {a['cls'] + ' (' + a['end'] + ')' if a.get('found') else 'no swing'}",
            _f(a.get("metrics", {}).get("tempo_ratio"), 2) if a.get("found") else None,
            (s.get("phases") or {}).get("ratio"), sw.get("peak_rate_dps"), sw.get("peak_acc_g"),
            f"{_v(cg)} / {_v(ca)}", mc.get("floor_dbfs"), (mc.get("whoosh") or {}).get("above_floor_db"),
            "yes" if mc.get("impact") else "none", sp.get("mic_minus_imu_ms"), sp.get("button_minus_imu_ms"))) + " |")
    L.append("")
    L.append("Units: Hz measured from the clock fits; |ω| in deg/s, |a| in g; mic levels in dBFS (0 = full scale), "
             "differences in dB; timing differences in ms (mic − IMU positive: the mic hears it after the IMU feels it; "
             "button lag: the button event after the press's jolt). Tempo: the firmware's (backswing / downswing to the "
             "contact or passage); model-free ratio: backswing / top to the peak rotation.")
    return "\n".join(L) + "\n"


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("inputs", nargs="+", type=Path, help=".gsx files, folders, or the download ZIP")
    ap.add_argument("--club", default="driver", help="the club swung (for the replay's speed and lever)")
    ap.add_argument("--roll", type=float, default=ROLL_DEG,
                    help="the stick's roll about the shaft for the replay (default: the firmware's nominal)")
    ap.add_argument("--out", type=Path, default=Path("experiment_report"))
    ap.add_argument("--no-plots", action="store_true")
    a = ap.parse_args(argv)
    items = load_inputs(a.inputs)
    if not items:
        print("no .gsx recordings found", file=sys.stderr)
        return 1
    a.out.mkdir(parents=True, exist_ok=True)
    sts, parts = [], ["# Experiment step 1: sensor report", "",
                      "Generated by `sim/exp_report.py` from the recordings below (docs/10_experiment.md). "
                      "Times are seconds from the button press that started each recording.", ""]
    for name, data in items:
        try:
            st, A = analyse(name, data, a.club, a.roll)
        except Exception as e:  # a damaged file: say so, go on with the others
            print(f"{name}: {type(e).__name__}: {e}", file=sys.stderr)
            parts += [f"## {name}", "", f"Could not read: {type(e).__name__}: {e}", ""]
            continue
        if not a.no_plots:
            stem = Path(name).stem
            plot_overview(a.out / f"{stem}_overview.png", st, A)
            plot_timing(a.out / f"{stem}_timing.png", st, A)
        sts.append(st)
        parts.append(recording_markdown(st))
        an = st.get("analysis", {})
        print(f"{name}: {st['imu']['frames']} IMU frames, {st['mic']['samples']} mic samples, "
              + (f"{an['cls']}, tempo {_f(an['metrics'].get('tempo_ratio'), 2)}" if an.get("found") else "no swing"))
    if sts:
        parts.insert(4, summary_markdown(sts))
    (a.out / "report.md").write_text("\n".join(parts))
    (a.out / "summary.json").write_text(json.dumps(rr._jsonable(sts), indent=2) + "\n")
    print(f"wrote {a.out / 'report.md'}")
    return 0


if __name__ == "__main__":
    sys.exit(main())

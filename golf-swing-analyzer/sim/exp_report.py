"""Experiment step 1 report (docs/10_experiment.md): what each StickS3 sensor recorded.

    python sim/exp_report.py RECORDINGS... [--club driver] [--out DIR]

RECORDINGS are .gsx files, folders holding them, or the ZIP saved by web/experiment.html.
For each recording: one figure with every sensor on one time axis (seconds from the button
press, the countdown shaded), a timing figure (impact and the stop click, all sensors), and a
section in report.md:
  * IMU: frames, loss, measured rate, FIFO reads; at address (the still countdown) the bias and
    noise per axis and the gravity direction; in the swing the peaks, clipping, the reference
    analysis (takeaway, top, impact, tempo; the firmware's v0.3 settings) and the lifecycle
    detector's class;
  * microphone: measured rate, DC offset, noise floor at address, loudest sound, clipping, the
    impact sound (onset, main frequency) and the downswing "whoosh" against the floor;
  * timing between the sensors: impact jolt (IMU) against the impact sound (mic), and the stop
    press (button event, IMU jolt, mic click);
  * slow sensors (temperatures, battery, USB, charging) and the events.
A summary of all recordings ends report.md; summary.json holds every number.

Every number is computed from the recording; nothing is interpolated or filled in. The mount is
assumed nominal (the StickS3 firmware's 60° roll) for the reference analysis: angles that depend
on it are approximate. Synthetic test data lives in sim/tests/test_experiment.py and is labelled
synthetic there; it is never physical evidence.
"""
from __future__ import annotations

import argparse
import io
import json
import sys
import zipfile
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))

import raw_report as rr  # noqa: E402
from swingsim import gsx  # noqa: E402

STILL_DPS = 8.0          # |w| below this counts as still (the lifecycle's address test, docs/09)
SWING_DPS = 30.0         # |w| above this counts as motion when the analysis finds no takeaway
PRESS_SETTLE_S = 0.3     # skip this long after the start press (the stick is still moving from it)
ENV_MS = 1.0             # microphone envelope frame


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


def export_of(rec: gsx.Recording, name: str, club: str) -> rr.SwingExport:
    """The recording's IMU as a raw swing export, so raw_report's analysis runs on it."""
    im = rec.imu_meta
    k = rec.frame_k()
    c = rec.imu_clock()
    fs = c.rate_hz if c else float(im.get("odr_hz", 1600))
    lsb_d, lsb_g = float(im.get("lsb_per_dps", 16.384)), float(im.get("lsb_per_g", 2048.0))
    rng_d, rng_g = float(im.get("range_dps", 2000)), float(im.get("range_g", 16))
    fsc = rr.full_scale_counts(rng_d, lsb_d, rng_g, lsb_g)
    gap_first = np.concatenate([[False], np.diff(k) > 1])
    meta = dict(club_id=club, measured_odr_hz=fs, gyro_range_dps=rng_d, acc_range_g=rng_g,
                raw=dict(seq_is_absolute=True, gaps_complete=True, lsb_per_dps=lsb_d, lsb_per_g=lsb_g))
    return rr.SwingExport(session="experiment", swing_id=rec.meta.get("rec", name), seq=k.astype(np.int64),
                          t_us=np.floor(k * 1e6 / fs + 0.5).astype(np.int64), raw=rec.imu.astype(np.int32),
                          flags=rr.export_flags(rec.imu, fsc, gap_first), meta=meta)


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


# --------------------------------------------------------------------------- one recording
def analyse(name: str, data: bytes, club: str = "driver") -> tuple[dict, dict]:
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

    # reference analysis (raw_report's swing path) on the whole recording
    ana_ev = None
    try:
        sw, _, ana = rr.swing_stats(export_of(rec, name, club), club)
        a = sw["analysis"]
        if isinstance(a, dict):
            t_first = float(t[0])
            ana_ev = {kk: t_first + v for kk, v in a["events"].items()}
            st["analysis"] = dict(found=True, events_s={kk: round(v, 4) for kk, v in ana_ev.items()},
                                  metrics={kk: (_f(v, 3) if isinstance(v, float) else v) for kk, v in a["metrics"].items()},
                                  quality={kk: (_f(v, 3) if isinstance(v, float) else v) for kk, v in a["quality"].items()},
                                  more_swings=a["more_swings"])
        else:
            st["analysis"] = dict(found=False, reasons=[r["reason"] for r in a])
        st["lifecycle"] = dict(cls=sw["lifecycle"]["cls"], reason=sw["lifecycle"]["cls_reason"],
                               tempo=_f(sw["lifecycle"]["metrics"].get("tempo_ratio"), 3))
    except Exception as e:  # a recording without a swing (or too short) still gets its sensor tables
        st["analysis"] = dict(found=False, reasons=[f"{type(e).__name__}: {e}"])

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
        # the impact sound: the loudest moment near the IMU's impact
        t_ref = t_jolt if t_jolt is not None else (ana_ev["t_impact"] if ana_ev else None)
        if t_ref is not None and len(te):
            es = _span(te, t_ref - 0.25, t_ref + 0.25)
            if np.any(es):
                ie = int(np.argmax(np.where(es, env, -1)))
                on = sound_onset(x, tm, te[ie], floor_rms or 1e-4)
                mic["impact"] = dict(peak_dbfs=_f(db(env[ie]), 1), peak_t_s=_f(te[ie], 4), onset_t_s=_f(on, 4),
                                     above_floor_db=_f(db(env[ie]) - db(floor_rms), 1) if floor_rms else None,
                                     main_freq_hz=_f(main_freq(x, rate, int(np.searchsorted(tm, on))) if on else None, 0),
                                     minus_imu_jolt_ms=_f((on - t_jolt) * 1000, 2) if on is not None and t_jolt is not None else None)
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
                       "black: takeaway, top, impact from the analysis)")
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
        mi = st["mic"].get("impact", {})
        cols.append(("impact", A["t_jolt"], A["t_jolt"], mi.get("onset_t_s")))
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
    a = st.get("analysis", {})
    if a.get("found"):
        e, mt = a["events_s"], a["metrics"]
        L.append(f"**Reference analysis** (firmware v0.3 settings, nominal mount): takeaway {e['t_start']:.3f} s, "
                 f"top {e['t_top']:.3f} s, impact {e['t_impact']:.3f} s; tempo {_v(mt.get('tempo_ratio'))}, "
                 f"backswing {_v(mt.get('backswing_s'))} s, downswing {_v(mt.get('downswing_s'))} s, "
                 f"head speed {_v(mt.get('head_speed_mph'))} mph, impact detected {_v(mt.get('impact'))}.")
    else:
        L.append(f"**Reference analysis:** no swing found ({'; '.join(map(str, a.get('reasons', [])))}).")
    lc = st.get("lifecycle")
    if lc:
        L.append(f"Lifecycle detector: class **{lc['cls']}**" + (f" ({lc['reason']})" if lc["reason"] else "")
                 + f", tempo {_v(lc['tempo'])}.")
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
              f"| sensor x / y / z axis from straight up | {_v(ad['axis_from_up_deg'])}° |"]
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
    ip = mc.get("impact")
    if ip:
        L.append(f"| impact sound: peak, onset, above floor, main frequency | {_v(ip['peak_dbfs'])} dBFS, "
                 f"{_v(ip['onset_t_s'])} s, {_v(ip['above_floor_db'])} dB, {_v(ip['main_freq_hz'])} Hz |")
        L.append(f"| impact sound onset − IMU jolt | {_v(ip['minus_imu_jolt_ms'])} ms |")
    sp = st.get("stop_press")
    if sp:
        L += ["", "| Stop press | value |", "|---|---|",
              f"| button event | {_v(sp.get('button_t_s'))} s |",
              f"| IMU jolt | {_v(sp.get('imu_jolt_t_s'))} s ({_v(sp.get('imu_jolt_g_per_ms'))} g/ms) |",
              f"| mic click onset (above floor) | {_v(sp.get('mic_onset_t_s'))} s ({_v(sp.get('mic_above_floor_db'))} dB) |",
              f"| mic − IMU | {_v(sp.get('mic_minus_imu_ms'))} ms |"]
    if st["slow"]:
        L += ["", "| Slow sensor | n | first | last | min | max |", "|---|---|---|---|---|---|"]
        for nm, s in st["slow"].items():
            L.append(f"| {nm} | {s['n']} | {s['first']} | {s['last']} | {s['min']} | {s['max']} |")
    L += ["", "Events: " + ", ".join(f"{e['event']}{'(' + str(e['arg']) + ')' if e['arg'] else ''} {e['t_s']:.3f}"
                                     for e in st["events"]), ""]
    return "\n".join(L)


def summary_markdown(sts: list[dict]) -> str:
    L = ["## Summary", "",
         "| Rec | s | end | IMU Hz | lost | mic Hz | address \\|ω\\| (bias + noise) | peak \\|ω\\| | peak \\|a\\| | clipped g / a "
         "| tempo | mic floor | impact sound | downswing above floor | impact mic − IMU | click mic − IMU |",
         "|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|"]
    for s in sts:
        sw, ad, mc = s.get("swing", {}), s.get("address", {}), s["mic"]
        cg = sum(v for k_, v in sw.get("clipped", {}).items() if k_.startswith("g")) if sw else None
        ca = sum(v for k_, v in sw.get("clipped", {}).items() if k_.startswith("a")) if sw else None
        a = s.get("analysis", {})
        L.append("| " + " | ".join(_v(v) for v in (
            s.get("rec"), s.get("dur_s"), s.get("end"), s["imu"]["rate_hz"], s["imu"]["lost"], mc.get("rate_hz"),
            ad.get("gyro_rms_dps"), sw.get("peak_rate_dps"), sw.get("peak_acc_g"),
            f"{_v(cg)} / {_v(ca)}", a.get("metrics", {}).get("tempo_ratio") if a.get("found") else "no swing",
            mc.get("floor_dbfs"), (mc.get("impact") or {}).get("peak_dbfs"), mc.get("downswing_above_floor_db"),
            (mc.get("impact") or {}).get("minus_imu_jolt_ms"), (s.get("stop_press") or {}).get("mic_minus_imu_ms"))) + " |")
    L.append("")
    L.append("Units: Hz measured from the clock fits; |ω| in deg/s, |a| in g; mic levels in dBFS (0 = full scale), "
             "differences in dB; timing differences in ms (positive: the mic hears it after the IMU feels it).")
    return "\n".join(L) + "\n"


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("inputs", nargs="+", type=Path, help=".gsx files, folders, or the download ZIP")
    ap.add_argument("--club", default="driver")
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
            st, A = analyse(name, data, a.club)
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
        print(f"{name}: {st['imu']['frames']} IMU frames, {st['mic']['samples']} mic samples, "
              f"swing {'found' if st.get('analysis', {}).get('found') else 'not found'}")
    if sts:
        parts.insert(4, summary_markdown(sts))
    (a.out / "report.md").write_text("\n".join(parts))
    (a.out / "summary.json").write_text(json.dumps(rr._jsonable(sts), indent=2) + "\n")
    print(f"wrote {a.out / 'report.md'}")
    return 0


if __name__ == "__main__":
    sys.exit(main())

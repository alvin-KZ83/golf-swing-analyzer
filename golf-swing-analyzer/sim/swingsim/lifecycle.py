"""Swing lifecycle (G3.2 brief §3; docs/09_g32_review.md §5 step C). StickS3 path.

Two parts, both twinned in C++ (firmware/lib/swing_core/lifecycle.*, checked by
sim/compare_lifecycle.py):

* ``LifecycleCapture`` (online, causal, one sample at a time, as the firmware's imuTask runs it)
  decides only where a window starts and ends. No still address is required:
    - onset: angular speed > onset_dps for onset_s, backtracked to the last sample under
      onset_low_dps (within the pre-roll);
    - downswing: the rate turns against the takeaway direction by more than downswing_dps after
      the club has turned at least min_turn_deg that way. The takeaway direction starts as the
      mean rate over the onset run and then follows the rate slowly (dir_tau_s) while the club
      keeps turning the same way, so the shaft's roll during the backswing does not hide the
      reversal. A reversal after less turn (a forward press) restarts the takeaway direction;
    - finish: after a downswing, quiet (< quiet_dps, |a| within quiet_acc_g of 1 g) for
      finish_s. The window keeps postroll_s after the start of that quiet interval;
    - without a downswing, quiet for pause_max_s ends the window ("stopped": waggles, handling,
      an aborted backswing). A shorter quiet spell is a pause (e.g. at the top) and the window
      goes on;
    - after a downswing without such a rest, follow_max_s after the downswing was seen ends the
      window ("follow"; Experiment step 1, docs/10 §11: the club kept moving after every swing).
      The capture then waits for a quiet moment before it arms again, as after a timeout;
    - timeout_s after the onset ends it ("timeout"). The data are kept; the capture then waits
      for a quiet moment before it arms again, so walking with the club gives one window, not
      one every 8 s;
    - a new onset during the post-roll ends the window there ("split"), so quick repeats are
      not lost;
    - manual windows (``arm_manual``) record a fixed length after the pre-roll ("manual").
* ``analyze_window`` (offline, per window) runs the v0.3 analyser with a relaxed address, then,
  if that finds no swing, with a weak address (a short quiet moment; low confidence). The swing
  direction comes from the fastest sample (``sign_from_peak``), so a forward press does not
  flip it. It adds
  the finish, follow-through, total duration, a class, events with confidence / method /
  reason, metrics with a status, and clipping by phase (record schema 2).

Every threshold here is a proposed starting value (G3.2 §3), not a validated one: tune them on
recorded traces (docs/09 step B). lc-0.2 (docs/10 §11) set ready_dps, follow_max_s and
addr_bias_max_dps from the user's five recorded practice swings (Experiment step 1).
"""
from __future__ import annotations

import math
from dataclasses import dataclass, replace

import numpy as np

from .analysis import AnalysisConfig, analyze
from .imu import ImuRecording

ALG_VERSION = "lc-0.2"
END_REASONS = ("finish", "stopped", "timeout", "split", "manual", "follow")
CLASSES = ("full_swing", "partial_swing", "putt", "aborted", "handling", "timeout", "uncertain",
           "no_motion")


@dataclass
class LifecycleConfig:
    fs: float = 1600.0
    gyro_lsb_per_dps: float = 16.384
    acc_lsb_per_g: float = 2048.0
    # online capture
    ready_dps: float = 30.0          # "Ready" display only; never a gate (lc-0.2: 3 of 5 recorded
                                     # addresses never stayed under 15 deg/s, docs/10 §11)
    ready_acc_g: float = 0.10
    ready_s: float = 0.30
    onset_dps: float = 40.0
    onset_s: float = 0.06
    onset_low_dps: float = 15.0
    dir_tau_s: float = 0.05          # takeaway direction follows the rate this slowly
    downswing_dps: float = 150.0     # rate against the takeaway direction = a downswing
    min_turn_deg: float = 15.0       # ... once the club has turned this far (else: forward press)
    quiet_dps: float = 30.0
    quiet_acc_g: float = 0.15
    finish_s: float = 0.35
    follow_max_s: float = 2.0        # after a downswing: end the window this long after it, if no rest
    pause_max_s: float = 1.2
    preroll_s: float = 1.5
    postroll_s: float = 0.5
    timeout_s: float = 8.0
    # offline: relaxed address for the v0.3 analyser, and the class limits
    addr_dps: float = 12.0
    addr_acc_g: float = 0.12
    addr_min_s: float = 0.25
    weak_addr_s: float = 0.10        # fallback: a quiet moment (quiet_dps, quiet_acc_g) this long
    addr_bias_max_dps: float = 1.0   # an address whose mean rate is larger is moving: zero gyro bias
                                     # (BMI270 offset < 0.5 deg/s in the recordings, docs/10 §11)
    min_backswing_deg: float = 20.0
    min_down_peak_dps: float = 150.0
    full_swing_deg: float = 150.0    # backswing club rotation for a "full" swing
    handling_peak_dps: float = 150.0  # rejected motions slower than this are handling / waggles

    @classmethod
    def for_club(cls, putter: bool, **kw) -> "LifecycleConfig":
        """Putting strokes peak at ~30-100 deg/s: lower every rate threshold."""
        if putter:
            kw = dict(dict(onset_dps=10.0, onset_low_dps=4.0, downswing_dps=10.0, min_turn_deg=2.0, quiet_dps=6.0,
                           quiet_acc_g=0.05, handling_peak_dps=15.0), **kw)
        return cls(**kw)


def _n(fs: float, seconds: float) -> int:
    return max(1, int(round(seconds * fs)))


@dataclass
class Window:
    """A captured window: stream samples [start, end), indices relative to the start."""
    samples: np.ndarray            # (n, 6) int16 counts gx gy gz ax ay az
    k: np.ndarray                  # (n,) sample index relative to the first sample (gaps = jumps)
    k0: int                        # absolute sample index k of the first sample
    onset: int                     # window index of the (backtracked) onset; 0 for manual windows
    finish: int                    # window index where the finish quiet interval starts, -1 if none
    reason: str                    # one of END_REASONS
    peak_dps: float                # peak angular speed after the onset (raw, no bias removal)
    downswing: bool                # a reversal against the takeaway direction was seen

    @property
    def gaps(self) -> list[tuple[int, int]]:
        d = np.diff(self.k)
        return [(int(i + 1), int(d[i] - 1)) for i in np.flatnonzero(d > 1)]


class LifecycleCapture:
    """Online window capture. push(k, s) per sample; take() returns a ready Window or None."""

    IDLE, ACTIVE, POST, COOLDOWN = 0, 1, 2, 3

    def __init__(self, cfg: LifecycleConfig, capacity: int | None = None):
        self.cfg = c = cfg
        fs = c.fs
        self.n_pre, self.n_post = _n(fs, c.preroll_s), _n(fs, c.postroll_s)
        self.n_onset, self.n_fin = _n(fs, c.onset_s), _n(fs, c.finish_s)
        self.n_pause, self.n_timeout = _n(fs, c.pause_max_s), _n(fs, c.timeout_s)
        self.n_follow = _n(fs, c.follow_max_s)
        self.n_ready = _n(fs, c.ready_s)
        self.alpha = 1.0 / (fs * c.dir_tau_s)
        self.cap = max(capacity or 0, self.n_pre + self.n_timeout + self.n_post + 16)
        self.ring = np.zeros((self.cap, 6), np.int16)
        self.ringk = np.zeros(self.cap, np.int64)
        self.ringw = [0.0] * self.cap               # |w| deg/s per sample, for the backtrack
        self.pos = 0                                # samples pushed so far
        self.last_k = -1
        self.ready_run = self.over_run = self.quiet_run = 0
        self.osum = [0.0, 0.0, 0.0]
        self.ready: list[Window] = []
        self.manual_start = self.manual_end = -1
        self._reset(self.IDLE)

    def _reset(self, state):
        self.state = state
        self.onset = -1
        self.d = [0.0, 0.0, 0.0]
        self.turn = 0.0                             # deg turned along d since the (re)start
        self.peak = 0.0
        self.downswing = False
        self.down_at = -1                           # sample position where the downswing was seen
        self.finish = -1
        self.post_end = -1

    @property
    def is_ready(self) -> bool:
        """For the "Ready" display: idle and held still for ready_s."""
        return self.state == self.IDLE and self.manual_end < 0 and self.ready_run >= self.n_ready

    @property
    def recording_manual(self) -> bool:
        return self.manual_end >= 0

    def _emit(self, start: int, end: int, reason: str, onset: int):
        start = max(start, self.pos - self.cap, 0)
        idx = np.arange(start, end) % self.cap
        k_abs = self.ringk[idx]
        self.ready.append(Window(
            samples=self.ring[idx].copy(), k=k_abs - k_abs[0], k0=int(k_abs[0]),
            onset=int(max(onset - start, 0)), finish=int(self.finish - start) if self.finish >= 0 else -1,
            reason=reason, peak_dps=float(self.peak), downswing=bool(self.downswing)))

    def arm_manual(self, seconds: float):
        """Record the next `seconds` (after the pre-roll already in the ring) as one window."""
        n = min(_n(self.cfg.fs, seconds), self.cap - self.n_pre - 16)
        self.manual_start = max(self.pos - self.n_pre, 0)
        self.manual_end = self.pos + n
        self._reset(self.IDLE)

    def take(self) -> Window | None:
        return self.ready.pop(0) if self.ready else None

    def _start_candidate(self, p: int):
        first = p - self.over_run + 1
        lo = max(first - self.n_pre, self.pos - self.cap, 0)
        j = first
        while j > lo and self.ringw[(j - 1) % self.cap] >= self.cfg.onset_low_dps:
            j -= 1
        self._reset(self.ACTIVE)
        self.onset = j
        ox, oy, oz = self.osum
        nrm = math.sqrt(ox * ox + oy * oy + oz * oz)
        self.d = [ox / nrm, oy / nrm, oz / nrm]
        self.turn = nrm / self.cfg.fs               # deg turned during the onset run
        pk = 0.0
        for q in range(first, p + 1):
            pk = max(pk, self.ringw[q % self.cap])
        self.peak = pk

    def push(self, k: int, s) -> bool:
        """Push one sample (counts gx gy gz ax ay az) with its index k. True when a window is ready."""
        c = self.cfg
        gap = self.last_k >= 0 and k - self.last_k > 1
        self.last_k = k
        p = self.pos
        i = p % self.cap
        self.ring[i] = s
        self.ringk[i] = k
        wx, wy, wz = float(s[0]) / c.gyro_lsb_per_dps, float(s[1]) / c.gyro_lsb_per_dps, float(s[2]) / c.gyro_lsb_per_dps
        ax, ay, az = float(s[3]) / c.acc_lsb_per_g, float(s[4]) / c.acc_lsb_per_g, float(s[5]) / c.acc_lsb_per_g
        wn = math.sqrt(wx * wx + wy * wy + wz * wz)
        an = math.sqrt(ax * ax + ay * ay + az * az)
        self.ringw[i] = wn
        self.pos += 1
        if gap:
            self.ready_run = self.quiet_run = self.over_run = 0

        if self.manual_end >= 0:                       # manual recording overrides the capture
            if self.pos >= self.manual_end:
                self.finish = -1
                self.peak = 0.0
                self._emit(self.manual_start, self.pos, "manual", self.manual_start)
                self.manual_start = self.manual_end = -1
                self._reset(self.COOLDOWN)
                self.quiet_run = self.over_run = 0
            return bool(self.ready)

        quiet = wn < c.quiet_dps and abs(an - 1.0) < c.quiet_acc_g
        self.quiet_run = self.quiet_run + 1 if quiet else 0
        rq = wn < c.ready_dps and abs(an - 1.0) < c.ready_acc_g
        self.ready_run = self.ready_run + 1 if rq else 0
        if wn > c.onset_dps:
            if self.over_run == 0:
                self.osum = [wx, wy, wz]
            else:
                self.osum = [self.osum[0] + wx, self.osum[1] + wy, self.osum[2] + wz]
            self.over_run += 1
        else:
            self.over_run = 0

        st = self.state
        if st == self.COOLDOWN:
            if self.quiet_run >= self.n_fin:
                self._reset(self.IDLE)
        elif st == self.IDLE:
            if self.over_run >= self.n_onset:
                self._start_candidate(p)
        elif st == self.ACTIVE:
            if wn > self.peak:
                self.peak = wn
            d = self.d
            dot = wx * d[0] + wy * d[1] + wz * d[2]
            if not self.downswing:
                if dot < -c.downswing_dps:
                    if self.turn >= c.min_turn_deg:
                        self.downswing = True
                        self.down_at = p
                    else:                               # forward press: restart the direction
                        self.d = [wx / wn, wy / wn, wz / wn]
                        self.turn = 0.0
                elif dot > 0.0:
                    self.turn += dot / c.fs
                    if wn > c.onset_dps:
                        a = self.alpha / wn
                        dx, dy, dz = d[0] + a * wx, d[1] + a * wy, d[2] + a * wz
                        nrm = math.sqrt(dx * dx + dy * dy + dz * dz)
                        self.d = [dx / nrm, dy / nrm, dz / nrm]
            if self.downswing and self.quiet_run >= self.n_fin:
                self.finish = p - self.quiet_run + 1
                self.post_end = self.finish + self.n_post
                self.state = self.POST
                if self.pos >= self.post_end:
                    self._emit(self.onset - self.n_pre, self.pos, "finish", self.onset)
                    self._reset(self.IDLE)
            elif self.downswing and p - self.down_at >= self.n_follow:
                self._emit(self.onset - self.n_pre, self.pos, "follow", self.onset)
                self._reset(self.COOLDOWN)
            elif not self.downswing and self.quiet_run >= self.n_pause:
                self._emit(self.onset - self.n_pre, self.pos, "stopped", self.onset)
                self._reset(self.IDLE)
            elif p - self.onset >= self.n_timeout:
                self._emit(self.onset - self.n_pre, self.pos, "timeout", self.onset)
                self._reset(self.COOLDOWN)
        elif st == self.POST:
            if self.over_run >= self.n_onset:
                # a new motion during the post-roll: end this window where it began
                self._emit(self.onset - self.n_pre, p - self.over_run + 1, "split", self.onset)
                self._start_candidate(p)
            elif self.pos >= self.post_end:
                self._emit(self.onset - self.n_pre, self.pos, "finish", self.onset)
                self._reset(self.IDLE)
        return bool(self.ready)


def capture_stream(rec: ImuRecording, cfg: LifecycleConfig, manual: dict[int, float] | None = None,
                   capacity: int | None = None) -> list[Window]:
    """Run the online capture over a whole recording. manual: {sample position: seconds} arms."""
    cap = LifecycleCapture(cfg, capacity)
    s = np.column_stack([rec.gyro, rec.acc]).astype(np.int64)
    k = rec.k.astype(np.int64)
    arms = manual or {}
    out = []
    for i in range(len(s)):
        if i in arms:
            cap.arm_manual(arms[i])
        cap.push(int(k[i]), s[i].tolist())
        while (wdw := cap.take()) is not None:
            out.append(wdw)
    return out


# --------------------------------------------------------------------------- offline
def window_recording(win: Window, base: ImuRecording) -> ImuRecording:
    """The window as an ImuRecording (same sensor setup and mount as `base`)."""
    return replace(base, k=win.k.astype(float), gyro=win.samples[:, :3].astype(float),
                   acc=win.samples[:, 3:].astype(float), gaps=win.gaps, t0_truth=0.0, fs_true=base.fs,
                   meta=dict(base.meta))


def _first_run(mask: np.ndarray, start: int, min_len: int) -> int:
    """First index >= start that begins a run of at least min_len True samples, else -1."""
    run = 0
    for i in range(max(start, 0), len(mask)):
        run = run + 1 if mask[i] else 0
        if run >= min_len:
            return i - min_len + 1
    return -1


def _offline_onset(wn: np.ndarray, cfg: LifecycleConfig, n_onset: int) -> int:
    first = _first_run(wn > cfg.onset_dps, 0, n_onset)
    if first < 0:
        return -1
    j = first
    while j > 0 and wn[j - 1] >= cfg.onset_low_dps:
        j -= 1
    return j


def analyze_window(rec: ImuRecording, win: Window, acfg: AnalysisConfig, cfg: LifecycleConfig) -> dict:
    """Classify a window and estimate its events and metrics (swing record schema 2).

    rec: the window as a recording (window_recording). acfg: the club's v0.3 analysis settings.
    Times are seconds from the window's first sample.
    """
    fs = rec.fs
    t = rec.t
    n = len(t)
    putt = acfg.mode == "putt"
    w_dps = rec.gyro / rec.gyro_lsb_per_dps
    a_g = rec.acc / rec.acc_lsb_per_g
    wn = np.linalg.norm(w_dps, axis=1)
    quiet = (wn < cfg.quiet_dps) & (np.abs(np.linalg.norm(a_g, axis=1) - 1.0) < cfg.quiet_acc_g)
    n_fin = _n(fs, cfg.finish_s)
    onset = win.onset if win.reason != "manual" else _offline_onset(wn, cfg, _n(fs, cfg.onset_s))

    relaxed = replace(acfg, still_gyro_dps=cfg.addr_dps, still_acc_dev_g=cfg.addr_acc_g,
                      still_min_s=cfg.addr_min_s, sign_from_peak=True, max_bias_dps=cfg.addr_bias_max_dps)
    if not putt:
        relaxed = replace(relaxed, min_backswing_deg=cfg.min_backswing_deg,
                          min_down_peak_dps=cfg.min_down_peak_dps)
    weak = replace(relaxed, still_gyro_dps=cfg.quiet_dps, still_acc_dev_g=cfg.quiet_acc_g,
                   still_win_s=cfg.weak_addr_s / 2, still_min_s=cfg.weak_addr_s)
    main, weak_addr, rejects = None, False, []
    if onset >= 0:
        for pass_cfg, is_weak in ((relaxed, False), (weak, True)):
            # one motion from the capture's onset (a pause at the top stays in it); manual
            # windows: every motion, the largest swing wins
            res = analyze(rec, pass_cfg, onset_index=None if win.reason == "manual" else onset)
            ok = [r for r in res if r.ok]
            if ok:
                if win.reason == "manual":
                    main = max(ok, key=lambda r: r.metrics["backswing_deg"])
                else:
                    main = ok[0]
                weak_addr = is_weak
                break
            if not rejects:
                rejects = [r.reason for r in res]
    reason_txt = "; ".join(rejects) if rejects else "no still moment before the motion"

    ev = {}

    def event(name, tv, conf, method, reason=None):
        ev[name] = dict(t=None if tv is None else round(float(tv), 5), conf=conf if tv is not None else None,
                        method=method, reason=reason if tv is None else None)

    hi_conf = "low" if weak_addr else "high"
    t_end_down = None
    endpoint = None
    if main is not None:
        e = main.events
        event("onset", e["t_start"], hi_conf, "takeaway fit (v0.3)")
        event("top", e["t_top"], hi_conf, "downswing fit (v0.3)")
        event("passage", e["t_return"], hi_conf, "back through the address angle (v0.3)")
        if main.metrics["impact"]:
            event("contact", e["t_impact"], "low" if weak_addr else "medium",
                  "shock: accel jump or gyro drop (unvalidated)")
            endpoint = "contact"
        else:
            event("contact", None, None, "shock", "no shock found (not proof of no contact)")
            endpoint = "passage"
        t_end_down = e["t_impact"]
        i_from = int(np.searchsorted(t, t_end_down))
    else:
        if onset >= 0:
            event("onset", t[onset], "medium", "rate over threshold, backtracked")
        else:
            event("onset", None, None, "rate over threshold", "no motion in the window")
        for name in ("top", "passage", "contact"):
            event(name, None, None, "v0.3", "no swing found: " + reason_txt if onset >= 0 else "no motion")
        i_from = onset + int(np.argmax(wn[onset:])) if onset >= 0 else n
    fi = _first_run(quiet, i_from, n_fin) if i_from < n else -1
    if fi >= 0:
        event("finish", t[fi], "medium",
              f"under {cfg.quiet_dps:g} deg/s and within {cfg.quiet_acc_g:g} g of 1 g for {cfg.finish_s:g} s")
    else:
        why = {"timeout": "timeout before the club came to rest",
               "split": "the next motion began before a rest",
               "manual": "no rest before the end of the recording",
               "follow": f"no rest within {cfg.follow_max_s:g} s of the downswing"}.get(win.reason, "no rest before the window end")
        event("finish", None, None, "quiet interval", why if onset >= 0 else "no motion")

    seg_end = fi if fi >= 0 else n
    peak = float(wn[onset:seg_end].max()) if 0 <= onset < seg_end else 0.0
    # class
    if main is not None:
        mm = main.metrics
        cls = "putt" if putt else ("full_swing" if mm["backswing_deg"] >= cfg.full_swing_deg else "partial_swing")
        good = (not weak_addr and main.quality["still_s"] >= 0.4 and main.quality["gyro_unrecovered_ms"] == 0
                and not main.quality["gaps"] and fi >= 0)
        cls_conf, cls_reason = ("high" if good else "low" if weak_addr else "medium"), None
    elif onset < 0:
        cls, cls_conf, cls_reason = "no_motion", "high", "no motion in the window"
    elif win.reason == "timeout":
        cls, cls_conf, cls_reason = "timeout", "medium", f"no finish within {cfg.timeout_s:g} s"
    elif peak < cfg.handling_peak_dps or (rejects and all(r.startswith("backswing") for r in rejects)):
        # slow, or too small a turn: waggles, handling the club
        cls, cls_conf, cls_reason = "handling", "medium", f"peak {peak:.0f} deg/s; " + reason_txt
    elif rejects and all(r.startswith(("never returned", "downswing peak")) for r in rejects):
        # a real turn back, but no proper downswing through the address
        cls, cls_conf, cls_reason = "aborted", "medium", reason_txt
    else:
        cls, cls_conf, cls_reason = "uncertain", "low", reason_txt

    # metrics with a status
    def metric(v, unit, status, **extra):
        d = dict(v=None if v is None else round(float(v), 4), unit=unit,
                 status=status if v is not None else "unavailable")
        d.update({k: x for k, x in extra.items() if x is not None})
        return d

    m = {}
    mm = main.metrics if main is not None else {}
    m["backswing_s"] = metric(mm.get("backswing_s"), "s", "measured")
    m["downswing_s"] = metric(mm.get("downswing_s"), "s", "measured", endpoint=endpoint)
    m["tempo_ratio"] = metric(mm.get("tempo_ratio"), "", "derived", endpoint=endpoint)
    t_on, t_fin = ev["onset"]["t"], ev["finish"]["t"]
    ft = t_fin - t_end_down if (t_fin is not None and t_end_down is not None) else None
    m["follow_through_s"] = metric(ft, "s", "measured", endpoint=endpoint)
    m["total_s"] = metric(t_fin - t_on if (t_fin is not None and t_on is not None) else None, "s", "measured")
    m["backswing_deg"] = metric(mm.get("backswing_deg"), "deg", "estimated")
    m["speed_mph"] = metric(mm.get("head_speed_mph"), "mph", "estimated", method="rate x lever [A]")
    m["face_deg"] = metric(mm.get("face_angle_open_deg"), "deg", "experimental", method="relative to address")
    g_lim = rec.gyro_range_dps * rec.gyro_lsb_per_dps
    a_lim = rec.acc_range_g * rec.acc_lsb_per_g
    if 0 <= onset < seg_end:
        g = np.abs(rec.gyro[onset:seg_end])
        m["peak_rate_dps"] = metric(peak, "deg/s", "measured")
        m["peak_rate_axes_dps"] = dict(v=[round(float(x), 1) for x in g.max(axis=0) / rec.gyro_lsb_per_dps],
                                       unit="deg/s", status="measured",
                                       clipped=[bool(x) for x in (g >= 0.999 * g_lim).any(axis=0)])
    else:
        m["peak_rate_dps"] = metric(None, "deg/s", "unavailable")
        m["peak_rate_axes_dps"] = dict(v=None, unit="deg/s", status="unavailable", clipped=None)

    # clipping by phase: ms per axis (gyro x y z, accel x y z)
    o = max(onset, 0)
    if main is not None:
        i_top = int(np.searchsorted(t, main.events["t_top"]))
        bounds = [("address", 0, o), ("backswing", o, i_top), ("downswing", i_top, i_from),
                  ("follow_through", i_from, seg_end)]
    else:
        bounds = [("before", 0, o), ("motion", o, seg_end)]
    bounds.append(("finish", seg_end, n))
    clip = {}
    for name, a0, a1 in bounds:
        a0, a1 = min(max(0, a0), n), min(max(a0, a1), n)
        cg = np.abs(rec.gyro[a0:a1]) >= 0.999 * g_lim
        ca = np.abs(rec.acc[a0:a1]) >= 0.999 * a_lim
        clip[name] = [round(float(x) / fs * 1000, 1) for x in np.concatenate([cg.sum(axis=0), ca.sum(axis=0)])]
    gaps = win.gaps
    out = dict(schema=2, alg=ALG_VERSION, cls=cls, cls_conf=cls_conf, cls_reason=cls_reason,
               end=win.reason, k0=int(win.k0), n=int(n), address="weak" if weak_addr else ("still" if main else None),
               events=ev, metrics=m, clip=clip, loss=dict(gaps=len(gaps), lost=int(sum(x[1] for x in gaps))))
    if main is not None:
        out["v03"] = dict(events=main.events, metrics=main.metrics,
                          quality={k: v for k, v in main.quality.items() if k != "bias_dps"},
                          frame=main.frame)   # for analysis.club_trace (3D view)
    return out

"""Synthetic stream edits for the lifecycle tests (sim/tests/test_lifecycle.py) and the C++
equivalence check (sim/compare_lifecycle.py): a pause at the top, a forward press, quick
repeats, a long motion, and (lc-0.2, after the user's recorded swings, docs/10 §11) a club that
keeps moving after the swing and an address that creeps. The simulator has no such motions of its own (it ignores
Swing.hitch_at_top_s), so they are spliced into simulated recordings.
"""
from __future__ import annotations

import numpy as np

from .imu import ImuRecording


def with_samples(rec: ImuRecording, gyro, acc, k0=None) -> ImuRecording:
    k0 = rec.k[0] if k0 is None else k0
    return type(rec)(**{**rec.__dict__, "gyro": gyro, "acc": acc, "k": k0 + np.arange(len(gyro), dtype=float)})


def cut(rec: ImuRecording, a: int, b: int) -> ImuRecording:
    return type(rec)(**{**rec.__dict__, "gyro": rec.gyro[a:b], "acc": rec.acc[a:b], "k": rec.k[a:b]})


def splice(rec: ImuRecording, at: int, gyro_dps, acc_counts, rng) -> ImuRecording:
    """Insert a block of samples before index `at` (gyro in deg/s, plus 0.8 deg/s noise)."""
    assert not rec.gaps
    g = np.round(gyro_dps * rec.gyro_lsb_per_dps + rng.normal(0, 0.8 * rec.gyro_lsb_per_dps, gyro_dps.shape))
    a = np.round(acc_counts + rng.normal(0, 3.0, acc_counts.shape))
    return with_samples(rec, np.vstack([rec.gyro[:at], g, rec.gyro[at:]]), np.vstack([rec.acc[:at], a, rec.acc[at:]]))


def concat(*recs: ImuRecording) -> ImuRecording:
    return with_samples(recs[0], np.vstack([r.gyro for r in recs]), np.vstack([r.acc for r in recs]))


def fw_index(rec: ImuRecording, t_truth: float) -> int:
    """Sample index of a truth time."""
    t_fw = (t_truth - rec.t0_truth) * rec.fs_true / rec.fs
    return int(np.searchsorted(rec.t, t_fw))


def top_pause(truth, rec: ImuRecording, seconds: float, rng) -> ImuRecording:
    """Hold the club still at the top for `seconds`."""
    i = fw_index(rec, truth.events["t_top"])
    wn = np.linalg.norm(rec.gyro[i - 50:i + 50], axis=1)
    i = i - 50 + int(np.argmin(wn))                    # the slowest sample at the top
    n = int(seconds * rec.fs)
    return splice(rec, i, np.zeros((n, 3)), np.repeat(rec.acc[i:i + 1], n, axis=0), rng)


def forward_press(truth, rec: ImuRecording, rng, peak_dps=60.0, period_s=0.5) -> ImuRecording:
    """A small turn toward the target and back (~10 deg), straight into the takeaway."""
    i = fw_index(rec, truth.events["t_start"])
    j = i + int(0.15 * rec.fs)
    u = (rec.gyro[j] - rec.gyro[i - 200:i].mean(axis=0)) / rec.gyro_lsb_per_dps
    u /= np.linalg.norm(u)                             # the takeaway's rotation direction
    tt = np.arange(int(period_s * rec.fs)) / rec.fs
    w = -peak_dps * np.sin(2 * np.pi * tt / period_s)[:, None] * u
    return splice(rec, i, w, np.repeat(rec.acc[i - 1:i], len(tt), axis=0), rng)


def steady_turning(rec: ImuRecording, seconds: float, rng, amp_dps=100.0, period_s=1.0) -> ImuRecording:
    """2 s of rec's address, then `seconds` of back-and-forth turning that never rests."""
    still = cut(rec, 0, int(2 * rec.fs))
    tt = np.arange(int(seconds * rec.fs)) / rec.fs
    w = amp_dps * np.sin(2 * np.pi * tt / period_s)[:, None] * np.array([0.0, 0.0, 1.0])
    return splice(still, len(still.gyro), w, np.repeat(still.acc[-1:], len(tt), axis=0), rng)


def keep_moving(rec: ImuRecording, at: int, seconds: float, rng, amp_dps=100.0, period_s=1.0) -> ImuRecording:
    """rec up to sample `at`, then `seconds` of back-and-forth turning that never rests (the
    club kept moving after every recorded swing)."""
    head = cut(rec, 0, at)
    tt = np.arange(int(seconds * rec.fs)) / rec.fs
    w = amp_dps * np.sin(2 * np.pi * tt / period_s)[:, None] * np.array([0.0, 0.0, 1.0])
    return splice(head, at, w, np.repeat(head.acc[-1:], len(tt), axis=0), rng)


def address_creep(truth, rec: ImuRecording, rng, dps=(0.0, 4.8, 6.4), seconds=0.5) -> ImuRecording:
    """A slow drift (8 deg/s) for `seconds` just before the takeaway: 3 of the 5 recorded
    addresses crept at 10-20 deg/s. 8 deg/s stays under the relaxed address limit (12 deg/s),
    so the drift is inside the analysis's address window."""
    i = fw_index(rec, truth.events["t_start"])
    w = np.tile(np.asarray(dps, float), (int(seconds * rec.fs), 1))
    return splice(rec, i, w, np.repeat(rec.acc[i - 1:i], len(w), axis=0), rng)

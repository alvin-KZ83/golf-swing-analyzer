"""Reader for the Experiment step 1 recordings (docs/10_experiment.md).

The StickS3 firmware in Experiment mode (env ``sticks3``; until 2026-12-04 env ``sticks3_exp``)
records every sensor it has into one ``.gsx`` file per swing; the format is defined in ``firmware/src/exp/exp_format.h``:

    "GSX1", then sections: tag (4 ASCII bytes) | u32 length (LE) | payload
    META  JSON: sensor settings, scale factors, counts, names of the codes below
    IMUS  int16 x 6 per BMI270 frame, raw counts, order gx gy gz ax ay az
    IMUK  gap records (where the FIFO sample index jumps)
    POLL  one record per FIFO read: when, and the last frame's sample index (the IMU clock)
    MICS  int16 mono PCM
    MICT  one record per microphone block: when, and samples so far (the mic clock)
    SLOW  temperatures, battery, USB voltage, charging
    EVNT  buttons, countdown lights, start and stop

Times in the file are esp_timer microseconds since boot. ``Recording`` turns them into seconds
from the button press (t0). ``parse_transfer`` decodes the text of ``exp get <id>`` (the USB
download: exp_begin / d <base64> / exp_end with CRC-32).
"""
from __future__ import annotations

import base64
import json
import re
import struct
import zlib
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np

MAGIC = b"GSX1"
GAP = np.dtype([("index", "<i4"), ("k", "<i4"), ("lost", "<i4"), ("pad", "<i4")])
POLL = np.dtype([("t_us", "<i8"), ("k_end", "<i4"), ("fifo_bytes", "<u2"), ("frames", "<u2")])
MIC_CHUNK = np.dtype([("t_us", "<i8"), ("n_end", "<u4"), ("flags", "<u4")])
SLOW = np.dtype([("t_us", "<i8"), ("kind", "<u4"), ("value", "<f4")])
EVENT = np.dtype([("t_us", "<i8"), ("code", "<u4"), ("arg", "<i4")])
_RECORDS = {"IMUK": GAP, "POLL": POLL, "MICT": MIC_CHUNK, "SLOW": SLOW, "EVNT": EVENT}

# Fallbacks if META lacks the names (the firmware always writes them).
SLOW_NAMES = {1: "imu_temp_c", 2: "chip_temp_c", 3: "battery_mv", 4: "vbus_mv", 5: "charging", 6: "battery_pct"}
EVENT_NAMES = {1: "start", 2: "red_on", 3: "light_off", 4: "green_on", 5: "stop", 6: "timeout",
               10: "btn_a_down", 11: "btn_a_up", 12: "btn_b_down", 13: "btn_b_up", 20: "mic_lost",
               21: "imu_gap"}


@dataclass
class ClockFit:
    """t_us(i) ~= t_us0 + period_us * i for a sample index i. Fitted to the lower edge of the
    stamps: a stamp is taken after its sample (the FIFO or I2S read), never before."""
    t_us0: float
    period_us: float
    n: int
    late_us_median: float  # how far the stamps sit above the fitted line
    late_us_max: float

    @property
    def rate_hz(self) -> float:
        return 1e6 / self.period_us if self.period_us else float("nan")

    def time_us(self, i) -> np.ndarray:
        return self.t_us0 + self.period_us * np.asarray(i, dtype=float)


def fit_clock(index, t_us, edge_quantile: float = 0.02) -> ClockFit | None:
    """Least-squares slope, then the intercept moved down to the lower edge of the stamps."""
    i = np.asarray(index, dtype=float)
    t = np.asarray(t_us, dtype=float)
    if len(i) < 2 or np.ptp(i) == 0:
        return None
    b, a = np.polyfit(i, t, 1)
    r = t - (a + b * i)
    edge = float(np.quantile(r, edge_quantile))
    late = r - edge
    return ClockFit(a + edge, float(b), len(i), float(np.median(late)), float(late.max()))


@dataclass
class Recording:
    meta: dict
    imu: np.ndarray          # (n, 6) int16 raw counts: gx gy gz ax ay az (sensor axes)
    gaps: np.ndarray         # GAP records
    polls: np.ndarray        # POLL records
    mic: np.ndarray          # int16 PCM
    mic_blocks: np.ndarray   # MIC_CHUNK records
    slow: np.ndarray         # SLOW records
    events: np.ndarray       # EVENT records
    extra: dict = field(default_factory=dict)  # sections this reader does not know

    # ---- scale
    @property
    def imu_meta(self) -> dict:
        return self.meta.get("imu", {})

    @property
    def gyro_dps(self) -> np.ndarray:
        return self.imu[:, 0:3] / float(self.imu_meta.get("lsb_per_dps", 16.384))

    @property
    def accel_g(self) -> np.ndarray:
        return self.imu[:, 3:6] / float(self.imu_meta.get("lsb_per_g", 2048.0))

    @property
    def mic_rate_hz(self) -> float:
        return float(self.meta.get("mic", {}).get("rate_hz", 16000))

    # ---- time
    @property
    def t0_us(self) -> float:
        """The button press that started the recording."""
        if "t0_us" in self.meta:
            return float(self.meta["t0_us"])
        start = self.events[self.events["code"] == 1]
        if len(start):
            return float(start["t_us"][0])
        if len(self.polls):
            return float(self.polls["t_us"][0])
        return 0.0

    def frame_k(self) -> np.ndarray:
        """The BMI270 sample index of every IMUS frame (counts the frames lost in gaps)."""
        n = len(self.imu)
        k = np.arange(n, dtype=np.int64)
        if not len(self.gaps):
            return k
        off = np.zeros(n, dtype=np.int64)
        for g in self.gaps:
            off[int(g["index"]):] = int(g["k"]) - int(g["index"])
        return k + off

    def imu_clock(self) -> ClockFit | None:
        p = self.polls[self.polls["frames"] > 0] if len(self.polls) else self.polls
        return fit_clock(p["k_end"], p["t_us"]) if len(p) >= 2 else None

    def imu_time_s(self) -> np.ndarray:
        """Seconds from t0 for every IMU frame (clock fit on POLL; the nominal ODR if too few)."""
        k = self.frame_k()
        c = self.imu_clock()
        if c is None:
            odr = float(self.imu_meta.get("odr_hz", 1600))
            return (k - (k[0] if len(k) else 0)) / odr
        return (c.time_us(k) - self.t0_us) / 1e6

    def mic_clock(self) -> ClockFit | None:
        b = self.mic_blocks
        # n_end counts samples up to the end of the block: the stamp belongs to sample n_end - 1
        return fit_clock(b["n_end"].astype(float) - 1, b["t_us"]) if len(b) >= 2 else None

    def mic_time_s(self) -> np.ndarray:
        n = np.arange(len(self.mic), dtype=float)
        c = self.mic_clock()
        if c is None:
            return n / self.mic_rate_hz
        return (c.time_us(n) - self.t0_us) / 1e6

    # ---- slow sensors and events
    def _names(self, section: str, key: str, fallback: dict) -> dict:
        m = self.meta.get(section, {}).get(key)
        return {int(c): n for c, n in m.items()} if isinstance(m, dict) else dict(fallback)

    def slow_names(self) -> dict:
        return self._names("slow", "kinds", SLOW_NAMES)

    def event_names(self) -> dict:
        return self._names("events", "codes", EVENT_NAMES)

    def slow_series(self, name: str) -> tuple[np.ndarray, np.ndarray]:
        """(seconds from t0, values) of one slow sensor, e.g. "imu_temp_c" or "battery_mv"."""
        codes = [c for c, n in self.slow_names().items() if n == name]
        s = self.slow[np.isin(self.slow["kind"], codes)] if codes else self.slow[:0]
        return (s["t_us"] - self.t0_us) / 1e6, s["value"].astype(float)

    def event_list(self) -> list[tuple[float, str, int]]:
        names = self.event_names()
        return [((float(e["t_us"]) - self.t0_us) / 1e6, names.get(int(e["code"]), f"code{int(e['code'])}"),
                 int(e["arg"])) for e in self.events]

    def event_time_s(self, name: str) -> float | None:
        for t, n, _ in self.event_list():
            if n == name:
                return t
        return None


def sections(data: bytes) -> list[tuple[str, bytes]]:
    if data[:4] != MAGIC:
        raise ValueError("not a .gsx file (magic)")
    out, pos = [], 4
    while pos < len(data):
        if pos + 8 > len(data):
            raise ValueError(f"truncated section header at byte {pos}")
        tag = data[pos:pos + 4].decode("ascii", "replace")
        (n,) = struct.unpack_from("<I", data, pos + 4)
        pos += 8
        if pos + n > len(data):
            raise ValueError(f"section {tag} truncated: {n} bytes declared, {len(data) - pos} left")
        out.append((tag, data[pos:pos + n]))
        pos += n
    return out


def read(src) -> Recording:
    """A .gsx file from a path or bytes."""
    data = src if isinstance(src, (bytes, bytearray, memoryview)) else Path(src).read_bytes()
    data = bytes(data)
    found: dict = {}
    extra: dict = {}
    for tag, payload in sections(data):
        if tag == "META":
            found[tag] = json.loads(payload.decode("utf-8"))
        elif tag in ("IMUS", "MICS"):
            if len(payload) % 2:
                raise ValueError(f"{tag}: odd length {len(payload)}")
            found[tag] = np.frombuffer(payload, dtype="<i2").copy()
        elif tag in _RECORDS:
            dt = _RECORDS[tag]
            if len(payload) % dt.itemsize:
                raise ValueError(f"{tag}: {len(payload)} bytes is not a whole number of records")
            found[tag] = np.frombuffer(payload, dtype=dt).copy()
        else:
            extra[tag] = payload
    imu = found.get("IMUS", np.zeros(0, dtype="<i2"))
    if len(imu) % 6:
        raise ValueError(f"IMUS: {len(imu)} values is not a whole number of frames")
    return Recording(
        meta=found.get("META", {}),
        imu=imu.reshape(-1, 6),
        gaps=found.get("IMUK", np.zeros(0, GAP)),
        polls=found.get("POLL", np.zeros(0, POLL)),
        mic=found.get("MICS", np.zeros(0, dtype="<i2")),
        mic_blocks=found.get("MICT", np.zeros(0, MIC_CHUNK)),
        slow=found.get("SLOW", np.zeros(0, SLOW)),
        events=found.get("EVNT", np.zeros(0, EVENT)),
        extra=extra,
    )


@dataclass
class Transfer:
    id: int
    name: str
    data: bytes
    crc32: int


_BEGIN = re.compile(r"^exp_begin (\{.*\})\s*$")
_END = re.compile(r"^exp_end (\{.*\})\s*$")


def parse_transfer(text: str) -> list[Transfer]:
    """Files sent by ``exp get <id>``. Other lines (logs, JSON replies) are ignored. Raises
    ValueError if a file is incomplete or its length, line count or CRC-32 does not match."""
    out: list[Transfer] = []
    cur = None
    for line in text.splitlines():
        line = line.rstrip("\r")
        m = _BEGIN.match(line)
        if m:
            if cur is not None:
                raise ValueError(f"file {cur['name']}: no exp_end before the next exp_begin")
            h = json.loads(m.group(1))
            cur = {"id": int(h["id"]), "name": str(h["name"]), "bytes": int(h["bytes"]), "parts": [], "lines": 0}
            continue
        if cur is None:
            continue
        if line.startswith("d "):
            cur["parts"].append(base64.b64decode(line[2:].strip(), validate=True))
            cur["lines"] += 1
            continue
        m = _END.match(line)
        if m:
            e = json.loads(m.group(1))
            data = b"".join(cur["parts"])
            crc = zlib.crc32(data) & 0xFFFFFFFF
            if int(e["id"]) != cur["id"]:
                raise ValueError(f"file {cur['name']}: exp_end for id {e['id']}")
            if len(data) != cur["bytes"] or int(e["bytes"]) != cur["bytes"]:
                raise ValueError(f"file {cur['name']}: {len(data)} bytes received, {cur['bytes']} sent")
            if int(e["lines"]) != cur["lines"]:
                raise ValueError(f"file {cur['name']}: {cur['lines']} lines received, {e['lines']} sent")
            if f"{crc:08x}" != str(e["crc32"]).lower():
                raise ValueError(f"file {cur['name']}: CRC {crc:08x}, expected {e['crc32']}")
            out.append(Transfer(cur["id"], cur["name"], data, crc))
            cur = None
    if cur is not None:
        raise ValueError(f"file {cur['name']}: transfer incomplete (no exp_end)")
    return out


def write(meta: dict, imu=None, gaps=None, polls=None, mic=None, mic_blocks=None, slow=None, events=None,
          extra: dict | None = None) -> bytes:
    """A .gsx file in the firmware's section order (for synthetic recordings in tests and
    studies; the stick writes its own with firmware/src/exp/exp_format.h)."""
    def sec(tag: str, payload: bytes) -> bytes:
        return tag.encode("ascii") + struct.pack("<I", len(payload)) + payload

    def rec(arr, dt) -> bytes:
        return np.asarray(arr, dtype=dt).tobytes() if arr is not None else b""

    out = [MAGIC, sec("META", json.dumps(meta, separators=(",", ":")).encode("utf-8"))]
    out.append(sec("IMUS", np.asarray(imu if imu is not None else np.zeros((0, 6)), dtype="<i2").tobytes()))
    out.append(sec("IMUK", rec(gaps, GAP)))
    out.append(sec("POLL", rec(polls, POLL)))
    out.append(sec("MICS", np.asarray(mic if mic is not None else [], dtype="<i2").tobytes()))
    out.append(sec("MICT", rec(mic_blocks, MIC_CHUNK)))
    out.append(sec("SLOW", rec(slow, SLOW)))
    out.append(sec("EVNT", rec(events, EVENT)))
    for tag, payload in (extra or {}).items():
        out.append(sec(tag, payload))
    return b"".join(out)

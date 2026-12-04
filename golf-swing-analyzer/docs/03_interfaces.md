# Interfaces — device ↔ web app (protocol v1)

Decision (2026-11-28): the user's phone is **Android**, so the link is
**Bluetooth LE + Web Bluetooth** in Chrome for Android (design §7.3,
option B). Why:
* ~2–3× the battery life of Wi-Fi access-point mode (§3.5).
* The phone keeps its mobile internet.
* No app store needed.

Web Bluetooth needs a secure context: the page is served over HTTPS (or
`http://localhost` during development) and can be installed as a PWA so it
works offline at the range.

**StickS3 lifecycle (2026-12-03, [09 §5](09_g32_review.md) steps A–D).** The StickS3 build
captures with the lifecycle detector (no still address needed) and adds: schema-2 swing
records (§5.1), `reject` messages for motions that were not swings, manual recording (`rec`),
and a raw export of the last rejected motion. `proto` stays 1: these are new message types and
fields only, and every schema-1 field is kept. The `p3` build is unchanged (schema 1, no
`reject`).

**3D view (2026-12-03, [09 §5](09_g32_review.md) step F).** After each swing record the StickS3
also sends the club's orientation trace (`trace`, §5.2), which the app draws as "Swing in 3D".
`hello` gains `rst` (why the stick last restarted). Still `proto` 1.

## 1. GATT layout

| Item | UUID | Properties |
|------|------|------------|
| Service "GolfSense" | `b1f50001-8d5e-4c2a-9f6b-3a7c2e9d4f10` | |
| TX (device → app) | `b1f50002-8d5e-4c2a-9f6b-3a7c2e9d4f10` | notify |
| RX (app → device) | `b1f50003-8d5e-4c2a-9f6b-3a7c2e9d4f10` | write (with response) |

Advertised name: `GolfSense-XXXX` (last 2 bytes of the BT MAC address).

## 2. Framing (TX notifications)

A message can be longer than one notification. The ATT payload is MTU − 3,
which is only 20 bytes if no larger MTU is negotiated. So every notification
carries a 4-byte header:

| Byte | Field |
|------|-------|
| 0 | message id (u8, increments per message, wraps) |
| 1 | payload type: 1 = UTF-8 JSON, 2 = binary |
| 2–3 | chunk index (u16 little-endian); bit 15 set = last chunk |
| 4… | payload bytes (up to MTU − 7) |

The app reassembles chunks by message id. If the chunk sequence has a gap,
the message is dropped. Metrics are re-sent on request (`sync`).

## 3. Device → app messages (JSON, field `t`)

| `t` | When | Content |
|-----|------|---------|
| `hello` | On connect | `fw`, `proto`, `imu`, `odr`, `name`, `mount`; [StickS3] `rst`: why the chip last started (`power_on`, `software`, `panic`, `int_wdt`, `task_wdt`, `wdt`, `deep_sleep`, `brownout`, `other`) |
| `status` | On change / request | `state` (`idle`/`address`/`swing`/`calib`; StickS3: `idle`/`ready`/`swing`/`rec`/`cooldown`/`calib`, §6), `club`, `mode`, `hand`, `batt` (%), `odr_meas` (Hz), `mount_cal` (bool for the current club), `n_swings` (this session), `skipped` (FIFO frames lost), `last_id`, `lever` (speed-model lever in use, m); [Part 2] `fb` (`every`/`learning`/`self`), `zone` (`auto`/`fixed`), `tw`, `fw` (current zone half-widths of this club); [P0, StickS3 only] `i2c_err` (failed IMU reads and writes), `junk` (FIFO bytes stepped over to resync: lost samples that leave no gap), `fifo_hwm` (highest FIFO fill, bytes), `poll_max_ms` (longest gap between FIFO polls), `win_drop` (swing windows dropped while the analysis was busy), `cfg_ok` (register readback matches), `imu_init` (INTERNAL_STATUS bits 3–0), `bench` (a bench run is active). Counters run since boot; `fifo_hwm` and `poll_max_ms` since boot or the last bench run |
| `swing` | After each detected swing | Swing record: schema 1 (§5), StickS3 schema 2 (§5.1) |
| `trace` | [StickS3] Right after each `swing` (schema 2), same `id` | The club's orientation from the address to the end of the window, for the 3D view (§5.2). Not stored on the device, so synced history has none |
| `reject` | [StickS3] After each captured motion that was not a swing | Schema-2 record without the schema-1 fields (§5.1): what it was (`cls`) and why (`cls_reason`). Not stored on the device; `id` counts rejects since power-on |
| `feel` | [Part 2] The golfer answered the self-check question on the device | `id` (swing), `feel` (`good`/`off`), `match` (bool: feel agreed with the verdict) |
| `cal` | Calibration progress | `step`, `ok`, `msg` |
| `raw_begin` / `raw_end` | Around a binary raw-data message | `id`, `n` samples, `fs`, `lsb_g`, `lsb_a`, `fmt:"i16x6"`; [P0, StickS3 only] `k0`, `gaps`, `gaps_more`, `odr_req`, `rng_g`, `rng_a`, `fw`, `regs`, `R_cs`, `mount_cal`, `lever`, `putt`, `kind` (`swing`/`reject`), `cls`, `end`, `rid` (rejects; their `id` is 0) (§3.1) |
| `log` | Diagnostics | `msg` |

Binary payload (type 2) after `raw_begin`: `n` samples of 6 × int16
little-endian (gx, gy, gz, ax, ay, az) in sensor axes, raw counts.

### 3.1 Raw swing export [P0] (docs/06_benchmark.md §6 c)

The `p3` build keeps the raw window of the **last analysed swing** only. The StickS3 keeps two:
the last swing and the last rejected motion (so picking the club up after a swing does not
lose the swing's data). `{"c":"raw","last":true}` sends whichever came last. On the StickS3,
`raw_begin` also carries what is needed to keep device time:

| Field | Meaning |
|-------|---------|
| `k0` | Sample index of the window's first sample, counted since the IMU started (boot, or the end of the last bench run) |
| `gaps` | `[[i, lost], …]`: `lost` samples are missing before window sample `i` (FIFO overrun). Only the gap list is sent, never a per-sample index |
| `gaps_more` | Gaps left out because the message was full (0 normally) |
| `odr_req`, `rng_g`, `rng_a` | Requested rate (Hz), gyro range (dps), accel range (g) |
| `fw`, `regs` | Firmware version; register readback, e.g. `"00=24 02=00 21=01 40=ac …"` (hex) |
| `R_cs`, `mount_cal` | The mount rotation the analysis used (9 numbers, row-major: row i = club axis i in sensor axes, as `swing_core.h`), and whether it came from the 2-pose calibration (SR-9) or is the nominal 60° roll |
| `lever`, `putt` | The speed-model lever used (m; FR-11 fit or the default) and whether putt settings applied |
| `kind`, `cls`, `end`, `rid` | `swing` or `reject`; the window's class and how it ended (§5.1); the reject number (rejects only; `id` is then 0) |

The app (`web/raw_export.js`) writes two files per swing (a rejected motion: `reject_<rid>` in
place of the id, in the file names and the `swing_id` column; the JSON adds `record_kind`,
`class`, `window_end` and holds the reject record):
* `golfsense_raw_<id>.csv`, the brief's raw format, one row per received sample:
  `session_id,swing_id,seq,t_sensor_us,t_host_us,ax_raw,ay_raw,az_raw,gx_raw,gy_raw,gz_raw,flags`.
  * `seq` = `k0` + position in the window + samples lost in earlier gaps; `t_sensor_us` =
    round(`seq` · 10⁶ / `fs`). Rows are never interpolated: a gap shows as a jump in `seq`.
  * Counts are raw, in sensor axes (note the CSV order: accel first). `t_host_us` is empty: the
    phone has no per-sample receive time.
  * `flags`: bits 0–5 = `ax ay az gx gy gz` at the rail (|count| ≥ 99.9 % of full scale, the
    firmware's clip test); bits 8–13 = the same axes near the rail (≥ 95 %, clipped samples
    included); bit 15 = first sample after a gap.
* `golfsense_raw_<id>.json`, the metadata: the brief's fields (§11 there; unknown values are
  `null`, never 0; `R_club_sensor` from `R_cs`), a `raw` block (`k0`, `gaps`, `samples_lost`, LSB values, the time base and
  the flag bits, clipped samples per axis and sign) and the swing record.

Firmware without these fields (before P0, or the `p3` build) still exports: `seq` then counts
from the window start, and the JSON says that the gap list is missing.

## 4. App → device commands (JSON, field `c`)

| Command | Example | Effect |
|---------|---------|--------|
| `status` | `{"c":"status"}` | Device replies with `status` |
| `set` | `{"c":"set","club":"7iron","hand":"R","mode":"full"}` | Club profile / handedness / mode (`full`, `putt`) |
| | `{"c":"set","fb":"learning","zone":"auto"}` | [Part 2] Feedback mode (`every`, `learning`, `self`) and zone mode (`auto`, `fixed`). The app sends both on connect and on every change |
| `zone` | `{"c":"zone","reset":true}` | [Part 2] The current club's zones back to the start (widest) |
| `feel` | `{"c":"feel","id":42,"feel":"good"}` | [Part 2] The golfer answered the self-check question on the phone: closes it on the device |
| `cal` | `{"c":"cal","step":1}` | Mount calibration pose 1 (club vertical, grip up, 2 s still) |
| | `{"c":"cal","step":2}` | Pose 2 (club lying flat, face pointing up) → stores the mount for the current club |
| `sync` | `{"c":"sync","after":41}` | Re-send stored swing records with id > 41 |
| `raw` | `{"c":"raw","id":42}` | Send the raw window of swing 42 (if still in the device buffer) |
| | `{"c":"raw","rid":7}` | [StickS3] The raw window of reject 7, if it is the last reject |
| | `{"c":"raw","last":true}` | [StickS3] The raw window of the last captured motion, swing or reject |
| `rec` | `{"c":"rec","s":5}` | [StickS3] Manual recording: the 1.5 s pre-roll plus the next `s` seconds (1–8), whatever the motion. The result comes as a `swing` or `reject` with `end` `manual` |
| `time` | `{"c":"time","epoch":1764340000}` | Set the device clock for timestamps |
| `lever` | `{"c":"lever","value":0.152}` | [v0.3, FR-11] Set the speed-model lever for the current club (the app fits it from launch-monitor speeds); `0` restores the default |

## 5. Swing record (schema 1)

```json
{"t":"swing","schema":1,"id":42,"ts":1764340123,"club":"driver","mode":"full","hand":"R",
 "tempo":{"back_s":0.902,"down_s":0.301,"ratio":3.00},
 "backswing_deg":248.1,
 "speed":{"head_mph":92.4,"head_omega_mph":95.1,
          "club_impact_dps":1950,"club_peak_dps":2210,"peak_before_ms":19},
 "face":{"angle_deg":2.3,"twist_deg":3.0,"closure_dps":1105},
 "address":{"shaft_deg":48.2},
 "impact":true,
 "quality":{"gyro_sat_ms":3.1,"gyro_unrec_ms":0,"acc_sat_ms":41,"gaps":0,"still_s":1.3,"conf":"high"},
 "zone":{"in":true,"cue":"in_zone","tw":0.4210,"fw":5.100}}
```
Sign convention: face angle and twist are positive when the face is **open**
(right of target for a right-handed golfer). Left-handed golfers get mirrored
signs on the device, so "open" always means open.

`zone` [Part 2, optional]: the device's verdict for this swing (docs/04 §4).
* `in`: inside every zone.
* `cue`: `in_zone`, `tempo_low`, `tempo_high`, `face_open` or `face_closed`.
* `tw`, `fw`: the tempo and face half-widths the swing was judged with.

The device judges the values as written in this record (`tempo.ratio` to 0.01,
`face.angle_deg` to 0.1°), and the app shows this verdict as given. So the two
always agree (UX-11). Records without `zone` (older firmware, demo data) are
judged by the app itself with the same logic (`web/feedback.js`).


### 5.1 Swing and reject records, schema 2 (StickS3)

Every window the lifecycle detector captures gets one record. **Swings** (`cls` `full_swing`,
`partial_swing`, `putt`) are `{"t":"swing"}` records with every schema-1 field above, stored and
synced as before; **everything else** is `{"t":"reject"}` with the same new fields but no
schema-1 metrics, and is not stored. Records are at most ~1.5 kB.

```json
{"t":"swing","schema":2,"id":1,"ts":0,"club":"driver","mode":"full","hand":"R",
 "tempo":{…},"backswing_deg":205.0,"speed":{…},"face":{…},"address":{…},"impact":true,"quality":{…},
 "alg":"lc-0.2","cls":"full_swing","cls_conf":"high","cls_reason":null,"end":"finish","addr":"still",
 "win":{"k0":0,"n":5475,"fs":1575.065},
 "ev":{"onset":{"t":1.3159,"c":"high"},"top":{"t":2.2322,"c":"high"},"passage":{"t":2.62,"c":"high"},
       "contact":{"t":2.6193,"c":"medium"},"finish":{"t":2.9758,"c":"medium"}},
 "m":{"back_s":{"v":0.916,"st":"measured"},"down_s":{"v":0.387,"st":"measured","end":"contact"},
      "ratio":{"v":2.37,"st":"derived","end":"contact"},"follow_s":{"v":0.356,"st":"measured","end":"contact"},
      "total_s":{"v":1.66,"st":"measured"},"backswing_deg":{"v":205.0,"st":"estimated"},
      "speed_mph":{"v":71.2,"st":"estimated"},"face_deg":{"v":4.8,"st":"experimental"},
      "peak_dps":{"v":1907,"st":"measured"},"peak_axes_dps":[1314,499,1341],"peak_axes_clip":[false,false,false]},
 "clip_ms":{"address":[0,0,0,0,0,0],"backswing":[0,0,0,0,0,0],"downswing":[0,0,0,0,36.8,0],
            "follow_through":[0,0,0,5.7,0.6,5.1],"finish":[0,0,0,0,0,0]},
 "loss":{"gaps":0,"lost":0},"zone":{…}}
{"t":"reject","schema":2,"id":1,"ts":0,"club":"driver","mode":"full","hand":"R","alg":"lc-0.2",
 "cls":"handling","cls_conf":"medium","cls_reason":"peak 94 deg/s; downswing peak 94 dps < 150",
 "end":"stopped","addr":null,"win":{"k0":64,"n":7285,"fs":1601.28},
 "ev":{"onset":{"t":1.5001,"c":"medium"},"top":{"t":null,"why":"no swing found: downswing peak 94 dps < 150"},…,
       "finish":{"t":3.3492,"c":"medium"}},
 "m":{"back_s":{"v":null,"st":"unavailable"},…,"total_s":{"v":1.849,"st":"measured"},"peak_dps":{"v":94,"st":"measured"},…},
 "clip_ms":{"before":[…],"motion":[…],"finish":[…]},"loss":{"gaps":0,"lost":0}}
```
(Examples from the host build, `sim/compare_lifecycle.py`; `…` marks fields left out here.)

| Field | Meaning |
|-------|---------|
| `alg` | Detector and threshold version (`lc-0.1`: G3.2's proposed values; `lc-0.2`: three of them set from the user's five recorded practice swings, docs/10 §11 — **still not validated on swings with a ball**) |
| `cls` | `full_swing` (backswing ≥ 150°), `partial_swing`, `putt` (putt mode), `aborted` (a turn back with no proper downswing), `handling` (slow or small: waggles, picking the club up), `timeout` (no finish within 8 s), `uncertain`, `no_motion` |
| `cls_conf`, `cls_reason` | `high`/`medium`/`low`; why it is not a swing (`null` for swings) |
| `end` | How the window ended: `finish` (rest after a downswing), `follow` (no rest within 2 s of the downswing; lc-0.2), `stopped` (rest without one), `timeout`, `split` (the next motion began during the post-roll), `manual` (`rec`) |
| `addr` | Address the analysis found: `still` (relaxed: < 12 °/s, 0.25 s), `weak` (a brief quiet moment; lower confidence), `null` (no swing) |
| `win` | The window: `k0` (absolute index of its first sample, as §3.1), `n` samples, measured `fs` |
| `ev` | Events in seconds from the window's first sample: `onset`, `top`, `passage` (back through the address angle), `contact` (shock; unvalidated), `finish`. Each has `t` and a confidence `c`, or `t: null` and `why` |
| `m` | Metrics as `{"v", "st"}`; `st` is `measured`, `derived`, `estimated`, `experimental` or `unavailable` (then `v` is `null`). `end` on `down_s`, `ratio`, `follow_s`: whether the downswing ends at `contact` or, with no shock, at `passage`. `follow_s` = that end to `finish`; `total_s` = `onset` to `finish`. Speed is `estimated` (rate × lever) and face `experimental` (conflicts 3 and 4, [06 §4](06_benchmark.md)) |
| `peak_axes_dps`, `peak_axes_clip` | Peak rate per gyro axis after the onset, and whether that axis reached the rail |
| `clip_ms` | Milliseconds at the rail per phase, per axis (gyro x y z, accel x y z). Swing phases: `address`, `backswing`, `downswing`, `follow_through`, `finish`; others: `before`, `motion`, `finish` |
| `loss` | FIFO gaps in the window and the samples lost |
| `zone` | As schema 1, for `full_swing` and `putt` only: partial swings get no verdict and stay out of the zones and statistics, on the device and in the app |

### 5.2 Club trace (StickS3, 3D view)

```json
{"t":"trace","id":42,"t0":1.0967,"dt":0.005,"n":396,"q":"<base64>"}
```

| Field | Meaning |
|-------|---------|
| `id` | The swing record it belongs to |
| `t0` | Time of the first point (the address), seconds from the window's first sample: the same time base as the record's `ev` |
| `dt` | Seconds between points: 8 samples (200 Hz at 1600 Hz); doubled until the trace fits 800 points. A point lost in a FIFO gap repeats the first sample after it |
| `n` | Points (≤ 800; ~650 for a full swing) |
| `q` | Base64 of `n` × 4 int16, little endian: the club → world quaternion `w x y z` × 32767 |

World frame: Z up (gravity at address), X toward the target (the face normal at address, made
level), Y = Z × X. Club frame: x = face normal, z = shaft toward the butt. So the shaft is
R(q)·(0,0,1) and the clubhead sits at −L·R(q)·(0,0,1) from the hands. **Orientation only**: the
hands are not tracked (the accelerometer clips and position cannot be integrated), so the app
turns the club about still hands (brief §9.3 tier 2). Source: `Analyzer::clubTrace` (C++), twin of
`analysis.club_trace` (Python), checked by `sim/compare_lifecycle.py`. Simulated swings: shaft
within 2–3° of the true club up to scratch speed; long-drive speeds clip the gyro (8–12°).
A full message is ≤ 8.6 kB.

## 6. Device states and buttons (StickS3)

| Input | Action |
|-------|--------|
| KEY1 (front) short press | Next club (driver → 7-iron → wedge → putter) |
| KEY1 long press (1 s) | Start mount calibration (on-screen instructions for poses 1 and 2) |
| KEY2 (side) short press | Toggle the screen between the last swing and the session average. [StickS3] Acts 0.5 s after the press, once no second press followed (a double press switches the mode, §6.1) |
| KEY2 long press | Toggle full / putt mode |
| [StickS3] KEY2 double press (two presses within 0.5 s) | Switch to the **Experiment mode** (§6.1) |
| [Part 2] While "How did it feel?" is shown (self-check mode, up to 8 s) | KEY1 = good, KEY2 = off (short presses only; club and screen keys resume afterwards) |

Screens (docs/04 §5.1, pixel-exact mock in `web/dev/device.html`):
* After each swing: a verdict bar (colour + icon + words, e.g. "Slower takeaway"),
  the tempo ratio (large), speed and face angle, and a zone gauge of the last 10
  swings with the in-zone count.
* The learning-mode and self-check flows.
* KEY2 toggles to the session summary for the current club.
* Low-confidence speed and face values are drawn grey with a "~".

StickS3 lifecycle capture ([09 §5](09_g32_review.md)):
* No still address is needed; the header dot is green while the club is still ("Ready"),
  amber while a motion is captured, red while recording, grey otherwise. "Hold still" only
  after an 8 s timeout, until the club rests.
* **"No swing"** (amber bar) with what it was and why, e.g. "Aborted swing / never returned
  through address". Handling and no-motion rejects are shown only when no swing result is on
  the screen (picking the club up does not hide the result) and never interrupt the self-check
  question; a manual recording always shows its result.
* **"Partial swing"**: the tempo only; not judged, not in the zones or the session summary.
* **"Recording"** with the seconds left (`rec`).
* `status.state`: `idle` (moving, nothing captured), `ready` (still), `swing`, `rec`,
  `cooldown` (after a timeout), `calib`.

### 6.1 Two modes in one firmware (StickS3)
Since 2026-12-04 the StickS3 firmware (env `sticks3`) has two modes; the user asked to switch
them with the side key (KEY2, the larger key on the side opposite the power key):

| Mode | What it is | Keys |
|------|------------|------|
| **Swing** (default) | The GolfSense app: lifecycle capture, analysis, BLE to the web app (this document) | §6 above |
| **Experiment** | The raw recorder of Experiment step 1 ([10](10_experiment.md)): KEY1 → red, red, green → one swing → KEY1; every sensor to flash; download over USB with `web/experiment.html`. No BLE, no analysis | KEY1 record / stop |

* **KEY2 pressed twice** (within 0.5 s) switches to the other mode: the stick shows
  "Experiment mode" or "Swing mode" / "Starting..." and restarts in it (about 2 s). In
  Experiment mode only while idle (not during the countdown, a recording or saving).
* The mode is kept in NVS (namespace `gsmode`), so the stick starts in the last mode. At power-on
  it shows "Swing mode / Starting..." until the first screen, or the recorder's own screens.
* Each mode starts from a clean restart, so it sets up the hardware (BLE, microphone, buffers) as
  it did as a firmware of its own (`app_mode.h`). The BLE link drops at the switch; the swing
  session statistics (per power-on) start again; the swing log, settings and recordings stay.
* Both modes share the flash file system (`partitions_sticks3.csv`: 2 MB program, about 6 MB
  LittleFS): the swing log (`/swings.jsonl`, at most about 1 MB) and the recordings (`/rNNNN.gsx`).
* USB serial: `mode experiment` / `mode swing` switch as the double press does.

## 7. USB serial (StickS3, P0 bench runs)

Line commands on the USB serial port (USB CDC; any terminal, lines end in `\n`). For bench
tests of Gates A, B and D (docs/06_benchmark.md §5); not used by the app.

| Command | Effect |
|---------|--------|
| `bench <hz> <seconds>` | Bench run at 200, 400, 800 or 1600 Hz for 1–60 s. Swing capture pauses; the raw frames and one record per FIFO poll go to PSRAM; then 1600 Hz is restored and the run is dumped (below). Refused during mount calibration or another run |
| `rec <seconds>` | [StickS3] Manual recording, as `{"c":"rec"}`: 1–8 s plus the 1.5 s pre-roll |
| `regs` | The last register readback (at boot and around each bench run) |
| `mode experiment` | [StickS3] Switch to the Experiment mode (§6.1; restarts) |
| `exp …` | [StickS3] The download page's commands: answered with `{"t":"exp_mode","mode":"swing","msg":…}`, because the recordings are served in Experiment mode ([10 §4](10_experiment.md)) |

These are the Swing mode's commands; the Experiment mode has its own (`exp info|ls|get|rm|time|mic|cd`,
`regs`, `mode swing`; [10 §4](10_experiment.md)).

Every captured window also prints its record (as sent over BLE), `no swing: <cls> (<reason>)`
for rejects, `trace: <n> points every <ms> ms` after a swing, and `window <cls>, end <end>,
analysis <ms> ms …, <n> samples, stack free <bytes>`. At boot: `reset reason: <rst>` (as `hello`).

Dump (`firmware/src/bench_dump.h`; parsed by `sim/raw_report.py`):

```text
bench_begin {"v":1,"fw":"0.4.0","board":"M5Stack StickS3","imu":"BMI270","hz_req":400,"seconds":30.000,
             "lsb_g":16.384,"lsb_a":2048.0,"range_dps":2000,"range_g":16,"order":"gx,gy,gz,ax,ay,az",
             "set_ok":true,"cfg_ok":true,"init_status":1,"regs":"00=24 02=00 21=01 40=aa …",
             "odr_meas":399.9,"skipped":0,"i2c_fail":0,"junk":0,"fifo_hwm":91,"poll_gap_max_us":4210,
             "n_frames":11998,"n_polls":7500,"full":false}
p,<t_us>,<fifo_bytes>,<frames>,<k_end>,<flags>      one per FIFO poll; flags bit 0 = an I2C read failed
s,<k>,<gx>,<gy>,<gz>,<ax>,<ay>,<az>                one per sample, raw counts; k jumps over lost samples
bench_end {"crc32":"1a2b3c4d","lines":19499}
```
(The header is one line; it is wrapped here.) `t_us` is the ESP32's `esp_timer` at the start of
the poll. The CRC32 (as `zlib.crc32`) covers every line from `bench_begin` to the last `s` line,
each with its `\n`; `lines` counts them. Other serial output may come before or after the dump;
a line inside it fails the CRC.


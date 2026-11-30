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
| `hello` | On connect | `fw`, `proto`, `imu`, `odr`, `name`, `mount` |
| `status` | On change / request | `state` (`idle`/`address`/`swing`/`calib`), `club`, `mode`, `hand`, `batt` (%), `odr_meas` (Hz), `mount_cal` (bool for the current club), `n_swings` (this session), `skipped` (FIFO frames lost), `last_id`, `lever` (speed-model lever in use, m); [Part 2] `fb` (`every`/`learning`/`self`), `zone` (`auto`/`fixed`), `tw`, `fw` (current zone half-widths of this club) |
| `swing` | After each detected swing | Swing record (§5) |
| `feel` | [Part 2] The golfer answered the self-check question on the device | `id` (swing), `feel` (`good`/`off`), `match` (bool: feel agreed with the verdict) |
| `cal` | Calibration progress | `step`, `ok`, `msg` |
| `raw_begin` / `raw_end` | Around a binary raw-data message | `id`, `n` samples, `fs`, `lsb_g`, `lsb_a`, `fmt:"i16x6"` |
| `log` | Diagnostics | `msg` |

Binary payload (type 2) after `raw_begin`: `n` samples of 6 × int16
little-endian (gx, gy, gz, ax, ay, az) in sensor axes, raw counts.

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
| `time` | `{"c":"time","epoch":1764340000}` | Set the device clock for timestamps |
| `lever` | `{"c":"lever","value":0.152}` | [v0.3, FR-11] Set the speed-model lever for the current club (the app fits it from launch-monitor speeds); `0` restores the default |

## 5. Swing record (schema 1)

```json
{"t":"swing","schema":1,"id":42,"ts":1764340123,"club":"driver","mode":"full","hand":"R",
 "tempo":{"back_s":0.902,"down_s":0.301,"ratio":3.00},
 "backswing_deg":248.1,
 "speed":{"head_mph":92.4,"head_omega_mph":95.1,"hand_mps":5.1,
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

## 6. Device states and buttons (StickS3)

| Input | Action |
|-------|--------|
| KEY1 (front) short press | Next club (driver → 7-iron → wedge → putter) |
| KEY1 long press (1 s) | Start mount calibration (on-screen instructions for poses 1 and 2) |
| KEY2 (side) short press | Toggle the screen between the last swing and the session average |
| KEY2 long press | Toggle full / putt mode |
| [Part 2] While "How did it feel?" is shown (self-check mode, up to 8 s) | KEY1 = good, KEY2 = off (short presses only; club and screen keys resume afterwards) |

Screens (docs/04 §5.1, pixel-exact mock in `web/dev/device.html`):
* After each swing: a verdict bar (colour + icon + words, e.g. "Slower takeaway"),
  the tempo ratio (large), speed and face angle, and a zone gauge of the last 10
  swings with the in-zone count.
* The learning-mode and self-check flows.
* KEY2 toggles to the session summary for the current club.
* Low-confidence speed and face values are drawn grey with a "~".

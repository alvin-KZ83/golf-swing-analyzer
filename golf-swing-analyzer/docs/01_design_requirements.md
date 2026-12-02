# Golf Swing Motion Analyzer — Design & Requirements

| | |
|---|---|
| Document | 01 — Design & Requirements |
| Version | **v0.3** (after simulation iteration 2: shaft clamp). Changes are marked **[v0.2]** / **[v0.3]**; evidence is in [02_iteration_log.md](02_iteration_log.md) |
| User decisions | Android phone → BLE; **clamp on the shaft directly below the grip** (commercial requirement; butt end rejected); right-handed for now; revised PR-7 approved; no hardware yet, so iterate in simulation |
| Date | 2026-11-28 |
| Phase | Part 1: what data can be collected, and how |
| Sources | Every number marked `[Sx]` is listed in [sources.md](sources.md) |

---

## 1. Purpose and scope

**Product goal:** help beginners learning golf build muscle memory. The device
measures each swing, gives instant numbers, and shows how consistent swings
are over time, so the user can practise repeating one motion.

**Project parts**

| Part | Goal | This document |
|------|------|---------------|
| 1 | Decide what data an M5StickS3 on the club can collect and how; record a swing, send it to a web page, show the current and past swings | **Covered here** |
| 2 | Show the data in an intuitive way | Interface requirements only (§7.4) |
| 3 | Full product from separate parts (better IMU, custom case and clamp for every club type, high-fps impact camera) | Early notes only (§10) |

**Key principle for muscle memory:** consistency matters more than any single
absolute number. A beginner gains more from "your tempo was 2.9, 3.0, 3.1 — very
repeatable" than from an exact club-speed figure. So the requirements put
*repeatability* (how precise the measurement is from swing to swing) ahead of
*absolute accuracy* wherever the two compete.

---

## 2. System overview

```
 ┌──────────────── Club ────────────────┐        ┌────────── Android phone ───────────┐
 │  M5StickS3 clamped on the shaft      │        │  Web app (Chrome, Web Bluetooth)   │
 │  directly below the grip             │        │  • live result of the last swing   │
 │  BMI270 ─I2C─► ESP32-S3              │  BLE   │  • session history & trends        │
 │  (6-axis)      • FIFO acquisition    │        │  • consistency scores              │
 │                • swing detector      │ ─────► │  • raw-data export (CSV) for study │
 │                • metric extraction   │        │  Storage: browser IndexedDB        │
 │                • ring buffer (PSRAM) │        └────────────────────────────────────┘
 │  LCD 135×240: instant tempo/speed    │
 │  Buttons: club select / mode         │
 │  Flash (LittleFS): swing archive     │
 └──────────────────────────────────────┘
```

Data flow per swing:
1. **Address**: the golfer holds still. The device sees no motion, estimates the
   gyro bias and reads gravity to get the starting attitude.
2. **Swing**: IMU samples stream into a pre-trigger ring buffer at ≥ 800 Hz.
3. **Detection**: a state machine finds takeaway, top, impact and finish.
4. **Analysis** (on the device, < 200 ms): computes the metrics, shows them on
   the LCD, and stores the raw data plus metrics.
5. **Transfer**: metrics are pushed to the web app immediately. Raw data is
   sent on request or in the background.

---

## 3. Hardware analysis — M5StickS3

### 3.1 Platform specs (verified)

| Item | Value | Source |
|------|-------|--------|
| SoC | ESP32-S3-PICO-1-N8R8, dual-core Xtensa LX7 @ 240 MHz | S1 |
| Memory | 8 MB flash, 8 MB octal PSRAM | S1 |
| IMU | Bosch **BMI270**, 6-axis, I2C 0x68, SDA=G47, SCL=G48 | S1, S2 |
| IMU interrupt | Wired to the **M5PM1 PMIC (its G4)**, *not* to an ESP32 GPIO | S1 |
| Shared I2C bus | ES8311 codec (0x18), M5PM1 PMIC (0x6E) | S1 |
| Display | 1.14" ST7789P3, 135×240 | S1 |
| Buttons | KEY1 = G11, KEY2 = G12, plus the power key on the PMIC | S1 |
| Radio | 2.4 GHz Wi-Fi; BLE 5.0 (listed by Zephyr, not on the M5 page) | S1, S2 |
| Battery | 250 mAh LiPo | S1 |
| Current @ 4.2 V | off 14 µA; "L3A" 36.7 mA; full load 519 mA | S1 |
| Size / mass | 48 × 24 × 15 mm, 20 g | S1 |
| Operating temp | 0–40 °C | S1 |
| No magnetometer, no RTC | — | S1 |
| Toolchains | Arduino, PlatformIO, ESP-IDF, UiFlow2; M5Unified / M5GFX / M5PM1 libraries | S1 |

### 3.2 IMU specs (BMI270, datasheet rev 1.5)

| Parameter | Gyroscope | Accelerometer | Source |
|-----------|-----------|---------------|--------|
| Max range | **±2000 dps** | **±16 g** | S3 T2/T3 |
| Resolution | 16 bit, 16.384 LSB/dps | 16 bit, 2048 LSB/g | S3 |
| Output data rate | 25–6400 Hz | 12.5–1600 Hz | S3 |
| 3 dB bandwidth @ 1600 Hz ODR | 557 Hz | 740 Hz | S3 |
| 3 dB bandwidth @ 800 Hz ODR | 300 Hz | 343 Hz | S3 |
| Noise density | 0.007 dps/√Hz (perf. mode) | 160 µg/√Hz | S3 |
| Zero offset | ±0.5 dps | ±20 mg | S3 |
| Sensitivity error | **±2 %** (±0.4 % after CRT¹) | ±0.4 % | S3 |
| Cross-axis | 0.2 % | 1 % | S3 |
| Package alignment | 0.5° | 0.5° | S3 |
| g-sensitivity | 0.1 dps/g | — | S3 |
| ODR accuracy | **±1.7 %** | ±1–1.7 % | S3 |
| FIFO | 2 KB (6 KB with an alternative config, AN001); header frame = 1 + 6 + 6 bytes | | S3 §4.7 |
| I2C | 100 / 400 / 1000 kHz | | S3 T20 |

¹ CRT = Component Re-Trimming, a gyro self-calibration routine in the Bosch
API. **Requirement SR-3 makes the firmware run it**, because it improves gyro
gain accuracy five-fold.

### 3.3 Golf motion envelope (what the sensor must survive)

| Quantity | Beginner | Avg. male amateur | LPGA | PGA Tour | Source |
|----------|----------|-------------------|------|----------|--------|
| Driver clubhead speed | ≈ 60–75 mph [A] | 93–95 mph | 94–96 mph | 113–115 mph | S6, S7 |
| 7-iron clubhead speed | ≈ 55–65 mph [A] | ≈ 75 mph [A] | — | ≈ 92 mph | S7 |
| Backswing time | longer, variable | ~0.8–1.0 s | — | 0.7–0.8 s | S4 |
| Downswing time | longer, variable | ~0.3 s | — | ≈ 0.27 s | S4 |
| Tempo ratio (back ÷ down) | wide spread | ≈ 3, wide spread | — | ≈ 3 (2.7–3.3) | S4 |
| Club roll (shaft twist) near impact | ? | ? | — | 650–2500 °/s | S9 |
| Face closure rate (incl. plane rotation) | 1800–3600 °/s (any level) | | | 2200–3340 °/s | S9, S10 |
| Putting tempo | — | — | — | 1.9–2.1 | S11 |

**Club angular velocity at impact (derived).** The clubhead speed is the hand
speed plus the club's rotation times its length:
`v_head ≈ R_arm·ω_arm + L'·ω_club`. Here L' is the distance from the hands to
the head (driver ≈ 1.07 m), R_arm ≈ 0.65 m, and at impact ω_arm ≈ 0.28·ω_club
(the arm slows down before impact [S5]). So ω_club ≈ v_head / 1.25 m:

| Driver speed | ω_club at impact | vs BMI270 ±2000 dps |
|--------------|------------------|---------------------|
| 70 mph (beginner) | ≈ 1440 °/s | OK |
| 79 mph (female 15 hcp) | ≈ 1620 °/s | OK |
| 93 mph (male avg) | ≈ 1910 °/s | **at the limit** |
| 113 mph (PGA avg) | ≈ 2320 °/s | **saturates** |
| 140 mph (long drive) | ≈ 2870 °/s | saturates |

This agrees with the TPI coaching value of ≈ 2200 °/s for elite players.
**Hand calculation; the simulator (§8) checks it.** The 7-iron gives similar
numbers: the club is shorter but slower.

**Accelerometer at the mount (derived).** The main load is centripetal
acceleration `ω²·r` from the club rotating about the hands:
* **Mount A — butt end** (about 0.11 m above the hands): ≈ 33² × 0.11 ≈ 13 g.
  The hands' own centripetal acceleration (≈ 6 g) points the *opposite* way,
  so the net is ≈ 7–10 g. **Fits in ±16 g.**
* **Mount B — on the shaft below the grip** (about 0.19 m below the hands):
  ≈ 33² × 0.19 ≈ 21 g, *plus* the hands' 6 g in the same direction ≈ 27 g.
  **Saturates.** The simulator confirms this: clipping starts at ≈ 63 mph.
  **[v0.3] This is now the chosen mount (user requirement)**, so the design works
  around it (§3.4).
* Impact shock at the grip will saturate ±16 g briefly whatever the mount.
  That is fine, and even useful: it becomes the impact detector.

### 3.4 Mounting

**[v0.3] Requirement (user, commercial design): the device clamps onto the
shaft as close as possible below the grip.** The butt-end cap is rejected. It
measured better in v0.2, but it isn't the product.

| Option | Status | Notes |
|--------|--------|-------|
| A. Butt-end cap | Rejected [v0.3] | Lowest acceleration, but not the commercial design |
| **B. Shaft clamp directly below the grip** | **Chosen [v0.3]** | Stick centre ≈ 0.29 m from the butt end (≈ 0.20 m below the hands), IMU ≈ 13 mm from the shaft axis. The accelerometer clips (±16 g) for 35–70 ms of every full downswing, so speed comes from the gyro and impact detection uses gyro + accelerometer (§4, §5.4). The gyro sees exactly the same rotation as anywhere else on the club, so tempo, face angle, backswing angle and closure rate are unaffected |

Device axes relative to the club: the stick's long axis lies along the shaft.
* v0.1 baseline: the screen faces the target at address.
* **[v0.2, kept in v0.3] The stick is turned 60° about the shaft**
  (equivalently −30°). The simulator swept 0–90°. 60° minimises the largest
  single-axis gyro rate, because the face is still closing while the club is
  fastest. 45° (the "obvious" split) is worse. The clamp gets a 60° index mark.
* Clamp design notes:
  * Fits shafts of ≈ 13–16 mm just below the grip (steel and graphite), with an
    elastomer insert.
  * Must not touch the trail hand's little finger.
  * Added mass ≤ 35 g (HR-2). At ≈ 0.29 m from the butt end, close to the 14 in
    swingweight fulcrum, it barely changes swingweight.
* **[v0.2] Mount calibration (SR-9)** once per fitting, ≈ 10 s:
  1. Hold the club vertical, grip up, for 2 s → shaft axis.
  2. Lay it on the floor with the face pointing up, for 2 s → face normal.
  Misalignment drops from about 3° to about 0.7°.

> **To check on hardware (HW-1):** the BMI270 axis directions relative to the
> StickS3 case. They are not published. Test: lay the stick flat with the
> screen up and see which axis reads +1 g, then repeat for each face.
> **[2026-12-02] M5Stack now publishes them [S15]:** X along the long axis toward
> the USB end, Z out of the screen, so **X**, not Y, lies along the shaft. Still
> confirm with HW-1. The printable StickS3 cradle and its roll arrow are in
> [07_sticks3_cradle.md](07_sticks3_cradle.md).

### 3.5 Power budget (estimate, to measure in HW-5)

| Mode | Est. average current | Est. battery life (250 mAh, 80 % usable) |
|------|----------------------|------------------------------------------|
| Wi-Fi access point + LCD on | 110–150 mA | ≈ 1.3–1.8 h |
| BLE + LCD dimmed | 45–70 mA | ≈ 3–4.5 h |
| Record to flash, radio off, LCD dimmed | 35–45 mA | ≈ 4.5–5.5 h |

A range session is about 1–1.5 h, so **Wi-Fi AP mode is marginal**. This is
one of the transport trade-offs in §7.3.

### 3.6 Data and bus budget

| Item | Value |
|------|-------|
| FIFO frame (header + gyro + accel) | 13 bytes |
| Rate at 1600 Hz | 20.8 kB/s; the 2 KB FIFO fills in **98 ms** |
| Rate at 800 Hz | 10.4 kB/s; FIFO fills in 197 ms |
| I2C @ 400 kHz load at 1600 Hz | ≈ 47 % of bus time (shared with PMIC and codec) |
| One swing record (1 s pre-trigger + 3 s) @ 1600 Hz, 12 B/sample | ≈ 77 kB raw (≈ 100 swings fit in PSRAM) |
| One swing, metrics only (JSON) | ≈ 0.4 kB |

So the firmware must read the FIFO at least every ~20 ms from a dedicated,
high-priority task. A Wi-Fi stall longer than ~90 ms would lose data
(SR-2, SR-7).

### 3.7 Other hardware constraints
* **The IMU interrupt goes through the PMIC**, so the firmware **polls the FIFO
  fill level** on a timer instead of waiting for an interrupt.
* **The ODR is only ±1.7 % accurate.** Assuming the nominal rate would put a
  1.7 % error into every time and every integrated angle. The firmware
  measures the real frame rate against the ESP32's 40 MHz crystal (≈ ±20 ppm)
  (SR-4).
* **Operating temperature is 0–40 °C.** A summer driving range in the sun can
  go above that, so heat (screen in the sun) is a risk. Note it for Part 3.

---

## 4. What can be measured — metric catalogue

Feasibility with a single 6-axis IMU on the club, with no magnetometer and no
camera:

| # | Metric | How it is computed | Confidence (pre-sim) |
|---|--------|--------------------|----------------------|
| M1 | **Backswing time, downswing time, tempo ratio** | Swing-plane gyro rate: takeaway = first motion after stillness; top = rate reversal; impact = shock (ball) or the return to the address angle (practice swing) | **High** |
| M2 | **Backswing length** (club rotation at the top, °) | Gyro integrated from address | High |
| M3 | **Peak club angular speed** (°/s) and its timing before impact (release timing / "casting") | Gyro magnitude | High below 2000 °/s |
| M4 | **Clubhead speed at impact** (mph) | Rigid body: `v_head = v_sensor + ω × r`. `v_sensor` is the integrated acceleration, or the `ω·L_eff` model | Medium (±5 %?) |
| M5 | **Hand speed at impact** | `v_sensor` from integrated acceleration | Medium-low |
| M6 | **Clubface rotation at impact relative to address** (open/closed, °) | Twist about the shaft axis taken from the integrated orientation | Medium-high (if square at address) |
| M7 | **Face closure (roll) rate at impact** (°/s) | Gyro on the shaft axis | High below 2000 °/s |
| M8 | **Shaft angle at address** (lie/plane) and **shaft lean at impact** | Gravity at address; integrated orientation at impact | High / medium |
| M9 | **Impact detected** (ball hit vs practice swing) | Shock and vibration signature | High |
| M10 | **Consistency scores** (spread of M1–M7 over the session) | Statistics on the device or in the web app | High (derived) |
| M11 | Putting: stroke tempo, stroke length, face rotation, smoothness | Same pipeline in putter mode (low rates, nothing saturates) | **High** |
| — | Club path (in-to-out), attack angle, face-to-path | Needs the head trajectory direction relative to the target. Integrating position from a 6-axis IMU drifts, and there is no absolute heading | **Low**: show only as an "experimental trend", not a number. Part 3 camera |
| — | Absolute face-to-target angle | No heading reference; measured relative to the address face | Relative only |
| — | Ball speed, carry, spin | Not measurable by a club IMU | Not feasible (Part 3 camera) |

**[v0.2] Simulation verdict.** v0.2 design inside its valid range
(≤ ≈ 100 mph driver); p95 errors from 30-swing Monte-Carlo runs:

| Metric | Result | Verdict |
|--------|--------|---------|
| M1 tempo | Backswing time ≤ 3.9 ms, downswing ≤ 2.0 ms, ratio ±0.02; **at every speed** | Strongest metric; the core of the product |
| M2 backswing length | ≤ 2.0° | Good |
| M4 clubhead speed (rigid body) | ≤ 3.3 % | Good inside the range; low confidence above |
| M6 face angle vs address | ≤ 1.6° | Good inside the range |
| M7 closure rate | ≤ 50 °/s (≈ 4 %) | Good |
| M8 shaft angle at address | ≤ 2.3° | Good |
| M9 impact detection | 100 % of shots; 0 % false impacts on practice swings | Good (impact signature still assumed: HW-7) |
| M11 putting | Ratio ±0.05, face ±0.4° | Good |
| M5 hand speed | Not yet validated (accelerometer clips at the butt end) | Open (N3) |

**[v0.3] Simulation verdict for the shaft clamp** (BMI270, 60° roll,
30-swing runs, p95). Inside the valid range: beginner, female 15 hcp and
average male, driver and 7-iron.

| Metric | Result | Verdict |
|--------|--------|---------|
| M1 tempo | Backswing time ≤ 4.0 ms, downswing ≤ 1.9 ms, ratio ±0.02; **at every speed** | Unchanged by the mount position; still the core metric |
| M2 backswing length | ≤ 1.8° | Good |
| M4 clubhead speed (**gyro model**, per-club lever) | ≤ 4.4 % (σ 1.5–2.1 %) | Good for driver and irons. Average-male wedge σ 2.1 % is marginal against PR-3. The lever values come from the simulator [A]; re-fit against a launch monitor (FR-11) |
| M6 face angle vs address | ≤ 1.5° | Good (scratch 2.1° marginal) |
| M9 impact detection | 100 % of shots, timing ≤ 0.8 ms; 0 % false impacts on practice swings | Good: needs the dual accel + gyro detector |
| M11 putting | Ratio ±0.05, face ±0.4° | Good |
| M5 hand speed | **Not available with the BMI270 on the shaft clamp** (accelerometer clips) | Moved to Part 3 (high-g IMU) |

---

## 5. Requirements

Priorities: **M** = must, **S** = should, **C** = could.
"Verify" says how each requirement is checked: SIM = simulator, HW = bench or
field test on the real device, INS = inspection.

### 5.1 Functional (FR)
| ID | Pri | Requirement | Verify |
|----|-----|-------------|--------|
| FR-1 | M | Detect each full swing automatically. No button press per swing | SIM, HW |
| FR-2 | M | Reject non-swings: waggles, practice "half" motions under a set backswing angle, walking, picking the club up | SIM, HW |
| FR-3 | M | Calculate M1, M2, M3, M6, M7, M9 for every swing; M4 with a confidence flag | SIM |
| FR-4 | M | Show tempo ratio and speed on the StickS3 LCD within 0.5 s of the finish | HW |
| FR-5 | M | Send each swing's metrics to the web app; keep a session history | HW |
| FR-6 | S | Store raw IMU data for every swing (export for analysis and Part 2 design) | HW |
| FR-7 | S | Club profiles: driver, wood, hybrid, iron, wedge, putter (length, mount position, mode) | INS |
| FR-8 | S | Putter mode with putting-specific metrics (M11) | SIM |
| FR-9 | M | Flag any result affected by sensor saturation or data loss, and never show it as a normal value | SIM |
| FR-10 | C | Right- and left-handed golfers. **[v0.3]** Right-handed only for now (user); left-handed deferred | SIM |
| FR-11 | S | **[v0.3]** Speed calibration: the user enters launch-monitor club speeds for ≥ 3 swings, and the app re-fits that club's speed lever | SIM, HW |

### 5.2 Performance (PR) — met inside the device's valid speed range
| ID | Pri | Requirement | Verify |
|----|-----|-------------|--------|
| PR-1 | M | Backswing and downswing time error ≤ ±10 ms (1σ ≤ 5 ms); tempo ratio error ≤ ±0.10 | SIM |
| PR-2 | M | Swing detection ≥ 99 % of real swings; ≤ 1 false swing per 100 non-swing motions | SIM, HW |
| PR-3 | M | Clubhead speed error ≤ ±5 % (goal ±3 %); swing-to-swing repeatability 1σ ≤ 2 % | SIM, HW (vs launch monitor) |
| PR-4 | M | Face rotation at impact (relative to address) error ≤ ±2°; repeatability 1σ ≤ 1° | SIM |
| PR-5 | S | Backswing length error ≤ ±3° | SIM |
| PR-6 | M | **State the valid range**: the clubhead speed up to which PR-1…PR-5 hold with the M5StickS3 (target: covers beginners and average amateurs). **[v0.3, shaft clamp] Result: driver ≤ ≈ 100 mph, irons ≤ ≈ 75 mph.** Tempo holds at all speeds; above the range, speed and face are flagged low confidence. The Part 3 IMU meets PR-3 at every speed tested | SIM |
| PR-7 | S | Putting: **[v0.2 revised, approved by the user]** tempo ratio error ≤ ±0.10; backstroke/forward times ≤ ±15 ms (was ±10 ms; hand tremor sets the floor); face rotation error ≤ ±1° | SIM |

### 5.3 Hardware (HR)
| ID | Pri | Requirement | Verify |
|----|-----|-------------|--------|
| HR-1 | M | The mount keeps the device fixed during a 120 mph swing and impact. Movement relative to the club < 0.5° | HW |
| HR-2 | M | Added mass (device + mount) ≤ 35 g | INS |
| HR-3 | M | **[v0.3]** The mount clamps on the shaft as close as possible below the grip, without touching the trail hand or changing how the grip is held | HW |
| HR-4 | S | Battery lasts ≥ 1.5 h of active practice | HW |
| HR-5 | S | **[v0.3]** One clamp fits the shafts of every club type (driver → putter), ≈ 13–16 mm diameter below the grip; 60° roll index mark | INS |
| HR-6 | M | The device survives impact shock (no reset, no loosening) | HW |

### 5.4 Software and firmware (SR)
| ID | Pri | Requirement | Verify |
|----|-----|-------------|--------|
| SR-1 | M | IMU set to ±2000 dps / ±16 g; ODR ≥ 800 Hz for both sensors (exact value chosen by SIM) | SIM, INS |
| SR-2 | M | FIFO read by a dedicated task (core 1, high priority) every ≤ 20 ms; FIFO overruns detected (skip frames) | HW |
| SR-3 | M | Run BMI270 gyro CRT at first boot or calibration, then store the result | HW |
| SR-4 | M | Calibrate the sample rate against the ESP32 clock; timestamp every sample block | HW |
| SR-5 | M | Estimate gyro bias automatically from every still period at address | SIM |
| SR-6 | M | Analysis runs on the device in ≤ 200 ms per swing | HW |
| SR-7 | M | No radio transmission while a swing is in progress (pause between trigger and finish) | HW |
| SR-8 | S | Analysis code is plain C++ (no heap use inside the loop) and mirrors the reference Python in the simulator, which serves as the test oracle | INS |
| SR-9 | M | **[v0.2]** 2-pose mount calibration (vertical club; face up). The result is stored per club. Analysis uses the calibrated mount | SIM, HW |
| SR-10 | M | **[v0.2]** Reconstruct clipped gyro samples (cross-axis method). Count samples that cannot be recovered; any such sample lowers confidence | SIM |
| SR-11 | M | **[v0.2]** Event timing: top = downswing onset (fit and extrapolate); takeaway = smooth-onset fit; impact = shock, with attitude propagated to the sub-sample impact instant | SIM |
| SR-12 | M | **[v0.3]** Clubhead speed: with the BMI270 on the shaft clamp, use the gyro model `v = ω × (L' + lever)` with a per-club lever (driver 0.143 m, 7-iron 0.131 m, wedge 0.138 m [A]). With a high-g IMU (Part 3), use the rigid-body method (strapdown sensor velocity + ω × r) | SIM |
| SR-13 | M | **[v0.3]** Impact = earliest of (a) accelerometer jump > 6 g/ms, (b) raw-gyro magnitude drop > 80 °/s per ms within ±10 ms of the return to address (putter: 0.6 g/ms, 3 °/s per ms). The return to address is the fallback (practice swing) | SIM |

### 5.5 Interface and data (IR / DR)
| ID | Pri | Requirement | Verify |
|----|-----|-------------|--------|
| IR-1 | M | The web app works on a phone at a driving range with no internet | HW |
| IR-2 | M | Web app shows the last swing (big numbers) plus session history | HW |
| IR-3 | S | Export a session (metrics CSV and raw-data CSV) | HW |
| DR-1 | M | Versioned swing record format (schema in §7.2) | INS |
| DR-2 | S | History kept across sessions (browser storage plus a device archive) | HW |

---

## 6. Firmware architecture (Part 1)

```
Core 1 (real-time)                      Core 0 (housekeeping)
┌──────────────────────────┐            ┌─────────────────────────────┐
│ imu_task  (prio high)    │  ring buf  │ analysis_task               │
│  every 10 ms:            │ (PSRAM,    │  wait for SWING_DONE        │
│   read FIFO length       │  8 s @     │  run metric pipeline        │
│   burst-read frames      │  1600 Hz)  │  write SwingRecord          │
│   timestamp + push       │ ─────────► │ ui_task: LCD + buttons      │
│ detector (state machine) │            │ comm_task: Wi-Fi/BLE push   │
│  IDLE→ADDRESS→SWING→DONE │            │ storage_task: LittleFS      │
└──────────────────────────┘            └─────────────────────────────┘
```

Detector state machine:
* `IDLE` → `ADDRESS`: still for 0.5 s (|ω| < 4 dps and ||a| − 1 g| < 0.05 g).
* `ADDRESS` → `SWING`: swing-axis rotation passes 15° (putter: 2°) and the rate
  passes 60 °/s.
* `SWING` → `DONE`: still again, or 3 s timeout.
* Reject the motion as a non-swing if the backswing is under 45° (putter
  under 3°) or the downswing never passes back through address.

Toolchain recommendation: **PlatformIO + Arduino framework + M5Unified**. This
is officially supported for the StickS3 [S1], and the BMI270 can be configured
directly through registers (or the Bosch API) for the FIFO and CRT. The
simulator's Python analysis is the **reference implementation**. The C++ port
must produce the same results on the recorded test vectors.

## 7. Data and communication

### 7.1 Metric pipeline (same in the simulator and the firmware)
1. Find the still window → gyro bias, gravity vector (starting attitude),
   shaft angle at address.
2. Integrate orientation (quaternion, bias-corrected gyro) from address to
   finish.
3. Swing axis = main rotation axis during the backswing. Signed swing angle and rate.
4. Events: takeaway, top, impact (shock, or return to the address angle), finish.
5. Metrics M1–M9, plus quality flags (saturation, data gaps, poor
   calibration).

### 7.2 Swing record (DR-1), JSON summary
```json
{ "schema": 1, "id": "2026-11-28T10:15:02Z-0042", "club": "driver", "hand": "R",
  "mode": "full", "fw": "0.1.0",
  "tempo": {"backswing_s": 0.84, "downswing_s": 0.29, "ratio": 2.90},
  "backswing_deg": 245, "impact": {"detected": true, "t_s": 2.913},
  "speed": {"club_peak_dps": 1710, "club_impact_dps": 1690, "head_mph": 84.1,
            "hand_mps": 6.1, "peak_before_impact_ms": 8},
  "face": {"rotation_at_impact_deg": 2.1, "closure_rate_dps": 980},
  "address": {"shaft_angle_deg": 48.5},
  "quality": {"gyro_saturated_ms": 0, "accel_saturated_ms": 3.1, "gaps": 0,
              "still_s": 1.2, "confidence": "high"} }
```
The raw data is binary: int16 × 6 per sample, plus a header (ODR calibration,
ranges, bias, mount) → CSV in the web app.

### 7.3 Transport options — **decision needed (see open questions)**
| Option | How | Pros | Cons |
|--------|-----|------|------|
| **A. Wi-Fi access point + web server on the stick** | Phone joins "GolfSense-xxxx", opens http://192.168.4.1. The app is served from the stick's flash; WebSocket push | Works on **iPhone and Android**, no internet or app install needed, fast transfer | ~1.5 h battery (§3.5); phone loses mobile internet while connected |
| **B. BLE + Web Bluetooth page** | The page (hosted online or saved as a PWA) connects over BLE | ~2–3× battery life, phone keeps internet | **iPhone Safari has no Web Bluetooth** (needs a third-party browser such as Bluefy) |
| C. Wi-Fi station + PC server | Stick joins home Wi-Fi and posts to a Python server | Best for development and the lab | Not usable at a driving range |

**[v0.3] Decision: B — BLE + Web Bluetooth.** The user's phone is Android,
where Chrome supports Web Bluetooth, so B's iPhone drawback doesn't apply. It
also gives 2–3× the battery life of A. The protocol is in
[03_interfaces.md](03_interfaces.md).

### 7.4 Web app (Part 1 minimum; Part 2 refines it)
* "Last swing" card: tempo ratio (big), backswing and downswing times, speed,
  face rotation, and a traffic-light quality badge.
* Session table plus simple trend charts (tempo and speed per swing number).
* Consistency: mean ± σ per metric. Part 2 will design how to show these
  intuitively.

---

## 8. Verification approach

1. **Virtual environment** (`sim/`): a Python simulator with a physics-based
   swing model (double pendulum in an inclined plane plus forearm roll),
   driven by the reference data in §3.3. A BMI270 model applies every
   datasheet error from §3.2 (range clipping, quantisation, noise, bias,
   scale, cross-axis, misalignment, ODR error, bandwidth, impact shock, FIFO
   gaps). The analysis pipeline runs on the simulated sensor output and is
   compared with the model's true values.
2. Scenario matrix: golfer level × club × mount × orientation × ODR ×
   CRT on/off × non-swing motions, with Monte-Carlo runs over swing variation
   and sensor errors.
3. **Hardware bring-up** (once the device is in hand):
   * HW-1: axis directions.
   * HW-2: static noise and bias against the datasheet.
   * **[v0.2] HW-2b:** hand tremor while holding a club at address (the
     simulator assumes 0.8 °/s rms; this sets the timing floor for putting).
   * HW-3: FIFO throughput at 1600 Hz while Wi-Fi is running.
   * HW-4: real swings compared with a launch monitor or high-speed phone video.
   * HW-5: battery life.
   * HW-6: mount retention under impact.
   * **[v0.2] HW-7:** impact signature at the grip (shock amplitude and
     frequency; the simulator uses assumed values). Includes practice swings
     and ground taps to confirm detector margins.
   * **[v0.2] HW-8:** real swings at 0°, 45° and 60° mount roll to confirm
     the best angle (the simulated optimum depends on the assumed face-roll
     timing).
4. **Requirement traceability**: every PR and FR has a named simulator test
   (see `sim/tests`) or HW test.

## 9. Risks and open questions

| # | Risk / question | Impact | Mitigation / owner |
|---|-----------------|--------|--------------------|
| R1 | Gyro saturation at ≥ ~93 mph (driver) | Speed and face values wrong for faster swings | **[v0.2] Reduced:** the 60° mount moves first clipping from 84 → 106 mph, reconstruction recovers part of the rest, and the flag covers the remainder. Fully solved only by the Part 3 IMU (no clipping up to 149 mph) |
| R2 | Accel saturation on the shaft clamp (chosen mount, ±16 g clips above ≈ 63 mph) | Rigid-body speed and hand speed unusable with the BMI270 | **[v0.3]** Speed from the gyro model (SR-12) plus launch-monitor calibration (FR-11); dual impact detector (SR-13); hand speed moved to Part 3. Fully solved by the LSM6DSV320X (±320 g) |
| R3 | Impact shock signature at the grip is not well documented | Impact detection thresholds | **[v0.3]** Dual detector with ≥ 2.5× margin in simulation; tune on HW-7 data |
| R4 | Axis directions inside the StickS3 not documented | Mount config | HW-1 |
| R5 | Battery life | Session length | BLE chosen (≈ 3–4.5 h estimated); measure in HW-5 |
| R6 | Real swings are not planar (the simulator uses a plane plus roll) | Optimistic simulation | Add a plane-shift variation; validate with HW-4 |
| R7 | **[v0.3]** The gyro-speed lever is a simulator value [A] | Speed bias on real swings | FR-11 calibration against a launch monitor; HW-4 |
| R8 | **[v0.3]** Shaft flex between the grip and the clamp | Small attitude error at the clamp | Butt section is stiff; check in HW-4/HW-8 |
| Q1 | Which phone(s) will be used? | Transport choice | **Answered: Android** → BLE + Web Bluetooth |
| Q2 | Is the M5StickS3 already in hand? | When HW tests can start | **Answered: not yet.** Continue in simulation |
| Q3 | Butt-end mount OK, or must it go on the shaft below the grip? | Mount design | **Answered: shaft clamp directly below the grip (commercial)** → v0.3 |
| Q4 | Right- or left-handed? | Default profiles | **Answered: right-handed for now** |
| Q5 | Accept the revised PR-7? | Putting spec | **Answered: approved** |

## 10. Part 3 preview (not in scope yet)
* IMU: **ST LSM6DSV320X** — gyro ±4000 dps, dual accelerometer ±16 g / ±320 g
  [S12]. It removes R1 and R2 and catches the impact shock without clipping.
  **[v0.3] For the shaft-clamp product, this (or an equivalent high-g IMU) is
  needed to meet the full spec.** In simulation on the same clamp: speed p95
  ≤ 2.9 % for every golfer up to long drive, hand speed available again. Face
  is ≤ 2.0° up to scratch; tour 2.5° is marginal.
* MCU: ESP32-S3 module, or a lower-power BLE SoC (nRF52/nRF54) if the camera
  is a separate unit.
* Camera at the ball: an ESP32-class camera cannot do high fps at high
  resolution. Impact needs ≥ 1000 fps for a few frames, so this is likely a
  separate high-speed camera module, or using the phone's slow-motion video
  triggered by the IMU impact time. To be studied.
* Mechanical: an expanding butt-end plug with a rubber collet (fits roughly
  0.58–0.62 in grip ends), plus a putter-grip adapter.

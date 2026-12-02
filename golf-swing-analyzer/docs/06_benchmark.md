# Benchmark — the SSE-GL1 brief against the StickS3 design (Parts 1 and 2)

| | |
|---|---|
| Document | 06 — Benchmark, audit and feasibility |
| Version | **v0.1** (desk work only: no StickS3 yet) |
| Date | 2026-11-30 |
| Brief | [`../../sse-gl1-update.md`](../../sse-gl1-update.md) (the user's, 2026-11-30). It uses Sony's Smart Golf Sensor SSE-GL1 as a functional benchmark |
| Scope | **Parts 1 and 2 only**: M5Stack StickS3, BMI270 on the internal I2C bus. Part 3 (own board, LSM6DSV320X, own clamp) is out of scope; none of the brief's StickS3 limits apply to it |
| Builds on | Design v0.3 ([01](01_design_requirements.md)), protocol v1 ([03](03_interfaces.md)), Part 2 v0.3 ([04](04_presentation_design.md)) |
| Code audited | Commit `0470865`, re-checked at `a63b59f` (no firmware change between them). Firmware v0.4.0 (`firmware/src/app_config.h`), M5Unified 0.3.0, NimBLE-Arduino 1.4.3, ArduinoJson 7.4.3, espressif32 6.12.0, all pinned in `firmware/platformio.ini` |
| Evidence | The brief's labels (§1): **Documented**, **Proposed**, **Observed**, **Unknown**. Code facts below come from reading the source at that commit. **Nothing here is Observed**: the StickS3 has not run yet. Values marked [A] are assumptions, as in [sources.md](sources.md) |

All file paths are relative to `golf-swing-analyzer/`.

---

## 1. Summary

* **Tempo, swing counting and repeatability** are built, run on the device and are
  accurate in simulation at every speed. They need real-data checks (Gates A, C, E),
  not new algorithms.
* **Speed and face angle** exist, but as estimates the brief would label differently: speed
  is a rotational proxy with a simulated lever [A], face is relative to address, and both are
  shown on every swing. Gates D, F and G decide how far they can be trusted.
* **Path, attack angle and a 3D trace** do not exist. On the shaft clamp the BMI270's ±16 g
  accelerometer clips above ≈ 63 mph (design R2), so sensor translation, which both need, is
  not observable in a full swing. Whether slow swings allow it is **Unknown** until Gate D.
* **The data path is the weak point**: the raw export loses time and counts (§2.6), there is no
  bench capture, and clipping is summarised in three numbers. That is what P0 (§6) fixes first.
* **Five points of the brief conflict with the current design** (§4). They are listed for the
  user; nothing has been changed for them.

## 2. Firmware audit (brief §3)

### 2.1 IMU driver
* **Class:** `Bmi270Fifo` in `firmware/src/imu_bmi270.{h,cpp}`, used through
  `using ImuDriver = Bmi270Fifo` in `firmware/src/board.h`. The `p3` build compiles
  `imu_lsm6dsv320x.cpp` instead (`build_src_filter` in `platformio.ini`).
* **Bus:** register reads and writes go straight through M5Unified's `M5.In_I2C` at 400 kHz,
  address 0x68 (`app::kImuAddr`, `app::kI2cHz`). No Bosch SensorAPI.
* **Initialisation:** the driver relies on `M5.begin()` (`firmware/src/board_sticks3.cpp`) to upload
  the BMI270 configuration blob. **Checked in the M5Unified 0.3.0 source (2026-11-30, after the
  first cloud build):** on the StickS3, `M5.begin()` calls `Imu.begin(&In_I2C)`, and
  `BMI270_Class::begin()` (`src/utility/imu/BMI270_Class.inl`) soft-resets the chip, turns
  advanced power save off, uploads `bmi270_config_file` through INIT_ADDR / INIT_DATA, sets
  INIT_CTRL = 1, and waits for INTERNAL_STATUS to become non-zero. It does not check for
  `init_ok` and ignores a timeout, so the driver's own INTERNAL_STATUS readback (P0) is the real
  check. It also probes for a BMM150 on the BMI270's aux interface, which leaves the aux I2C
  enabled; the FIFO does not include aux data (FIFO_CONFIG_1 bit 5 = 0).
* **One owner of the bus:** `imuTask` (core 1, priority 5, `firmware/src/main.cpp`) does all
  internal-I2C traffic: the FIFO every 4 ms, the keys through `board::pollKeys()` → `M5.update()`
  every 4th tick (~62 Hz), and the battery every 2500 ticks (~10 s). **Checked in the same
  source:** `M5.update()` never touches the IMU, and on the StickS3 it reads the two keys from
  GPIO 11 and 12, not over I2C. `IMU_Class` starts no task of its own. So the driver is the only
  owner of the IMU.

### 2.2 Configuration
Written by `Bmi270Fifo::begin()` (`firmware/src/imu_bmi270.cpp`). Register meanings are from
the BMI270 datasheet (sources.md S3, §5.2).

| Register | Value | Meaning | Read back? |
|----------|-------|---------|------------|
| CHIP_ID 0x00 | expects 0x24 | BMI270 present | yes (checked) |
| PWR_CONF 0x7C | 0x00 | advanced power save off (full-rate FIFO reads) | **no** |
| ACC_CONF 0x40 | 0xAC | 1600 Hz, bwp normal, filter performance mode | yes |
| ACC_RANGE 0x41 | 0x03 | ±16 g (2048 LSB/g) | yes |
| GYR_CONF 0x42 | 0xEC | 1600 Hz, bwp normal, noise and filter performance | yes |
| GYR_RANGE 0x43 | 0x00 | ±2000 dps (16.384 LSB/dps) | yes |
| FIFO_CONFIG_0 0x48 | 0x00 | keep writing when full; no sensortime frame | **no** |
| FIFO_CONFIG_1 0x49 | 0xD0 | gyro + accel in the FIFO, header mode | **no** |
| PWR_CTRL 0x7D | 0x0E | accel, gyro and temperature sensor on | **no** |
| CMD 0x7E | 0xB0 | FIFO flush | — |
| ERR_REG 0x02 | bits 0–4 must be 0 | no fatal or internal error | yes (checked) |

* The readback covers 0x40–0x43 and ERR_REG only. A mismatch stops the firmware on the error
  screen ("BMI270 configuration rejected").
* Not read at all: INTERNAL_STATUS (0x21), which reports whether the configuration blob loaded,
  and the temperature registers, although the temperature sensor is switched on. The brief wants
  the full readback in the metadata (`actual_register_config`) and temperature next to the gyro
  bias (§7.1). Both are P0 step a; the INTERNAL_STATUS field values must be checked against the
  datasheet first.
* Units and axes: raw int16 counts, gyro then accel, sensor axes (FIFO payload order,
  datasheet §4.7.1). No axis remapping in the driver. The mount rotation `R_cs` maps sensor
  axes to club axes in the analyser (`firmware/lib/swing_core/swing_core.h`).

### 2.3 Timing and FIFO
* **Polling, no interrupt:** the IMU interrupt goes through the PMIC (design §3.7), so `imuTask`
  reads FIFO_LENGTH and then the FIFO every 4 ms (`vTaskDelayUntil`, `app::kImuPollMs`). At
  1600 Hz and 13 B per frame that is ≈ 83 B per poll; the 2 KB FIFO would hold 98 ms (design §3.6).
* **Sample index:** each regular frame gets `k`, and a skip frame advances `k` by the number of
  frames lost (`Bmi270Fifo::poll`). So FIFO overruns show up as gaps.
* **Timestamps:** sample time = k / measured ODR. The ODR is measured as
  (k − k₀) / (esp_timer time since `begin()`) once 2 s have passed (SR-4). **There are no
  per-sample or per-poll timestamps and no sensortime frames.** Poll jitter, the FIFO fill level
  and the delay of each read are not recorded.
* **Silent loss (new in this audit):** `poll()` returns 0 without counting when an I2C read fails.
  If a FIFO_DATA read fails, or the parser resyncs past unknown bytes, those frames are lost and
  `k` does not advance. Every later sample then comes too early, and the loss also biases the
  measured ODR low. Gate A must count both (P0 step a).
* **Status fields:** `status` carries `odr_meas` and `skipped` (FIFO frames lost)
  (`sendStatus()` in `main.cpp`). Not reported: I2C read failures, FIFO high-water mark, longest
  poll interval, and `g_windows_dropped` (windows thrown away because the analysis was still
  busy).

### 2.4 Capture and analysis
* **Segmentation** (`firmware/lib/swing_core/swing_capture.*`): Idle → Address (quiet ≥ 0.6 s) →
  Motion. A window is 1.5 s before the motion (or from the start of the address), the motion,
  and the 0.4 s of stillness that ends it. Motions longer than 6 s (`app::kMaxMotionS`) or
  peaking below 25 dps are dropped. A gap breaks a stillness run. The ring holds 13 600 samples
  (8.5 s).
* **Analysis** (`firmware/lib/swing_core/swing_core.*`) is a 1:1 port of
  `sim/swingsim/analysis.py`, checked against it on 14 recordings (`sim/compare_cpp.py`):
  * address window: up to 1 s of still data ending 30 ms before the motion; gyro bias and the
    gravity direction from its mean (SR-5);
  * attitude: gyro-only quaternion integration from address, with the measured sample times. No
    accelerometer correction during the swing (the brief's §7.3 baseline; no fusion variant);
  * events (SR-11): takeaway by an onset fit, top by a downswing-onset fit, impact by the dual
    detector (SR-13), fallback "return through the address angle" for practice swings;
  * tempo = (top − takeaway) / (impact − top). `impact` in the record says whether the impact
    was real or the fallback, as the brief asks;
  * speed by the ω model (SR-12), face angle relative to the address face, closure rate, shaft
    angle at address, backswing angle;
  * rejection reasons: backswing < 45°, never returned through address, downswing peak
    < 300 dps, event order, timing out of range. They go to the serial log only.
* `swing_capture` and `swing_core` are shared with the `p3` build.

### 2.5 Clipping and quality
* **Flag:** a sample is flagged when any axis reaches 99.9 % of full scale, i.e. |count| ≥ 32 736
  (`Analyzer::analyze`). One flag for the three gyro axes and one for the three accel axes.
* **Totals:** `gyro_sat_ms`, `gyro_unrec_ms` and `acc_sat_ms`, counted **from takeaway to the
  sample before impact only**. Nothing is counted at address or after impact.
* **Missing** (brief §6.2): a near-rail warning (95–98 %), per-axis and per-sign counts, the
  longest run, clipping by phase, and clipping after impact.
* **SR-10:** clipped gyro samples are rebuilt by the cross-axis method. Only samples it cannot
  rebuild (`gbad`) lower the confidence; rebuilt ones keep High (conflict 2, §4).
* **Confidence** (end of `Analyzer::segment`): Low if any unrecovered gyro sample or any gap falls
  in the segment; Medium if the accelerometer clipped and the rigid-body speed is in use (never
  on the StickS3, where `kSpeedRigid = false`); Medium if the address was shorter than 0.6 s.
  The app shows Low as "Low: sensor limit" (`web/app.js`, `CONF`), and the device draws Low
  speed and face grey with "~" (`firmware/src/ui.cpp`).

### 2.6 Raw export (a bug)
* `{"c":"raw","id":…}` (`handleCommand` in `main.cpp`) sends the **last analysed swing only**
  (`g_last_s`), as int16 × 6 counts, with `n`, `fs`, `lsb_g` and `lsb_a`. It sends no `k`, no gap
  list and no absolute start index. `swing_capture` makes `k` relative to the window, so the
  absolute index is not even passed on.
* `g_last_s` is only updated for accepted swings. **Rejected motions are never exportable** (new
  in this audit), though the brief wants every attempted swing kept and accounted for (§11, §12).
* The app (`handleBinary` in `web/app.js`) writes `t_s` = i / fs and converts to dps and g. So a
  FIFO gap inside the window shifts the time of every later sample, and the raw counts and clip
  flags are lost.

### 2.7 Storage, mount, club profiles
* **Device log:** LittleFS, `/swings.jsonl`, rotated to `/swings.1.jsonl` past 512 kB
  (`firmware/src/store.cpp`). Records are schema 1 (`firmware/lib/swing_core/swing_json.cpp`,
  [03 §5](03_interfaces.md)). A record has no event times, firmware or algorithm version, ODR
  or calibration id. Doc 03's example showed `speed.hand_mps`, which the firmware has not
  written since v0.3 (hand speed moved to Part 3); the example was fixed with the P0 protocol
  changes.
* **App:** history in IndexedDB, Now / Session / Progress tabs, metrics CSV export (`exportCsv` in
  `web/app.js`).
* **Mount:** the 2-pose calibration stores `R_cs` per club (SR-9, `calibratedMount` in
  `swing_core.cpp`). The lever arm and the mount offsets are design values, not measurements:
  roll 60°, 13 mm from the shaft axis, 0.205 m below the hands (`app_config.h`).
* **Club profiles:** driver / 7-iron / wedge / putter with a length and a speed lever
  (`app::kClubs`), all [A]. The app can re-fit the lever from launch-monitor speeds (FR-11,
  `lever` command). There is no measured sensor-to-head vector, shaft offset or alignment
  version (brief §5.2).
* **Address check:** gyro < 8 dps and |a| within 0.08 g of 1 g, for ≥ 0.4 s in the analyser
  (0.2 s centred window) and ≥ 0.6 s in capture. The brief proposes < 5 dps and 0.1 g for
  0.5–1 s. Tune both from recordings (HW-2b).

### 2.8 Not implemented
* six-face accelerometer calibration (brief §7.1);
* gyro CRT (SR-3, deferred: it needs the Bosch SensorAPI download handshake);
* microphone impact cue (the StickS3 has one; nothing in `firmware/src` uses it);
* phone-video sync (the device clock is set to 1 s by the `time` command);
* strike and result labels (`impact` is a boolean; the Part 2 self-check asks only good / off);
* a bench capture mode and a host report tool.

## 3. Feasibility matrix

"Tier" is the brief's initial confidence (§4), an engineering judgement and not a test result.
Gates are the brief's (§12); HW tests are design §8.

| Output (Sony benchmark) | Tier | What exists today | Gap | Gate / measurement |
|---|---|---|---|---|
| **Swing counting and comparisons** | High | Automatic detection (`lib/swing_core/swing_capture.*`, `swing_core.cpp`); swing id and device log (`src/store.*`); history, session stats, zone gauge of the last 10, Progress tab, metrics CSV (`web/app.js`) | Rejected motions are neither counted nor kept; no labels (ball / ground / dry, result); comparisons use mean ± SD per club, not the user's confirmed good shots | **C** (detection ≥ 90 %, false starts), **E**, **H** (capture rate); HW-4 |
| **Tempo** | High | SR-11 events and tempo (`swing_core.cpp`, reference `sim/swingsim/analysis.py`); `tempo.back_s/down_s/ratio` and `impact` (real or virtual) in the record; simulated ratio error ±0.02 p95 at every speed (design §4) | Event times and algorithm version not in the record; no check against video; timing depends on k / fs, which silent losses break (§2.3) | **A** (fresh rate, gaps), **C** (event timing ≤ 20 ms vs video), **E** (tempo error ≤ 0.2); HW-2b, HW-4 |
| Acceleration and angular-rate profiles (supports everything) | High | Raw window of the last swing over BLE (`main.cpp` `raw`); app CSV (`web/app.js` `handleBinary`) | The export bug (§2.6); no bench capture; per-axis clipping not reported; no axis or six-face calibration | **A**, **B**, **D**; HW-1, HW-2, HW-3 |
| Shaft orientation at address | Moderate–high | `address.shaft_deg` from gravity (M8; ≤ 2.3° p95 in the v0.2 simulation); mount `R_cs` per club (SR-9) | Axis directions and accel offsets unmeasured; remount repeatability unknown | **B** (six-face, remounts ≤ 2°); HW-1, HW-6 |
| Impact candidate, strike vs dry swing | Moderate | Dual detector SR-13 (accel jump or raw-gyro drop), `impact` flag; fallback to the return through address | Thresholds are simulator values (R3); ground strike counts as impact; no labels (conflict 5); no microphone cue | **C** (confusion matrix with video / audio labels); HW-7 |
| Repeatability, relative angular motion | High–moderate | Session SD, zones and streaks (Part 2, `lib/swing_core/feedback.*`, `web/feedback.js`), backswing angle, peak club rate and its timing | Mount repeatability and phase-aligned profile comparison not available | **B**, **E**; HW-6 |
| **Face angle** (relative to address) | Moderate–low | Face angle, twist and closure rate from the integrated attitude (`swing_core.cpp`); + = open, mirrored for left-handers; ≤ 1.5° p95 in simulation inside the valid range (design §4) | Shown for every impact swing with no "experimental" label (conflict 4); rebuilt gyro samples keep High (conflict 2); no target-line input; never compared with a launch monitor | **B**, **D** (clipping in the downswing), **G** (≤ 3° MAE vs launch monitor); HW-4, HW-8 |
| **Clubhead speed** | Moderate–low | ω model `v = ω⊥ · (L' + lever)` (SR-12) with a per-club lever [A] (`app_config.h` `kClubs`); lever re-fit from launch-monitor speeds (FR-11, `web/app.js`); rigid-body speed computed but unusable (accel clips above ≈ 63 mph, R2) | Labelled `head_mph`, not a proxy (conflict 3); never compared with radar; gyro clips from ≈ 93 mph driver (R1) | **D**, **F** (≤ 3 m/s MAE vs radar, held out); FR-11, HW-4 |
| **Horizontal swing path** | Low | Nothing (design §4: "experimental trend" at most) | Needs sensor translation, which the clipping accelerometer cannot give on the clamp, plus a target-line reference | **D** decides whether any swing speed leaves the accelerometer unclipped; then **G**. Likely unavailable on the StickS3 (Unknown) |
| **Attack angle** | Low | Nothing | As path | **D**, **G**; Unknown |
| **3D swing trace** | Low (orientation-only: moderate) | Attitude quaternion inside the analyser, not exported; backswing angle | No orientation export or view. Brief §9.3 tier 1 (phase timeline, profiles, clip warnings) needs only P0 data; tier 2 (orientation-only, labelled illustrative) needs the attitude exported; translation as path | **A**, **B**, **D** |
| **Video review** | — (phone) | Nothing; device clock set to 1 s | Phone recording with a common sync event (impact or audio); per-sample device times | **C**, **E** (video labels); optional |
| Absolute 3D head trajectory | Low | Nothing | Needs external position constraints | Out of scope for now |
| Ball flight, spin, carry, strike location | Unsupported by an IMU | Nothing | Only as user, radar or launch-monitor inputs | Labels in **C**, **F**, **G** |

## 4. Conflicts between the brief and the current design

These go to the user (WORKLOG, open questions). **Nothing has been changed for them.**

| # | Brief | Current design | Proposal (not applied) |
|---|-------|----------------|------------------------|
| 1 | **ODR:** start at 400 Hz, test 200 and 800 Hz (§6.1) | 1600 Hz for both sensors (SR-1; `app::kOdrNominal`, ACC_CONF / GYR_CONF in `imu_bmi270.cpp`). In simulation, 800 and 400 Hz raised the face and impact-time errors (iteration log F5) | Keep 1600 Hz for swings. The P0 bench mode measures 200 / 400 / 800 / 1600 Hz for Gate A, so the choice rests on data |
| 2 | **Reconstructed peaks** are not ground truth (§6.2) | SR-10's rebuilt gyro samples keep High confidence; only unrecoverable ones lower it (`swing_core.cpp`) | Cap the confidence at Medium when rebuilt samples fall in the downswing. This changes shared `swing_core` (Python and C++, also used by `p3`) |
| 3 | **Speed** is a rotational proxy until radar calibration (§9.1, Gate F) | Shown as clubhead speed `head_mph`, from the ω model with a simulated lever [A] (SR-12) | Show it as "est." until the club has its FR-11 calibration |
| 4 | **Face angle** stays experimental until checked against a launch monitor (Gate G) | Shown for every swing with an impact | Mark it experimental (or hide it behind "details") until Gate G passes for that club |
| 5 | **Impact labels:** `ball_strike_confirmed`, `ground_contact`, `dry_swing`, `impact_candidate`, `unknown` (§8) | `impact: true/false`: true means a shock was detected, which could be the ground | Add the labels to the record (protocol change) and a user tag after the swing; keep `impact` for compatibility |

## 5. Missing real-world measurements

### 5.1 Gates and hardware tests

| Brief gate | Design HW tests and checks | What it settles |
|---|---|---|
| **A** acquisition | HW-3 (FIFO throughput with the radio on); README checks 1–3 (config blob and readback, FIFO burst reads, `odr_meas`); SR-6 (analysis time) | Correct configuration; fresh rate, jitter, gaps, loss < 1 % |
| **B** calibration | HW-1 (axes), HW-2 (noise, bias), SR-9 (mount calibration); new: six-face accel calibration, remount repeatability | Signs, offsets, scales, mount orientation within 2° |
| **C** events | HW-2b (tremor at address), HW-4 (vs phone video), HW-7 (impact signature, practice swings, ground taps) | Detection rate, false starts, event timing, strike labels |
| **D** dynamic range | HW-4, HW-8 (clipping at 0° / 45° / 60° roll); design R1, R2 | Clipping by axis, sign and phase; which outputs must be withheld |
| **E** tempo and repeatability | HW-4 (video), PR-1 | Tempo error and spread across sessions |
| **F** speed | FR-11, HW-4 (launch monitor or radar); design R7 | Lever per club, bias, MAE |
| **G** direction | HW-4 against a club-data launch monitor; PR-4 | Face (and path / attack, if ever available) error |
| **H** field use | HW-5 (battery), HW-6 (retention), HW-3 over BLE; P2-N3 (screen outdoors) | Runtime, lost frames, capture rate, mount integrity |

### 5.2 Measurements still missing

Every value the code uses today is a datasheet number or a simulator assumption. The tool
column says what will capture it: P0 is §6.

| # | Measurement | Used today (file) | Gate | HW test | Captured by |
|---|---|---|---|---|---|
| R-1 | Full register readback, including INTERNAL_STATUS (config blob loaded) | readback of 0x40–0x43 + ERR_REG (`imu_bmi270.cpp`) | A | README 1 | P0 a |
| R-2 | Fresh sample rate, poll jitter, FIFO high-water, gaps and loss at 200 / 400 / 800 / 1600 Hz; with BLE, screen and (later) microphone, separately and together | ODR ±1.7 % datasheet; 47 % I2C load estimate (design §3.6) | A | HW-3, README 2–3 | P0 a, b, d |
| R-3 | Static noise, gyro bias and its drift over a session and with temperature | datasheet (design §3.2) | A, B | HW-2 | P0 b, d |
| R-4 | Hand tremor at address; address thresholds | 0.8 °/s rms [A]; 8 dps / 0.08 g (`swing_capture.h`, `swing_core.h`) | C | HW-2b | P0 c, d |
| R-5 | Sensor axes against the case. **M5Stack's diagram [S15] (2026-12-02): X along the long axis, toward the USB end**, so the nominal mount's Y = shaft is wrong for the StickS3 (doc 07 §4); confirm on the stick | nominal mount: sensor Y = shaft (`swing_core.cpp` `nominalMount`) | B | HW-1 | P0 b |
| R-6 | Six-face accel offsets, scales and residuals | none (datasheet ±20 mg, ±0.4 %) | B | new | P0 b, d |
| R-7 | Mount: mass of device + cradle + fasteners; offset from the shaft axis; position below the grip; roll; repeatability after remounting; slip | 13 mm, 0.205 m, 60° (`app_config.h`) [A]; HR-2 ≤ 35 g. The printable cradle (doc 07) models 32.7 g, the IMU ≈ 20 mm from the axis, ≈ 0.22 m below the hands | B, H | HW-6, HW-8 | ruler and scale; P0 b for the remounts |
| R-8 | Club geometry: sensor-to-head vector per club | lengths and levers (`app_config.h` `kClubs`) [A] | F | — | tape measure, then FR-11 |
| R-9 | Clipping by axis, sign, phase and longest run at rising speeds, 7-iron and driver | simulator: gyro clips ≥ ≈ 93 mph driver, accel ≥ ≈ 63 mph (R1, R2) | D | HW-4, HW-8 | P0 c, d |
| R-10 | Impact signature: ball vs mat / ground vs dry swing | SR-13 thresholds 6 g/ms, 80 °/s per ms [A] | C | HW-7 | P0 c, d + labels |
| R-11 | Event times against video; detection rate; false starts on waggles | simulator only | C, E | HW-4 | P0 c + phone video |
| R-12 | Tempo error on held-out swings | ±0.02 p95 in simulation | E | HW-4 | P0 c, d + video |
| R-13 | Speed against radar or a launch monitor | levers 0.143 / 0.131 / 0.138 m [A] | F | FR-11, HW-4 | app's FR-11 panel |
| R-14 | Face (path, attack) against a club-data launch monitor | simulator only | G | HW-4 | swing records + launch-monitor log |
| R-15 | Battery life, BLE loss, capture success rate in the field | 3–4.5 h estimate (design R5) | H | HW-5 | `status` counters (P0 a) |
| R-16 | Analysis time per swing on the device | none | A | README 5 (SR-6) | serial log (exists) |
| R-17 | High-rate gyro scale accuracy | datasheet ±2 % (no CRT) | B | — | needs a rate table: **Unknown**, not planned |

## 6. What P0 adds (WORKLOG step 3)

P0 is the brief's first priority (§13): known ranges, stable timestamps, raw export, loss and
clipping diagnostics. It changes the StickS3 path only; the `p3` build must keep compiling and
behave as before.

| Step | Change | Closes |
|---|---|---|
| a | `imu_bmi270.*`: read back every configuration register (incl. FIFO_CONFIG_0/1, PWR_CTRL, PWR_CONF); count I2C read failures and lost bytes, the FIFO high-water mark and the longest poll interval; report them in `status`; selectable ODR 200–1600 Hz for bench runs only (default stays 1600 Hz) | §2.2, §2.3; R-1, R-2 |
| b | Serial command `bench <hz> <seconds>`: pause swing capture, record raw frames plus one record per poll (esp_timer µs, FIFO bytes, frames, k) to PSRAM, restore 1600 Hz, dump framed text with a CRC32 | Gates A, B, D on the bench; R-2, R-3, R-5, R-6 |
| c | Raw swing export keeps time: `raw_begin` gains `k0` and the gap list; the app writes the brief's CSV (raw counts, clip flags, times from k and fs) plus a metadata JSON | §2.6; R-9 to R-12 |
| d | Host tool `sim/raw_report.py`: rate, jitter, gaps, per-axis clipping and near-rail by sign and phase, plots, optional six-face fit; pytest on synthetic data, labelled synthetic | Gate A–D reports |

Rejected motions stay unexportable after P0 (the last accepted swing only). Keeping them needs
a second buffer in PSRAM; that is a P1 item.

**Status (2026-11-30): a–d written.** The protocol is in [03 §3.1 and §7](03_interfaces.md).
`raw_begin` also carries the mount rotation, calibration flag and speed lever the analysis used,
so the export fills the brief's `R_club_sensor` and `raw_report.py` re-analyses with the
device's mount. Checks: `pytest sim/tests` 56 pass (the BMI270 host test and seven synthetic
report tests among them); `compare_cpp.py --float --capture` all match; `web/dev/tests.html`
13 of 13. Both firmwares build with PlatformIO (§7). For `p3`, the preprocessed `main.cpp`
differs from before only by the unused `SwingCapture::windowK0()` accessor and two buffer
declarations of the same size, and the built image differs by 4 bytes of code.

## 7. Open items for this document
* Both builds now compile with P0 (2026-11-30, in a cloud environment that allows the
  PlatformIO registry): `sticks3` 941.2 kB flash / 38.9 kB RAM; `p3` 766.7 kB / 34.5 kB, the
  same sections as before P0 except 4 bytes of code (the `windowK0()` store). The M5Unified
  questions of §2.1 are answered there.
* Every Gate A–H measurement (§5.2) waits for the StickS3.
* Conflicts 1–5 (§4): the user's decision.

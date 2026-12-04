# GolfSense firmware — v0.4 (M5Stack StickS3 and the GolfSense product board)

The unit is clamped **on the shaft directly below the grip** and talks to the web app
over **Bluetooth LE**. One source tree builds for two boards:

| PlatformIO env | Board | IMU | Flash / static RAM |
|----------------|-------|-----|--------------------|
| `sticks3` (default) | M5Stack StickS3 (development). **Two modes** (`src/app_mode.h`, docs/03 §6.1): **Swing** (the GolfSense app) and **Experiment** (the raw recorder of `docs/10_experiment.md`); the side key pressed twice switches. Flash layout `partitions_sticks3.csv` (2 MB program, ~6 MB LittleFS) | BMI270 at 1.6 kHz, I2C; Experiment mode also the microphone at 16 kHz | 1,019.6 kB / 62.3 kB |
| `p3` | GolfSense product board (`docs/05_product_design.md`, netlist `hw/design.py`) | LSM6DSV320X at 1.92 kHz, SPI (8 MHz; 10 MHz max per DS14623) | 768.1 kB / 34.6 kB |

Board differences live in `src/board.h` (`board_sticks3.cpp`, `board_p3.cpp`),
`src/app_config.h` (rates, scales, buffers, mount) and `src/display.h`; the rest is shared.

## Status
* **Both builds compile** (PlatformIO, 2026-11-29). Large buffers are allocated in PSRAM at
  boot. On the product board they measure 1.64 MB of 2 MB (`test_host/p3_memory_test.cpp`).
* **Product-board IMU path tested on the PC.** The FIFO assembler (grouping by tag counter,
  low-g/high-g merge) has a host test, `test_host/lsm6_fifo_test.cpp`; it runs in
  `pytest sim/tests`.
* **The analysis code is verified on the PC** against the Python reference: 14
  simulated recordings, double and float builds, and the streaming capture path
  (`python sim/compare_cpp.py [--float] [--capture]`).
* **Not yet run on hardware** (no StickS3 yet). The device-specific parts below
  are written from the datasheet and library docs, and are the first things to
  check (design doc §8, HW tests).
* **P0 capture tooling (2026-11-30, StickS3 only; `docs/06_benchmark.md` §6): builds**
  (`sticks3` 941.2 kB flash / 38.9 kB RAM). Its pure parts have a host test
  (`test_host/bmi270_test.cpp`). The `p3` build is unchanged: every P0 change sits behind
  `GS_P0` in `main.cpp` or in headers only the StickS3 build includes (`p3`: 766.7 kB / 34.5 kB,
  4 bytes of code more than before P0).

* **Lifecycle capture (2026-12-03, StickS3 only; `docs/09_g32_review.md` §5 A–D): builds,
  not yet run on the stick.** `lib/swing_core/lifecycle.*` is a 1:1 port of
  `sim/swingsim/lifecycle.py`, checked on 21 seeded scenarios (`python sim/compare_lifecycle.py
  [--float]`). No still address is needed; every captured motion gets a schema-2 record
  (docs/03 §5.1); motions that are not swings are shown and sent as rejects with the reason;
  manual recording; the StickS3 default mount (IMU X along the shaft). Thresholds are G3.2's
  proposals (`lc-0.1`), to be tuned on real traces; `lc-0.2` (2026-12-04) set three from the
  user's recorded practice swings (docs/10 §11.3: window end `follow` 2 s after the downswing,
  "Ready" under 30 °/s, zero gyro bias at a moving address) and the StickS3's nominal roll to
  270° (`app_config.h`). `p3` keeps the v0.3 still-address capture
  and its behaviour (its code grew 1.4 kB: the shared screen code has the new branches).
* **On the stick (2026-12-03): it ran, and reset after each swing.** Cause: the onset fits'
  `pow()` on doubles (no double FPU) pushed the analysis past the 5 s task watchdog. Fixed
  (`39f8089`): multiplications; StickS3 analysis task at idle priority; boot log and `hello` give
  the reset reason (`rst`). Waiting for the user's test.
* **3D view (2026-12-03, StickS3, docs/09 step F):** after each swing record the stick sends the
  club's orientation trace (`{"t":"trace"}`, docs/03 §5.2; `Analyzer::clubTrace`, checked against
  Python by `sim/compare_lifecycle.py`). The app draws it under the swing result.

* **Experiment step 1 (2026-12-04, StickS3 only; `docs/10_experiment.md`): ran on the stick
  (five recordings, docs/10 §11).** `src/exp/exp_main.cpp`: button A starts a red/red/green
  countdown and records the BMI270 FIFO, the microphone (M5.Mic at unity gain, codec ADC 0 dB),
  IMU and chip temperature, battery, VBUS, charging and button events until A again (20 s cap),
  then saves `/rNNNN.gsx` on LittleFS. Format, transfer framing and the countdown sequencer:
  `src/exp/exp_format.h` (host test `test_host/exp_test.cpp`).
* **Two modes (2026-12-04, StickS3 only):** the recorder, first a firmware of its own (env
  `sticks3_exp`), is now the **Experiment mode** of `sticks3`, next to the **Swing mode**
  (`main.cpp`). `src/app_mode.cpp` holds Arduino's `setup()`/`loop()`: it reads the mode from NVS
  and runs `swingSetup/swingLoop` or `experimentSetup/experimentLoop`. A double press of KEY2
  (`src/double_click.h`, host test `test_host/keys_test.cpp`) saves the other mode and restarts,
  so each mode sets up the hardware as it did alone. Not yet run on the stick. `p3`: code bytes
  unchanged (its `setup()`/`loop()` stay in `main.cpp`).

## Build and flash
First time with a StickS3: follow [docs/08_bringup.md](../docs/08_bringup.md) (flashing from Chrome
without PlatformIO, the app, the first checks).

```powershell
pip install platformio
cd firmware
pio run                 # build the StickS3 firmware
pio run -e p3           # build the product-board firmware
pio run -t upload       # flash over USB-C (hold the power key until the green LED blinks for download mode, if needed)
pio device monitor      # serial log at 115200
```
If the project sits in a very deep folder, Windows' 260-character path limit
can break the build. Set `PLATFORMIO_WORKSPACE_DIR=C:\pio\golfsense` first.

## Using it
1. Power on. The StickS3 shows "Ready" (the product board: "Hold still" until it is still).
2. **Calibrate the mount once per club** (SR-9): hold KEY1 (front) for 1 s.
   * Step 1: club vertical, grip up, still for 2 s.
   * Hold KEY1 again, then step 2: club lying flat, face up, still for 2 s.

   The app's "Mount calibration" card does the same.
3. Address the ball and swing (StickS3: a still address helps but is not required; the
   product board needs about a second of stillness, "Ready"). About 0.5 s after the finish
   the screen shows:
   * the verdict ("In the zone" or one cue such as "Slower takeaway");
   * the tempo ratio, speed and face angle;
   * the tempo zone gauge with the last 10 swings.

   The feedback mode (every swing / learning / self-check) is set in the app's
   Setup tab (docs/04_presentation_design.md §4.3).

   StickS3 only: a half swing shows "Partial swing" (tempo only, not counted); a motion that
   was not a swing shows "No swing" with the reason (docs/03 §6). Manual recording: the app's
   Setup → "Record 5 s", or `rec 5` on the serial port.

| Button | Short press | Hold 1 s | Press twice |
|--------|-------------|----------|-------------|
| KEY1 (front) | next club (driver → 7-iron → wedge → putter); **good** while "How did it feel?" is shown | mount calibration | — |
| KEY2 (side) | last swing ↔ session summary; **off** while "How did it feel?" is shown (StickS3: after 0.5 s, waiting for a second press) | full ↔ putt mode | StickS3: **Experiment mode** (restarts; docs/03 §6.1) |

In Experiment mode (StickS3): KEY1 records (red, red, green, swing, KEY1 again); KEY2 twice while
idle goes back to the Swing mode. Recordings are downloaded over USB with `web/experiment.html`
(`docs/10_experiment.md`).

## Structure
| Path | Role |
|------|------|
| `lib/swing_core/swing_core.*` | Analysis: 1:1 port of `sim/swingsim/analysis.py` (portable C++17) |
| `lib/swing_core/swing_capture.*` | Online segmentation of the live stream into swing windows (portable; `p3`) |
| `lib/swing_core/lifecycle.*` | [StickS3] Lifecycle detector (G3.2 §3): online capture without a still address, then `analyzeWindow` (class, events with confidence, metrics with status). 1:1 port of `sim/swingsim/lifecycle.py` |
| `lib/swing_core/lifecycle_json.cpp` | [StickS3] Swing and reject records, schema 2 (docs/03 §5.1) |
| `lib/swing_core/swing_json.*` | Swing record (schema 1), with the zone verdict |
| `lib/swing_core/feedback.*` | Zones and the one-cue verdict (Part 2 v0.3, coverage zones). Twin of `web/feedback.js` |
| `src/imu_bmi270.*` | BMI270 at 1600 Hz, ±2000 dps / ±16 g, FIFO header mode, sample-rate calibration (SR-4); [P0] full register readback, I2C / FIFO counters, bench rates 200–1600 Hz |
| `src/bmi270_fifo.h` | [P0] Pure BMI270 parts (header-only, host-tested): registers, ODR codes, FIFO parser, readback check |
| `src/bench_dump.h` | [P0] Bench dump lines and CRC32 (docs/03 §7); parsed by `sim/raw_report.py` |
| `src/ble_link.*` | NimBLE GATT server, framing (docs/03_interfaces.md) |
| `src/store.*` | LittleFS: settings, per-club mount calibration, speed lever and zones, feedback mode, swing log |
| `src/ui.*` | Screen (landscape 240 × 135). Twin of `web/dev/device_ui.js`; checked pixel-exact in `web/dev/device.html` |
| `src/main.cpp` | Tasks: IMU (core 1, every 4 ms, also owns all internal-I2C traffic), analysis (core 0), main loop (keys, self-check question, screen) |
| `test_host/` | PC test programs: analysis vectors (`main.cpp`), zone logic (`feedback_main.cpp`), screen draw calls (`ui_main.cpp` with `fake_m5/`), [P0] BMI270 parser and bench dump (`bmi270_test.cpp`), lifecycle windows and records (`lifecycle_main.cpp`, run by `sim/compare_lifecycle.py`) |

## Bench runs over USB (P0, StickS3)
Open the serial monitor (`pio device monitor`) and type a command (docs/03_interfaces.md §7):

| Command | Effect |
|---------|--------|
| `bench <hz> <seconds>` | 200, 400, 800 or 1600 Hz for 1–60 s. Swing capture pauses; the raw frames and one record per FIFO poll go to PSRAM; 1600 Hz is restored; the run is dumped as text with a CRC32 |
| `rec <seconds>` | Manual recording: the 1.5 s pre-roll plus 1–8 s, analysed and sent like any window |
| `regs` | The last register readback |

Simplest: `python sim/bench_capture.py --port COMx bench 1600 30` sends the command, saves the dump
under `logs/`, checks the CRC and prints the report. By hand: save the monitor output to a file,
then:
```bash
python sim/raw_report.py bench bench.log --out reports/bench
```
Raw swing exports from the app's Setup tab (CSV + JSON): `python sim/raw_report.py swing <csv>`.
Six still poses for the accelerometer calibration: `python sim/raw_report.py sixface <log>`.
The `status` message also carries `i2c_err`, `junk`, `fifo_hwm`, `poll_max_ms`, `win_drop`,
`cfg_ok` and `imu_init`.

## To check first on hardware
| # | Item | Why |
|---|------|-----|
| 1 | The BMI270 config blob loaded and our register writes read back: the boot log line "BMI270 readback ok … (INTERNAL_STATUS 1)", or `regs`. Check the INTERNAL_STATUS code against the datasheet | M5Unified 0.3.0 uploads the blob but only waits for INTERNAL_STATUS ≠ 0 (docs/06 §2.1) |
| 2 | FIFO burst reads of up to 2 KB over `M5.In_I2C.readRegister`, and the partial-frame carry-over | HW-3; if reads are limited, read in chunks |
| 3 | `odr_meas` in the status message ≈ 1600 ± 27 Hz; `bench 1600 30` with BLE connected: loss < 1 %, `i2c_err` and `junk` 0 (`raw_report.py bench`) | SR-4 calibration working; Gate A |
| 4 | Sensor axes vs the case (HW-1); mount calibration removes the need to know them | Nominal mount assumes Y = shaft, but M5Stack's diagram puts X along the stick (docs/07 §4): calibrate each club (SR-9) before trusting any metric, tempo included (simulation: tempo p95 ±2.6 uncalibrated, ±0.02 calibrated) |
| 5 | Analysis time per swing in the serial log (SR-6, ≤ 200 ms) | The FPU is single precision; much of the analysis is double (software). A reset after each swing was the task watchdog (fixed in `39f8089`); `hello`'s `rst` and the boot log say why the stick last restarted |
| 6 | Speed lever against a launch monitor (FR-11, the app has a panel) and the impact thresholds (HW-7) | Simulator values [A] |

Deferred: gyro CRT self-calibration (SR-3) needs the Bosch SensorAPI download
handshake. Left-handed mode exists (face signs are mirrored) but is untested.

# Work log: the hand-off file (rules in CLAUDE.md)

Updated: 2026-11-30, cloud session (step 3 done; step 4 partly blocked; step 5 next).
Base commit of the audit: `0470865`, re-checked at `a63b59f`.

## Current task
The brief's desk work for **Parts 1 and 2** (`sse-gl1-update.md`, StickS3 / BMI270). There is
no StickS3 yet, so the desk work is three things:
* an audit of the existing code;
* a feasibility matrix;
* P0 capture tooling, ready for the first day with hardware.

The Part 3 lighter-clamp study stays paused until this is done.

## Plan
- [x] 1. Firmware audit (brief §3): now `docs/06_benchmark.md` §2, re-checked against the code
  at `a63b59f`. It adds four findings: silent frame loss on failed reads, rejected motions not
  exportable, INTERNAL_STATUS and temperature not read, stale `hand_mps` in doc 03's example.
- [x] 2. `golf-swing-analyzer/docs/06_benchmark.md` v0.1: audit, feasibility matrix, the five
  conflicts, missing measurements (R-1…R-17) mapped to gates A–H and HW-1…HW-8.
- [x] 3. P0 capture for the StickS3 path. Keep the `p3` build compiling and its behaviour
  unchanged. **Every P0 change is StickS3-only (`#if GS_P0` in `main.cpp`, header-only
  `bmi270_fifo.h` / `bench_dump.h`).** Check for `p3`: preprocess `main.cpp` with
  `-DGS_BOARD_P3` before and after and diff the tokens; the only differences so far are the
  unused `SwingCapture::windowK0()` accessor (+4 bytes) and `b[0 ? 600 : 400]` / `int n`.
  * Status: **a and b written, not yet built with PlatformIO** (registry blocked, step 4).
    `main.cpp` and `imu_bmi270.cpp` pass `g++ -fsyntax-only -Wall -Wextra` for both boards
    against throwaway stubs of the Arduino / ESP-IDF / M5Unified / ArduinoJson calls. New host
    test `test_host/bmi270_test.cpp` (parser, ODR codes, readback check, dump + CRC32) runs in
    `pytest sim/tests/test_firmware_host.py`.
  * **a.** [x] In `firmware/src/imu_bmi270.*`:
    * read back every configuration register, including FIFO_CONFIG_0/1, PWR_CTRL and PWR_CONF;
      keep the bytes for the report (the brief's `actual_register_config`);
    * count I2C read failures, the FIFO high-water mark and the longest poll interval, and add
      them to `status`;
    * add a selectable ODR of 200 / 400 / 800 / 1600 Hz for bench runs only. The default stays
      1600 Hz (SR-1). Check the ODR codes against the datasheet; the register readback is the
      guard.
  * **b.** [x] Bench capture over USB for Gates A, B and D: a serial command such as
    `bench <hz> <seconds>`.
    * It pauses swing capture and records the raw frames plus one record per poll (esp_timer µs,
      FIFO bytes, frames read, k) into PSRAM.
    * It then restores 1600 Hz and dumps framed text with a CRC32 over Serial.
    * 30 s at 1600 Hz is about 0.9 MB of PSRAM; the StickS3 has 8 MB.
  * **c.** [x] Make the raw swing export keep gaps (firmware part in the a+b commit; app in
    `web/raw_export.js`; doc 03 §3.1 and §7; `web/dev/tests.html` IR-3 check: 13 of 13 pass
    in headless Chromium):
    * `raw_begin` gains `k0` and `gaps` (`[[index, lost], …]`). Keep only the window's gap
      list, never a k array: the `p3` PSRAM budget is tight (1.64 of 1.7 MB).
    * In `web/app.js`, `handleBinary` exports the brief's CSV
      (`session_id,swing_id,seq,t_sensor_us,t_host_us,ax_raw,…,gz_raw,flags`, raw counts, clip
      flags) plus a metadata JSON. Times come from seq and fs, not the row index.
    * Update `docs/03_interfaces.md` and `web/dev/tests.html` if they cover it.
  * Added in c: `raw_begin` also carries `R_cs`, `mount_cal`, `lever` and `putt` (the mount
    and lever the analysis used), so the app's JSON fills the brief's `R_club_sensor` and the
    report re-analyses with the device's mount. Found by the report's round-trip test.
  * **d.** [x] (`sim/raw_report.py`, `sim/tests/test_raw_report.py`: 7 tests, synthetic,
    including a Node check that the app and the tool write identical CSV) Host tool `sim/raw_report.py`. It parses bench dumps and app exports and reports:
    * the measured rate, poll jitter, and gaps / loss %;
    * per-axis clipping and near-rail (≥ 95 % of full scale) counts, by sign, with the longest
      run;
    * for swings, `swingsim/analysis.py` results with saturation by phase (address / backswing /
      downswing / after impact), plus per-axis PNG plots;
    * optionally, six-face accelerometer calibration: offsets, scales and residuals.

    Add pytest tests on simulator data, labelled as synthetic.
- [ ] 4. Run `python -m pytest sim/tests`, `python sim/compare_cpp.py --float --capture`, and
  `pio run -d firmware -e sticks3` and `-e p3`. A fresh environment needs `sim/setup_env.sh`,
  then `pip install ziglang platformio`.
  * **Run 2026-11-30 (cloud):** `pytest sim/tests` 56 passed; `compare_cpp.py --float --capture`
    ALL MATCH; `web/dev/tests.html` 13 of 13 (headless Chromium). `pio run`: not run (below).
  * **Blocked in the cloud (2026-11-30):** the Default environment's network policy refuses the
    PlatformIO registry (`api.registry.platformio.org`, `dl.registry.platformio.org`: proxy
    403), so `pio run` cannot install espressif32 6.12.0 here. pytest and compare_cpp still run.
    Fix: a personal cloud environment for this repo with those two hosts allowed (needs the
    user's approval), or build locally. The same block keeps the M5Unified 0.3.0 source
    questions open (doc 06 §2.1).
- [ ] 5. Update `STATUS.md` and `firmware/README.md`, then trim this log.

## Conflicts between the brief and the current design
Written up in `golf-swing-analyzer/docs/06_benchmark.md` §4. Nothing has been changed for them.
1. ODR: brief 400 Hz (test 200/800) vs design 1600 Hz. Plan: keep 1600 Hz; the bench mode
   measures 200–1600 Hz for Gate A.
2. SR-10 rebuilt gyro samples keep High confidence. Proposal: cap at Medium in the downswing.
3. Speed shown as `head_mph`. Proposal: "est." until the club has its FR-11 calibration.
4. Face angle shown on every swing. Proposal: experimental until Gate G.
5. `impact` bool vs the brief's five labels. Proposal: add the labels, keep `impact`.

## Open questions for the user
* Conflicts 2–5 above. They change the Part 1 and Part 2 design.
* Allow the PlatformIO registry hosts for cloud builds (step 4 above)?

## Last commit
See `git log -1`; this section is updated with each WORKLOG commit.

## Resolved
* **Cloud GitHub access (2026-11-30).** A cloud session failed with "Authentication failed while
  accessing the repository". The cause: the Claude GitHub app was authorized but not installed.
  The user has now installed it for `alvin-KZ83/golf-swing-analyzer` only, with read and write
  access to code, so cloud sessions can clone and push. A session that had already failed must
  be started again. If one still fails, reconnect GitHub at claude.ai/customize/connectors.

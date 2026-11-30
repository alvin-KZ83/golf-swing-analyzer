# Work log: the hand-off file (rules in CLAUDE.md)

Updated: 2026-11-30, by the local session just before it moved to the cloud.
Base commit of the audit: `0470865`.

## Current task
The brief's desk work for **Parts 1 and 2** (`sse-gl1-update.md`, StickS3 / BMI270). There is
no StickS3 yet, so the desk work is three things:
* an audit of the existing code;
* a feasibility matrix;
* P0 capture tooling, ready for the first day with hardware.

The Part 3 lighter-clamp study stays paused until this is done.

## Plan
- [x] 1. Firmware audit (brief §3). Findings below.
- [ ] 2. Write `golf-swing-analyzer/docs/06_benchmark.md` with:
  * the audit;
  * a feasibility matrix: each Sony output → what exists, with file paths → the gap → the gate
    or measurement needed;
  * the conflicts listed below;
  * the missing real-world measurements, mapped to the brief's gates A–H and the design's
    HW-1…HW-8.
- [ ] 3. P0 capture for the StickS3 path. Keep the `p3` build compiling and its behaviour
  unchanged.
  * **a.** In `firmware/src/imu_bmi270.*`:
    * read back every configuration register, including FIFO_CONFIG_0/1, PWR_CTRL and PWR_CONF;
      keep the bytes for the report (the brief's `actual_register_config`);
    * count I2C read failures, the FIFO high-water mark and the longest poll interval, and add
      them to `status`;
    * add a selectable ODR of 200 / 400 / 800 / 1600 Hz for bench runs only. The default stays
      1600 Hz (SR-1). Check the ODR codes against the datasheet; the register readback is the
      guard.
  * **b.** Bench capture over USB for Gates A, B and D: a serial command such as
    `bench <hz> <seconds>`.
    * It pauses swing capture and records the raw frames plus one record per poll (esp_timer µs,
      FIFO bytes, frames read, k) into PSRAM.
    * It then restores 1600 Hz and dumps framed text with a CRC32 over Serial.
    * 30 s at 1600 Hz is about 0.9 MB of PSRAM; the StickS3 has 8 MB.
  * **c.** Make the raw swing export keep gaps:
    * `raw_begin` gains `k0` and `gaps` (`[[index, lost], …]`). Keep only the window's gap
      list, never a k array: the `p3` PSRAM budget is tight (1.64 of 1.7 MB).
    * In `web/app.js`, `handleBinary` exports the brief's CSV
      (`session_id,swing_id,seq,t_sensor_us,t_host_us,ax_raw,…,gz_raw,flags`, raw counts, clip
      flags) plus a metadata JSON. Times come from seq and fs, not the row index.
    * Update `docs/03_interfaces.md` and `web/dev/tests.html` if they cover it.
  * **d.** Host tool `sim/raw_report.py`. It parses bench dumps and app exports and reports:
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
- [ ] 5. Update `STATUS.md` and `firmware/README.md`, then trim this log.

## Audit findings (commit 0470865)
* **IMU driver:** `firmware/src/imu_bmi270.cpp` (`Bmi270Fifo`) writes registers directly over
  M5Unified 0.3.0's `M5.In_I2C` at 400 kHz, address 0x68. It assumes `M5.begin()` uploads the
  BMI270 config blob (README "to check first" #1). That is not yet checked in the M5Unified
  source; check it in `.pio/libdeps` after a build.
* **Configuration:**
  * ACC_CONF 0xAC: 1600 Hz, normal bandwidth, performance mode. ACC_RANGE ±16 g.
  * GYR_CONF 0xEC: 1600 Hz, normal, noise and filter performance. GYR_RANGE ±2000 dps.
  * Advanced power save off. FIFO in header mode with accel and gyro, no sensortime frame
    (FIFO_CONFIG_0 = 0), and it keeps writing when full.
  * The readback covers only 0x40–0x43 and ERR_REG.
* **Timing:**
  * `imuTask` (core 1, `firmware/src/main.cpp`) drains the FIFO every 4 ms. It also owns all
    other internal-I2C traffic (keys, PMIC).
  * Sample time = k / measured ODR. The ODR is measured against esp_timer since `begin()`
    (SR-4).
  * Skip frames advance k, so gaps show. There are no per-sample timestamps and no sensortime.
* **Capture and analysis:**
  * `lib/swing_core/swing_capture.*`: Idle → Address → Motion; keeps 1.5 s before the motion,
    ends on 0.4 s of stillness, allows at most 6 s of motion.
  * `lib/swing_core/swing_core.*` is a 1:1 port of `sim/swingsim/analysis.py`: events, tempo,
    ω-model speed (SR-12), face angle relative to address, impact (SR-13), confidence.
  * Both are shared with the `p3` build.
* **Clipping:**
  * Each sample is flagged at 99.9 % of full scale on any axis. The flags are totalled in ms
    from takeaway to impact only (`gyro_sat_ms`, `gyro_unrec_ms`, `acc_sat_ms`).
  * There is no near-rail warning, no per-axis, sign or longest-run figure, and nothing after
    impact.
  * SR-10 rebuilds clipped gyro samples by the cross-axis method. Only samples it cannot
    rebuild lower the confidence.
* **Raw export (a bug):**
  * BLE `{"c":"raw"}` sends only the last swing's int16 × 6, without k or gaps.
  * The app's CSV (`web/app.js` `handleBinary`) uses t = i / fs and converts to units. A FIFO
    gap inside a window therefore shifts the time of every later sample, and the raw counts
    and clip flags are lost.
* **Storage:** LittleFS swing log (`firmware/src/store.*`) with schema-1 records
  (`lib/swing_core/swing_json.cpp`). The web app keeps history and exports a metrics CSV.
* **Mount:**
  * The 2-pose calibration stores R_cs per club (SR-9).
  * The lever arm and the mount offsets (`firmware/src/app_config.h`) are design values, not
    measurements.
* **Address check:** gyro < 8 dps and |a| within 0.08 g, for ≥ 0.4 s in the analyser and
  0.6 s in capture. The brief suggests < 5 dps and 0.1 g for 0.5–1 s; tune from recordings.
* **Not implemented:**
  * six-face accelerometer calibration;
  * gyro CRT (SR-3, deferred);
  * microphone cue;
  * phone-video sync;
  * strike labels.

## Conflicts between the brief and the current design
These go to the user. Nothing has been changed for them.
1. **ODR.** The brief starts at 400 Hz and tests 200 and 800 Hz; the design uses 1600 Hz (SR-1).
   Plan: keep 1600 Hz, and let the bench mode measure 200–1600 Hz for Gate A.
2. **Reconstructed gyro samples.** SR-10's rebuilt samples still count as High confidence. The
   brief says reconstructed peaks are not ground truth. Proposal: cap the confidence at Medium
   when rebuilt samples fall in the downswing. This changes shared `swing_core` (Python and
   C++).
3. **Speed label.** Speed is shown as `head_mph`, from a simulated lever [A]. The brief says to
   call it a rotational proxy until radar calibration (Gate F). Proposal: show it as "est."
   until a club has its FR-11 calibration.
4. **Face angle.** It is shown for every swing. Under the brief's Gate G it stays experimental
   until checked against a launch monitor.
5. **Impact labels.** `impact` means a shock was detected, which could be the ground. The brief
   wants the labels `ball_strike_confirmed`, `ground_contact`, `dry_swing`, `impact_candidate`
   and `unknown`.

## Open questions for the user
* Conflicts 2–5 above. They change the Part 1 and Part 2 design.
* Cloud pushes need the Claude GitHub app with write access to the repository. The repository
  was made public on 2026-11-30, so read access works.
  * 2026-11-30: a cloud session failed with "Authentication failed while accessing the
    repository". Checked from the local machine: the repository is public and an anonymous
    `git ls-remote` works. On GitHub the **Claude** app is *authorized* for `alvin-KZ83`
    ("Never used") but **not installed** on the account; only the ChatGPT Codex Connector is.
  * Fix (the user's step): install the app at
    https://github.com/apps/claude/installations/new → "Only select repositories" →
    `golf-swing-analyzer` → Install & Authorize. Then start the cloud session again.
  * Until that is done, cloud sessions can't clone or push here. Local pushes still work.

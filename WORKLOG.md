# Work log: the hand-off file (rules in CLAUDE.md)

Updated: 2026-11-30, cloud session. The desk work for the brief is done, except the firmware
build, which this cloud environment cannot run (step 4).

## Current task
The brief's desk work for **Parts 1 and 2** (`sse-gl1-update.md`, StickS3 / BMI270): audit,
feasibility matrix, P0 capture tooling. Results are in `golf-swing-analyzer/docs/06_benchmark.md`
(audit §2, matrix §3, conflicts §4, measurements §5, P0 §6), `docs/03_interfaces.md` §3.1 and §7,
`firmware/README.md` and `STATUS.md`.

## Plan
- [x] 1. Firmware audit → doc 06 §2.
- [x] 2. `docs/06_benchmark.md` v0.1.
- [x] 3. P0 capture tooling (StickS3 only), a–d → doc 06 §6.
- [ ] 4. Checks. Done 2026-11-30: `pytest sim/tests` 56 passed; `compare_cpp.py --float
  --capture` ALL MATCH; `web/dev/tests.html` 13 of 13 (headless Chromium).
  **Not done: `pio run -d firmware -e sticks3` and `-e p3`.** The Default cloud environment's
  network policy refuses the PlatformIO registry (`api.registry.platformio.org`,
  `dl.registry.platformio.org`: proxy 403). Build locally, or allow those hosts (open question).
  After the first build, also answer doc 06 §2.1 from `.pio/libdeps/sticks3/M5Unified`: does
  `M5.begin()` upload the BMI270 config blob, and does `M5.update()` read the IMU?
- [x] 5. STATUS, firmware README and doc 06 updated; this log trimmed.

Next, all waiting on the user or hardware: the build (step 4), then the StickS3 day
(STATUS "Next" 2: Gate A bench runs first, with `sim/raw_report.py`).

## Notes for the next session
* **Syntax check without PlatformIO** (what was used for P0): small stub headers for
  `Arduino.h`, `ArduinoJson.h`, `esp_timer.h`, `esp_heap_caps.h` and `M5Unified.h` (only the
  calls `main.cpp` and `imu_bmi270.cpp` make), then
  `g++ -std=gnu++17 -fsyntax-only -Wall -Wextra -I <stubs> -I src -I lib/swing_core src/main.cpp`,
  with and without `-DGS_BOARD_P3`. The stubs were scratch files and are not committed.
* **`p3` unchanged check:** `g++ -E -P -DGS_BOARD_P3` on `main.cpp` before (`a63b59f`) and after,
  split into tokens, diff. Expected differences only: `SwingCapture::windowK0()` + `win_k0_`,
  `char b[GS_P0 ? 600 : 400]` and `[GS_P0 ? 900 : 200]` (= old sizes), `const int n` → `int n`.
* The firmware still reports version 0.4.0: `app::kFwVersion` is shared with `p3`, so a bump
  would change `p3`'s `hello` message (open question).

## Conflicts between the brief and the current design
Written up in doc 06 §4. Nothing has been changed for them.
1. ODR: brief 400 Hz (test 200/800) vs design 1600 Hz. Plan: keep 1600 Hz; the bench mode
   measures 200–1600 Hz for Gate A.
2. SR-10 rebuilt gyro samples keep High confidence. Proposal: cap at Medium in the downswing.
3. Speed shown as `head_mph`. Proposal: "est." until the club has its FR-11 calibration.
4. Face angle shown on every swing. Proposal: experimental until Gate G.
5. `impact` bool vs the brief's five labels. Proposal: add the labels, keep `impact`.

## Open questions for the user
* Conflicts 2–5 above (and the plan for 1). They change the Part 1 and Part 2 design.
* Cloud builds: allow `api.registry.platformio.org` and `dl.registry.platformio.org` (a
  personal cloud environment for this repository), or build locally?
* The raw export's `k0` / gaps / mount fields are StickS3-only, to keep `p3` unchanged. Should
  the `p3` build get them too (one `#if` in `main.cpp`)?
* Bump the firmware version for P0 (shared with `p3`)?
* The Part 3 lighter-clamp study was paused until this desk work was done. Resume it?

## Resolved
* **Cloud GitHub access (2026-11-30):** the Claude GitHub app is installed on
  `alvin-KZ83/golf-swing-analyzer` with write access; this session cloned and pushed to `main`.

## Last commit
See `git log -1`; this section is updated with each WORKLOG commit.

# Work log: the hand-off file (rules in CLAUDE.md)

Updated: 2026-12-03, cloud session. **Current task: steps A–D of docs/09 §5, StickS3 only** (the user's
go-ahead, 2026-12-03). The `p3` build must keep its behaviour (check: build `-e p3` at `3249281`
and after, compare sections). Not decided by the user: conflict 6 (personal baseline), adding the
G3.2 brief/STLs to the repo (don't add them).

## Plan A–D (StickS3 only)
- [x] C1. Python reference `sim/swingsim/lifecycle.py` + `sim/tests/test_lifecycle.py` (22 pass;
  full suite 87; `compare_cpp.py --float --capture` ALL MATCH). Commit `42df18f`. Findings:
  * the downswing check follows the rate direction during the backswing (roll would hide the
    reversal) and ignores reversals before 15° of turn (forward press; putter 2°);
  * a forward press flips v0.3's swing direction (first 0.35 s rule): new analyser flag
    `sign_from_peak`, default off (p3 unchanged), on in the lifecycle path;
  * sweep: 0 false swings in 80 non-swing runs (waggle, half motion, tap, walk); 108/108 swings
    captured, 6 golfers x 3 clubs; tempo max error 0.02 (full), putter 0.19 on one jittered
    stroke, same as the v0.3 path (not a regression);
  * the simulator ignores `hitch_at_top_s`: the tests splice a pause in.
- [x] C2. C++ twin `firmware/lib/swing_core/lifecycle.{h,cpp}` + `lifecycle_json.cpp` (schema-2
  record, ≤ 1.5 kB) + `test_host/lifecycle_main.cpp` + `sim/compare_lifecycle.py` (21 seeded
  scenarios generated on the fly, not stored; also run by `test_firmware_host.py`). ALL MATCH
  double and float; `compare_cpp.py` ALL MATCH. Commit `c47b65e`. Findings:
  * a pause at the top ≥ 0.4 s split the v0.3 analysis (taken as a new address). Fixed with an
    optional onset for `analyze` (one motion from the last still run before the onset to the
    window end), default off;
  * p3: rodata identical to the baseline, `.flash.text` +592 B (the default-off branches).
- [x] A/A′/B/C3/D firmware (StickS3 only, `GS_P0`). Commit `c4975ea`. Done:
  * imuTask feeds `LifecycleCapture` (ring 16384 = 10.2 s; new `configure()` for the putter
    thresholds); loop()/commands send requests (reset, mode, manual arm) as atomics.
  * analysisTask → `analyzeWindow` → `handleWindow`: schema-2 record for every window;
    swings (full, partial, putt) stored + `{"t":"swing"}`; others `{"t":"reject"}` (not stored,
    numbered per power-on) + serial `no swing: <cls> (<reason>)`. Zones/session stats only for
    full swings and putts. Serial line per window: class, end, analysis ms, stack headroom.
  * Screen: "No swing" + what + why (2 lines ≤ 30 chars); handling/no-motion rejects don't
    hide a shown result or interrupt the self-check; "Partial swing"; recording countdown
    (cap 3); lifecycle idle texts. JS twin + 10 scenarios; D-5 identical (35 scenarios).
  * Raw: last swing and last reject both kept: `{"c":"raw","id"}`, `{"rid"}`, `{"last":true}`;
    raw_begin + `kind`, `cls`, `end`, `rid`.
  * Manual record: BLE `{"c":"rec","s":N}`, serial `rec N` (1–8 s + 1.5 s pre-roll). No key
    (KEY2 hold is putt mode).
  * StickS3 default mount: nominal turned 90° about Z (X toward the grip). Sim twin
    `swingsim.imu.sticks3_axes`; `tests/test_sticks3_mount.py`: uncalibrated tempo max error
    0.02 (old default 2.6), face p95 1.1° (old 3.2–7.7°).
  * Analysis task stack 16 kB on the StickS3 (analyzeWindow keeps 8 results on the stack).
  * p3: builds; behaviour unchanged. Size vs `3249281`: `.flash.text` +1.1 kB, rodata +156 B
    (the shared ui.cpp's new branches, never reached on p3), `.dram0.data` +112 B (bigger View).
  * Checks: compare_lifecycle double/float, compare_cpp --float --capture ALL MATCH; pytest
    94 passed; device.html 7/7.
- [x] D app. Commit `1bedb02`. Rejects (`{"t":"reject"}`) logged, kept in memory, shown as
  "No swing: <what>" + reason with the sensor's rule; partial swings recorded/listed but not
  judged or counted; follow-through on the Now view; CSV + class, follow_s, total_s; Setup >
  Data: "Record 5 s", "Raw data of last motion"; reject raw files `reject_<n>`. tests.html
  15/15 (new: schema-2 flow, reject raw export). SW cache v7.
- [ ] Docs 03 (protocol), 08 (guide), 09 (status), firmware README, STATUS; merged image for
  the user.

## First hardware feedback (2026-12-03)
* The user flashed and is testing. Reports: "no data is showing" after Ready, and the BLE
  connection often fails. Asked for: where no data shows (stick screen or phone), the serial log
  lines (`analysis … ms` / `motion rejected: …`), the app's Setup-log error on a failed connect.
* Explained the capture window (1.5 s before takeaway → 0.4 s still after the finish, motion
  ≤ 6 s, peak ≥ 25 dps) and the analyser's rejection rules. Offered: app connect retry +
  auto-reconnect; StickS3 default mount (+X toward the grip) once HW-1 confirms M5's axes.

* User asked (2026-12-03): (1) the stick's orientation relative to the clubface; answered: long
  axis along the shaft, USB end toward the grip, screen away from the shaft, turned 60° about the
  shaft from the face direction toward the golfer (cradle arrow points at the target); calibration
  (SR-9) measures the exact roll. (2) a 3D view of the swing; answered: yes as an orientation-only
  view (brief §9.3 tier 2: the club turning about a fixed pivot, not the real head path, because
  the accelerometer clips and position can't be integrated). Proposed: first a PC plot in
  `raw_report.py swing`, then the phone app with a compact orientation trace sent per swing.
  Waiting for the user's go-ahead.

## Bring-up (2026-12-03)
- [x] Firmware rebuilt at `6b278f8` (no source change since P0): merged image for Espressif's web
  flasher (offset 0x0, sha256 99d67db9…), in `firmware/dist/` (git-ignored), sent to the user.
- [x] `docs/08_bringup.md`: flash (web flasher or PlatformIO), boot checks, app on GitHub Pages
  (the user enables Pages: Settings → Pages → main / root; `.nojekyll` added; the proxy here
  cannot change repo settings), bench runs A1–A3 + HW-1 axes + six-face, cradle, SR-9, first
  swings, troubleshooting.
- [x] `sim/bench_capture.py` (+ 3 tests with a fake port): sends `bench`, saves the dump, checks
  CRC, prints the report. Opens the port with DTR/RTS low (no reset).
- The user's computer was not connected to this session (no Remote Control folders), so nothing
  was flashed from here.
- **Koei KFBS22B-70-U-BK-SB clamp** (user found it on amazon.jp): spec sheet for that exact part
  not found (family: anti-vibration resin pipe clamp with a W3/8 or M10 mount, for cameras and
  hanging pipes). Answer given: testing the S3 on a shaft is Parts 1–2 work and the cradle is made
  for it; the Koei clamp is usable only if its bore fits ~14–16 mm shafts, its rubber is a thin
  firm liner (not a soft isolator), and the stick is held rigidly on its mount within ~35 g total.
  For Part 3 it could serve as a friction / slip test fixture (HW-P9), not as the clamp. Waiting
  for the listing's bore, rubber, weight and thread.

## Current task
The brief's desk work for **Parts 1 and 2** (`sse-gl1-update.md`, StickS3 / BMI270): audit,
feasibility matrix, P0 capture tooling. Results are in `golf-swing-analyzer/docs/06_benchmark.md`
(audit §2, matrix §3, conflicts §4, measurements §5, P0 §6), `docs/03_interfaces.md` §3.1 and §7,
`firmware/README.md` and `STATUS.md`.

## Cradle task (2026-12-02)
- [x] Stick geometry from M5Stack's model-size drawing and IMU axis diagram (docs.m5stack.com,
  files on m5stack-doc.oss-cn-shenzhen.aliyuncs.com; the user allowed these hosts in the
  "golf-swing-analyzer" environment). Attaching M5Stack's GitHub hardware repo was refused here.
- [x] `sim/sticks3_cradle.py` + `sim/tests/test_sticks3_cradle.py` (6 pass); outputs in
  `sim/out/cad/sticks3_cradle*`. Fit, openings, shafts 12.5–16.5 mm, mesh, mass 32.7 g (HR-2),
  ties 2 × 100 N OK for target golfers, v0.3 accuracy unchanged at the cradle's IMU radius.
- [x] `docs/07_sticks3_cradle.md` v0.1 (+ sources S15), pointers in doc 01 §3.4 (HW-1), doc 06
  (R-5, R-7), firmware README #4, STATUS. `pytest sim/tests`: 62 passed.
- Waiting on the user: print the fit test, then the cradle; answer C-5 (nominal mount).
- Finding for the user: M5Stack's diagram puts IMU **X** along the stick's long axis (+X toward
  the USB end); the firmware's nominal mount assumes **Y** = shaft. Calibrate the mount (SR-9)
  before trusting **any** metric: simulation (2026-12-03) shows tempo p95 ±2.6 on the default
  mount vs ±0.02 calibrated (earlier docs wrongly said tempo was unaffected; corrected). Fixing
  `nominalMount` for the StickS3 is an open question: proposed after the HW-1 bench check.

## StickC Plus2 question (2026-12-02, answered in chat, not built)
The user asked whether the current version works on an M5StickC Plus2. Not drop-in. From M5Stack's
Plus2 page and M5Unified 0.3.0's source:
* Same: 1.14" 135x240 ST7789 screen (ui.cpp), front + side keys, BLE, M5Unified support
  (board_M5StickCPlus2), 48 x 24 mm footprint, gyro +-2000 dps / accel +-16 g with the same LSBs.
* Different: original ESP32 (ESP32-PICO-V3-02, BLE 4.2, USB through a serial chip), 2 MB PSRAM
  (buffers like p3's), MPU6886 instead of BMI270 (new driver; FIFO without skip-frame counts;
  M5Unified's driver says the sample-rate divider needs the DLPF, so ~1 kHz with ~176 Hz bandwidth
  vs 1600 Hz / 557 Hz: impact timing and face angle need a simulator check first), no PMIC
  (hold pin G4, battery on an ADC), 200 mAh, 13.5 mm thick, 16.7 g, different key positions
  (cradle needs its drawing and a re-run).
* Offered: a simulator study (MPU6886 at 1 kHz) and/or a `stickc_plus2` build. Waiting on the user.

## Plan (SSE-GL1 desk work)
- [x] 1. Firmware audit → doc 06 §2.
- [x] 2. `docs/06_benchmark.md` v0.1.
- [x] 3. P0 capture tooling (StickS3 only), a–d → doc 06 §6.
- [x] 4. Checks (2026-11-30): `pytest sim/tests` 56 passed; `compare_cpp.py --float --capture`
  ALL MATCH; `web/dev/tests.html` 13 of 13 (headless Chromium); `pio run -e sticks3` 941.2 kB /
  38.9 kB and `-e p3` 766.7 kB / 34.5 kB. `p3` built at `a63b59f` and now: same sections except
  4 bytes of code. M5Unified 0.3.0 source checked (doc 06 §2.1): it uploads the config blob;
  `M5.update()` never touches the IMU.
  * Builds ran in a new personal cloud environment, "golf-swing-analyzer" (the user approved it
    on 2026-11-30). It allows the PlatformIO registry, and its setup script builds the venv
    (`sim/setup_env.sh` + `pip install ziglang platformio`). That script ran by hand here and is
    unproven until a fresh session starts on that environment.
- [x] 5. STATUS, firmware README and doc 06 updated; this log trimmed.

Next: the StickS3 day (STATUS "Next" 2: Gate A bench runs first, with `sim/raw_report.py`).

## Notes for the next session
* **`pytest sim/tests` rewrites Part 3 files** (`test_kicad`: new UUIDs in `hw/kicad/golfsense.kicad_*`
  and, without KiCad, a re-rendered `golfsense_preview.png`). Restore them before committing
  (`git checkout -- golf-swing-analyzer/hw/kicad/`). Two commits on 2026-11-30/12-02 carried this
  churn by mistake; restored to `a63b59f` on 2026-12-03.
* **`p3` unchanged check:** build `-e p3` in a worktree of `a63b59f` and now, compare
  `xtensa-esp32s3-elf-size -A` sections (today: `.flash.text` +4 bytes, the rest identical).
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
* The raw export's `k0` / gaps / mount fields are StickS3-only, to keep `p3` unchanged. Should
  the `p3` build get them too (one `#if` in `main.cpp`)?
* Bump the firmware version for P0 (shared with `p3`)?
* The Part 3 lighter-clamp study was paused until this desk work was done. Resume it?
* StickS3 nominal mount (doc 07 C-5): give the StickS3 build a board-specific nominal mount with
  +X along the shaft toward the grip (M5Stack's axis diagram), or keep relying on the per-club
  calibration (SR-9)? Best confirmed with HW-1 on the real stick first.

## Resolved
* **StickS3 mount (2026-12-02):** no printable mount existed; the user asked for one. Drawn:
  doc 07, `sim/sticks3_cradle.py`.
* **Cloud GitHub access (2026-11-30):** the Claude GitHub app is installed on
  `alvin-KZ83/golf-swing-analyzer` with write access; this session cloned and pushed to `main`.

## Last commit
`1bedb02` (app A–D), `c4975ea` (StickS3 firmware A–D); see `git log -1` for the WORKLOG commit after it.

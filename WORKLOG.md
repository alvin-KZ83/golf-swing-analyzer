# Work log: the hand-off file (rules in CLAUDE.md)

Updated: 2026-12-05 (guide page with downloads published, public; waiting for a new StickS3), cloud session.
**Current task (the user, 2026-12-04): "combine both the swing and the experiment into one app that
I can change to using the side button on the s3, so not the main blue button but the larger side
button opposite the power button"** (= KEY2 / BtnB, G12; StickS3 only, Parts 1–2; p3 unchanged).

## Plan M (two modes in one StickS3 firmware)
Design: the mode (Swing / Experiment) is kept in NVS (`gsmode`); a **double press of KEY2** saves
the other mode and restarts into it (~2 s), so each mode starts BLE / mic / buffers its own way, as
tested. KEY2 single press (session screen, self-check "off") now acts 0.5 s after the press; KEY2
hold (putt) unchanged. Env `sticks3` gets the recorder's partition table (2 MB app, 6 MB LittleFS:
recordings survive flashing over the experiment bin; the swing log is formatted once if coming from
the old layout); env `sticks3_exp` goes. Swing mode answers `exp …` serial commands with
`{"t":"exp_mode"}` so the download page can say "switch to Experiment mode".
- [x] M1–M3 `44b9bf6`: `src/double_click.h` (+ `test_host/keys_test.cpp`), `src/app_mode.h/.cpp`
  (NVS `gsmode`; Arduino setup/loop; `splash`; `switchTo` restarts), main.cpp → `swingSetup/swingLoop`
  (p3 keeps `setup/loop`: p3 code bytes identical to before, checked by objcopy of `.flash.text`),
  exp_main.cpp → `experimentSetup/experimentLoop` (fw `0.4.0-exp2`, `exp_info.mode`), KEY2 double in
  both, serial `mode swing|experiment`, Swing mode answers `exp …` with `exp_mode`; download page +
  e2e (Swing-mode notice). sticks3 1,019,573 B flash / 62,252 B RAM. Not run on hardware.
- [x] M4 Docs (03 §6–6.1–7, 10 §1–3/§5/§7/§12, firmware README, STATUS, gsx.py, exp_format.h,
  web/index.html). Bin `firmware/dist/golfsense_sticks3_v0.4.0_modes_44b9bf6.zip` (merged sha256
  44ad25be…, 1,085,472 B; image checksum + hash valid; partitions = the recorder's layout).
- [ ] Waiting on the user: flash it, try the double press both ways, then the range session in
  Experiment mode (docs/10 §12). If the double press is awkward: the window is `window_ms` (500)
  in `double_click.h`.

- [ ] **2026-12-04, after the two-mode bin: the user: "Would the latest version work with the cplus2?
  The s3 got bricked".** Answered: not as is (ESP32 not S3, MPU6886 not BMI270, PDM mic, USB-serial
  chip); a `stickc_plus2` build is possible but new and untested. Asked: what the S3 showed and what
  was flashed (the two-mode bin is its first run on hardware: a possible cause); recovery = download
  mode (hold power until the green LED blinks), erase, flash; known-good image `exp1_ab5d347`.
  Waiting on: the S3 symptoms, and whether to build for the Plus2.
  **Update: the user: "The s3 didnt break by flashing its completely dead. Is it better to just use
  a new s3 then for us?"** Recommended: yes, a new StickS3 (everything is built and tuned for it;
  the Plus2 needs a new IMU driver, mic setup and re-tuning). On the new stick: flash the two-mode
  bin (its first hardware run; `exp1_ab5d347` is the known-good fallback), check the switch, then the
  range session. No Plus2 work unless the user asks.
- [x] **2026-12-05, the user: "create an artifact to describe the function of the latest
  v0.4.0_modes_44b9bf6 … links to the web apps for both the swing and the experiment … explain
  CLEARLY how to use the device, based on where the clamp is, where it should be oriented".** Published
  a private page "GolfSense Stick Guide" (https://claude.ai/artifact/6sSUvPU383iWmvXadkTfXW; not in
  the repo): links (Swing app, experiment page, web flasher); the two modes and the switch; mounting
  (bare shaft 10–15 mm below the grip, USB-C up, screen toward the toe = away from the golfer at
  address, KEY2 away from the target; self-check: club upright, toe at you, face right → screen,
  USB-C top, KEY2 left, power right; down-the-line diagram); calibration on the stick; Swing and
  Experiment step by step; keys and screens; flashing; version. Orientation from
  `sticks3_axes(mount_rotation(270))` and the 5 recordings (docs/10 §11).
- [x] **2026-12-05, the user uploaded `golfsense_sticks3_v1.0.zip`: "Is it possible to include these
  files for download, or provide a link to download them?"** The zip = the 44b9bf6 firmware package
  (all 7 files byte-identical to `firmware/dist`) + `G3_2_backplate.stl` + `G3_2_cap.stl` (ASCII,
  OpenSCAD, geometry only). The guide page is now **public** (the user shared it). Prepared in the
  scratchpad (`guide/`, not in the repo): a Downloads section (3 zips: the v1.0 bundle, firmware
  only, clamp STLs only) via the page's `downloads` capability (only allow-listed types such as
  .zip; `<a download>` is blocked in the viewer), and G3.2 clamp assembly steps. **Declaring the
  capability on the public page was blocked by the permission check** (it would make the STLs and
  firmware public). Asked the user; **the user: "1, public is fine"**. Done: page declares
  `downloads` + `assets`; the 3 zips are artifact assets (`/_blob/…`; .zip can't be a page file),
  sha256 checked; buttons fetch the asset and call `downloads.save` (a confirmation prompt), with
  direct links as the fallback where the capability is missing. Not yet tried in the viewer: the
  user to try a button. STLs still not in the repo. docs/09 §3 orientation: 270° (was 60°), `ee36b51`.

## Experiment (context)
* **Experiment step 1:** a controlled experiment with the StickS3 in its current attachment. Press
  the button → the screen blinks red, red, green → one swing → press the button to end it. 5 swings.
  No processing on the stick: it records **all sensor readings** so we can see what each sensor
  outputs and what can be used for swing analysis. Download over **USB** (the user's choice).
  Record the **microphone too** "and any other sensors the S3 has that could potentially help".
* **Experiment step 2 (later):** use step 1's findings to redo the automatic capture (the stick
  waits for the ready moment at address, then records the swing on its own).
* Naming: "Experiment step 1/2", not "Part 1/2" (those are the project's Parts; confirmed by the user).
* Everything built so far stays as context.

## Plan, Experiment step 1 (design: see docs/10_experiment.md once written)
StickS3 sensors (M5 docs + M5Unified 0.3.0): BMI270 accel + gyro (1600 Hz FIFO) and its
temperature; ES8311 codec + MEMS mic (M5.Mic, I2S1: MCK 18, BCK 17, WS 15, DIN 16); M5PM1 PMIC
(battery mV, VBUS mV, charging); RX8130 RTC (date/time); ESP32-S3 chip temperature; buttons
(A G11, B G12). No magnetometer. IR TX/RX: not useful.
- [x] E1-1 Format + protocol (`2a3a7f4`, reader + pytest next commit): `.gsx` recording file (sections META json, IMUS, IMUK, POLL, MICS,
  MICT), serial commands `exp ls|get|rm|time|info`, base64 + CRC32 transfer. Pure C++ header
  `src/exp/exp_format.h` + host test; Python reader `sim/swingsim/gsx.py` (+ clock fits),
  `sim/tests/test_experiment.py` (5 tests).
- [x] E1-2 Firmware (`2a3a7f4`; compiles: 694 kB flash, 27.7 kB RAM; untested on hardware): env `sticks3_exp` (own partition table: 2 MB app + ~6 MB LittleFS; no BLE, no
  analysis). Button A: red/red/green countdown, record from the press (the countdown = still
  address data) to the stop press (cap 20 s); PSRAM buffers; save to LittleFS ("Saving…").
  Mic: magnification 1, ADC volume 0 dB (M5Unified sets +32 dB and x16 for voice: the impact
  would clip). Slow sensors in META. Normal `sticks3` and `p3` builds unchanged.
- [x] E1-3 (`10dc8e4`) Download page `web/experiment.html` (desktop Chrome/Edge, Web Serial): connect, set the
  stick's clock, list, download all as ZIP (.gsx + IMU CSV + mic WAV + meta JSON), delete. Tested
  with a fake serial port in Playwright.
- [x] E1-4 (next commit; pytest 115 passed) Analysis `sim/exp_report.py`: per recording, aligned plots (accel, gyro, mic, temps,
  events), per-sensor tables (rates, noise and bias at address, peaks, clipping, mic level, impact
  sound vs accel jolt, mic/IMU time offset from the button clicks). Tested on a synthetic
  recording from the simulator.
- [x] E1-5 Docs `docs/10_experiment.md`, STATUS, firmware README (`ab5d347`). Bin sent 2026-12-04:
  `firmware/dist/golfsense_sticks3_exp1_ab5d347.zip` (merged + parts + FLASH.txt + SHA256SUMS;
  merged sha256 2699140244e3…, 759,840 B; image checksum and hash valid); ELF kept as
  `dist/golfsense_sticks3_exp1_ab5d347.elf` (git-ignored). Pages deploy of `ab5d347`: success
  (github.io itself is blocked by this session's proxy, so the page was not fetched from here).
- [x] E1-6 The user's 5 practice swings (ZIP `golfsense_experiment_2026-12-04_124933.zip`, no ball;
  scratchpad `user_data_1/exp.zip`, not in the repo) analysed. Findings: **docs/10 §11** (moved
  there). `sim/exp_report.py` now uses StickS3 axes and replays the normal firmware (`f28dda9`).
  The user: "I will also use this club in the range later to test it, but use what we have for
  preliminary findings to update the other app" (= the normal StickS3 firmware; Parts 1–2 only).
- [x] E2 (preliminary step 2) `lc-0.2` (`b626e5c`): `follow` end 2 s after the downswing, "Ready"
  under 30 °/s, zero gyro bias at a moving address (> 1 °/s), StickS3 nominal roll 270°. Python +
  C++; compare_lifecycle ALL MATCH (double, float, 23), compare_cpp ALL MATCH, pytest 120 passed;
  `p3` unchanged in behaviour. Bin: `firmware/dist/golfsense_sticks3_v0.4.0_lc02_b626e5c.zip`
  (merged sha256 8c32e3b1…, 1,025,376 B; ELF kept, git-ignored). Docs: docs/10 §11–12, docs/03,
  STATUS, firmware README.
- [ ] Next (needs the user): range session with a ball, experiment firmware (docs/10 §12); then the
  report on that ZIP → strike sound, impact with the shaft axis clipped, real finish and address.
  Ideas not started: estimate the roll at every address (gravity + takeaway) instead of a fixed
  nominal; a mic-based strike / downswing cue in the normal firmware (needs ball data first).

## Earlier work (context)

### 3D view: done (orientation only: club turning about still hands, brief §9.3 tier 2)
- [x] 3D-1 Python `club_trace()` + `sim/tests/test_club_trace.py` (12). `0d5fa78`.
- [x] 3D-2 C++ `Analyzer::clubTrace`; `compare_lifecycle.py` ALL MATCH double + float. `b604bcd`.
- [x] 3D-3 Firmware: `{"t":"trace","id","t0","dt","n","q"}` after each swing record. `850d662`.
- [x] 3D-4 App: "Swing in 3D" card under the verdict card (`web/swing3d.js`), demo traces
  (`web/demo_traces.json`), SW cache v8, tests.html 17/17. `bb74fa9`.
- [x] 3D-5 Docs (03 §5.2, 09 step F, STATUS, firmware README); pytest 107 passed. `80029c9`.
  Bin sent: `firmware/dist/golfsense_sticks3_v0.4.0_80029c9.zip` (merged sha256 a0955be6…,
  1,024,720 B; sticks3 958.8 kB / 57.7 kB RAM); ELF kept as `dist/…_80029c9.elf` (git-ignored).

### Reset after each swing (2026-12-03): fix in the 80029c9 bin, waiting on the user's test
* Cause (most likely; no log yet): the onset fits called `std::pow` on doubles ~10^6 times per
  swing; no double FPU, so one analysis could pass the 5 s task watchdog while the analysis task
  (core 0, prio 3) starved idle0 → panic reset.
* Fix `39f8089`: `ipow()` by multiplication (shared: also speeds `p3`, results unchanged; compares
  ALL MATCH); StickS3 analysis task at idle priority; reset reason at boot (`reset reason: …`) and
  in hello (`"rst"`).
* If it still resets: ask for the serial log around the reset (panic text + `Backtrace:`), decode
  with `xtensa-esp32s3-elf-addr2line -pfiaC -e dist/golfsense_sticks3_v0.4.0_80029c9.elf`.
  Check the `analysis N ms` line: SR-6 wants ≤ 200 ms; most maths is still double (a float pass
  may be needed).

## Waiting on the user
0. **Experiment (current):** sent 2026-12-04: the findings (docs/10 §11) and the lc-0.2 bin; then
   the two-mode bin (`golfsense_sticks3_v0.4.0_modes_44b9bf6`, Swing + Experiment, side key twice).
   Asked for: flash it and try the switch; the range session with a ball in Experiment mode
   (docs/10 §12; note per recording: hit well / thin / fat / missed); the club's name; a charged
   battery (3.3 V at the end of the first session).
1. (Before the restart; the experiment comes first now) **Flash and test the 80029c9 bin** (reset fix + 3D trace; offset 0x0; sha256 a0955be6…), sent
   2026-12-03. App: reload to get SW cache v8. Asked for: does it still reset (hello `rst`); the
   `analysis … ms` and `trace: … points` serial lines; does "Swing in 3D" look right; and still:
   * the serial lines per motion (`window <class>, end <reason>, analysis … ms …`, `no swing: …`);
   * labelled manual recordings (Setup → "Record 5 s", then "Raw data of last motion"), e.g. a full
     swing, a half swing, a waggle, a putt;
   * HW-1: confirm the IMU axes (X along the stick toward the USB end) — the new default mount
     assumes it.
   Next on our side when traces arrive: step 0 / tuning of the `lc-0.1` thresholds with
   `sim/raw_report.py swing <csv>` (shows the lifecycle class next to the device's).
2. **BLE connection often fails** (first hardware feedback). Asked for the app's Setup-log error on
   a failed connect. Offered: connect retry + auto-reconnect in the app. No go-ahead yet.
3. **Koei KFBS22B-70-U-BK-SB clamp:** need the listing's bore, rubber, weight and thread. Usable on
   a shaft only if the bore fits ~14–16 mm, the liner is thin and firm, and the total stays
   within ~35 g; for Part 3 only as a slip test fixture (HW-P9).
4. **Print** the cradle fit test, then the cradle (`docs/07_sticks3_cradle.md`), or the user's own
   G3.2 mount (needs a liner for the 15/16 mm bore, docs/09 §3).
5. **StickC Plus2:** not drop-in (ESP32, MPU6886 ~1 kHz, 2 MB PSRAM, no PMIC). Offered a
   simulator study and/or a `stickc_plus2` build. No go-ahead.

## Open questions for the user
* Conflicts 2–6 (doc 06 §4, docs/09 §4; 6 = personal baseline). Nothing changed for them.
* `p3` adoption of the raw-export fields (`k0`, gaps, mount, last reject): StickS3-only for now.
* Firmware version bump: still 0.4.0, shared with `p3` (a bump changes `p3`'s `hello`).
* Resume the Part 3 lighter-clamp study (paused for the brief)?
* Adding the G3.2 brief / STLs to the repo: not decided; don't add them.
* The shared `ipow` fix also changes `p3`'s code (faster, results unchanged): told the user.

## Notes for the next session
* **`pytest sim/tests` rewrites Part 3 files** (`test_kicad`: new UUIDs in `hw/kicad/golfsense.kicad_*`
  and, without KiCad, a re-rendered `golfsense_preview.png`). Restore them before committing
  (`git checkout -- golf-swing-analyzer/hw/kicad/`).
* **`p3` unchanged check:** build `-e p3` in a worktree of `3249281` and now, compare
  `xtensa-esp32s3-elf-size -A` sections (after A–D: `.flash.text` +1.1 kB, rodata +156 B,
  `.dram0.data` +112 B, all from the shared screen code / View; behaviour unchanged).
* Python venv: `/home/user/venvs/golfsim/bin/python`. Cloud environment "golf-swing-analyzer"
  allows the PlatformIO registry and M5Stack's doc hosts; its setup script is unproven until a
  fresh session starts on it.
* Merged image: `esptool merge_bin`, offsets 0x0 / 0x8000 / 0xe000 / 0x10000.
* Checks at the end of step F: pytest 107 passed; compare_lifecycle (double, float, with traces) and
  compare_cpp ALL MATCH; tests.html 17/17. At the end of A–D: pytest 95 passed; `compare_lifecycle.py` (double, float) and
  `compare_cpp.py --float --capture` ALL MATCH; `web/dev/device.html` 7/7 (35 scenarios);
  `web/dev/tests.html` 15/15.

## Resolved
* **StickS3 mount (2026-12-02):** cradle drawn (doc 07, `sim/sticks3_cradle.py`).
* **StickS3 nominal mount (C-5), 2026-12-03:** the StickS3 build now defaults to IMU X along the
  shaft toward the grip (step A′); HW-1 still to confirm.
* **StickS3 attachment roll (2026-12-04):** measured 268–273° on the user's 5 swings; nominal
  roll now 270° (`kMountRollDeg`, lc-0.2; docs/10 §11). Axis X along the shaft confirmed.
* **Cloud GitHub access (2026-11-30):** the Claude GitHub app has write access; pushes to `main` work.

## Last commit
`44b9bf6` (two modes); see `git log -1` for the docs commit after it.

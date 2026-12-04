# Work log: the hand-off file (rules in CLAUDE.md)

Updated: 2026-12-04 (E1-6: the user's 5 swings arrived and were analysed; step 2 started), cloud session. **Current task: Experiment step 1, the raw-recording
experiment (the user's restart, 2026-12-03/04).** The user's words: "I asked you to do too many
things at a very early stage … restart (do not remove everything we've done, use them as context)
and redefine the steps of my experiment":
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
- [ ] E1-6 (in progress) The user's ZIP `golfsense_experiment_2026-12-04_124933.zip` (5 practice swings,
  no ball; scratchpad `user_data_1/exp.zip`, not in the repo). The user: "all swings were the same
  flow, backswing swing followthrough, but i ended the last one with the club still pointing up. all
  swings started after i saw green, and should be similar". Then: "I will also use this club in the
  range later to test it, but use what we have for preliminary findings to update the other app"
  (= the normal StickS3 GolfSense capture/analysis: Experiment step 2, preliminary; Parts 1–2 only).
  - [ ] E1-6a `sim/exp_report.py` for real StickS3 data: StickS3 axes (`sticks3_axes(mount_rotation(roll))`,
    `--roll`, roll from gravity), model-free phases, ready window, mic whoosh, button lag; the
    synthetic test in StickS3 axes.
  - [ ] E1-6b Findings → `docs/10_experiment.md` §11, STATUS.
  - [ ] E2 (preliminary step 2, StickS3 only, `p3` unchanged): replay the 5 recordings through the
    normal firmware's lifecycle + analysis; fix what fails (Python reference, then the C++ twin,
    compare_lifecycle ALL MATCH, pytest, firmware build, new bin); docs; report.

### Findings from the 5 swings (to move into docs/10 §11)
* Recorder fine: 0 IMU samples lost (63k frames), no mic loss. IMU **1592.6 Hz** (−0.46 %; the normal
  firmware already uses its measured rate for the analysis, SR-4). Mic 15999.75 Hz, first sample
  20–28 ms after the press. FIFO read every 4.0 ms (max 7), ≤ 11 frames.
* Sync: stop click mic − IMU jolt = −0.35 … −1.7 ms (within ~1 ms). Button events lag the physical
  press (IMU jolt, click) by 18–24 ms.
* Attachment: gravity at address: X 26–32° from up, Y ≈ 90°, Z 58–64° → X along the shaft toward the
  grip (HW-1 confirmed), **roll ≈ 90°** (firmware nominal 60°: face angle and 3D view off by ~30°).
  |a| at rest 1.012–1.013 g.
* Before takeaway: r1, r2 still (< 3 °/s for 0.6 / 1.4 s); r3–r5 never still: last 0.5 s |ω| rms
  11–14 °/s, max 20–32 °/s (creep / waggle). Green → onset 0.34, 0.52, 1.23, 0.41, 0.42 s. A
  still-address rule misses 3/5; "quiet" (< ~25–30 °/s, ||a|−1| < ~60 mg, ≥ 0.3 s) works.
* Phases (model-free, rotation ⟂ shaft, 25 ms mean): backswing 0.91–1.12 s, top→peak 0.366–0.388 s,
  ratio 2.50–2.90; peak |ω| 1413–1922 °/s (no gyro clipping, max axis 70 %). Lifecycle (StickS3 axes):
  full_swing r1, r2, r4, r5, tempo 2.66–2.98; **r3 fails**: v0.3 takeaway fit extrapolates back
  through the slow creep (Tb 3.99 s). Plain v0.3 also fails r4, r5 ("never returned").
* No finish rest before the stop press (50–300 °/s for 2.7–3.8 s while reaching for the button).
* **Accel X (shaft) clips at +16 g in every swing** (2.5–58 ms around the rate peak); other axes ≤ 4.5 g.
* Mic: floor −82…−85 dBFS; **downswing whoosh 40–44 dB above the floor** (−23…−25 dBFS, ~30 ms before
  the rate peak); backswing +3–5 dB; loudest = button clicks (−17…−20 dBFS); no clipping; no strike
  (no ball).
* IMU 45–47 °C; battery 3.44 → 3.32 V (17 → 3 %), RTC not set (set by the page from now on).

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
0. **Experiment step 1 (current):** flash `golfsense_sticks3_exp1_ab5d347_merged.bin` at 0x0 (erases the
   normal swing log), record 5 swings (A → red, red, green → swing → A), download the ZIP from
   `web/experiment.html`, send it with a note per recording number (club, ball or not, anything odd);
   the USB log if anything failed. Then E1-6: `python sim/exp_report.py <zip>` → findings → step 2.
   Unverified on hardware: mic settings (unity gain, ADC 0 dB written after M5.Mic.begin), saving and
   download speed, screens, buttons, RTC, battery readings (docs/10 §9).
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
* **Cloud GitHub access (2026-11-30):** the Claude GitHub app has write access; pushes to `main` work.

## Last commit
`80029c9` (docs step F), `bb74fa9` (app), `850d662` (firmware); see `git log -1` for the WORKLOG commit after it.

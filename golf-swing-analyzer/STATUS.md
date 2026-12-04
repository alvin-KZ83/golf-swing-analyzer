# Status — 2026-12-04

## Decisions from the user (recorded in doc 01, header and §9)
Android → BLE + Web Bluetooth · **shaft clamp directly below the grip**
(commercial; butt end rejected) · right-handed for now · revised PR-7 approved ·
no StickS3 yet (keep iterating in simulation) · Part 2 choices kept as they are ·
**Part 3: camera dropped for now, keep it simple** · clamp packaging: hidden torsion bar
chosen 2026-11-30, then found not buildable; side module confirmed the same day, then found not
to close when laid out (clamp concept open: the user's decision).
* **The user's restart (2026-12-03/04): `docs/10_experiment.md`, Experiment step 1.** "I asked you to do
  too many things at a very early stage": first a controlled experiment. The StickS3 in its current
  attachment records **every sensor** (BMI270 accel + gyro at 1600 Hz and its temperature, the
  microphone at 16 kHz, battery, USB power, chip temperature, buttons, clock) from a button press
  (countdown red, red, green) to a second press; no processing on the stick. Five swings, download
  over USB (`web/experiment.html`, Web Serial), report with `sim/exp_report.py`. First a separate
  build (`sticks3_exp`); **since 2026-12-04 the Experiment mode of the StickS3 firmware** (below). **Run on the stick
  (2026-12-04): five practice swings, no ball, everything recorded (docs/10 §11).** Findings: IMU
  1592.6 Hz, 0 lost; mic and IMU aligned within ~1 ms; the stick's X along the shaft and its roll
  270° (not 60°); 3 of 5 addresses never still; no rest after any swing; the gyro never clipped,
  the accelerometer's shaft axis clipped at 16 g in every swing; the downswing whoosh 31–47 dB over
  the mic's floor. **The user: "use what we have for preliminary findings to update the other
  app"** → preliminary Experiment step 2: the normal StickS3 firmware's detector `lc-0.2`
  (docs/10 §11.3: a `follow` end 2 s after the downswing, "Ready" under 30 °/s, zero bias at a
  moving address, roll 270°). Next: the same recordings at the range with a ball (docs/10 §12).
  Everything built before stays as context.
* **One StickS3 firmware, two modes (the user, 2026-12-04):** "combine both the swing and the
  experiment into one app that I can change to using the side button on the s3 … the larger side
  button opposite the power button". Swing mode (the GolfSense app) and Experiment mode (the
  recorder); **KEY2 pressed twice** switches (saves the mode in NVS and restarts; docs/03 §6.1).
  KEY2's single press now acts after 0.5 s. Flash layout of the recorder (recordings survive).
  Built and tested on the PC; not yet run on the stick.
* **2026-11-30: new brief `../sse-gl1-update.md`** (the user's). It uses Sony's SSE-GL1 as a
  benchmark for the existing StickS3 / BMI270, and applies to **Parts 1 and 2 only**. Part 3
  stays our own device. The brief comes first; the Part 3 study of a lighter clamp close to the
  shaft is paused. If the scope is unclear, ask the user.
* **G3.2 review (2026-12-03): `docs/09_g32_review.md`.** The user's G3.2 brief against the project
  (main gap: capture/segmentation too strict and silent; proposed lifecycle detector), the user's
  G3.2 mount (stick on 2 M2 screws only; 15/16 mm bore needs a liner; ~38–40 g with the stick [A]),
  conflicts 6–8, and the proposed order of work.
* **G3.2 steps A–D done for the StickS3 (2026-12-03; the user's go-ahead, StickS3 only):
  `docs/09_g32_review.md` §6.** Lifecycle detector (no still address; Python reference, C++
  twin, equivalence check), schema-2 records (class, events with confidence, metrics with
  status, follow-through, total, clipping by phase), rejects shown with the reason on the stick
  and in the app, manual recording, raw export of the last motion, StickS3 default mount
  (IMU X along the shaft). Thresholds unvalidated (`lc-0.1`; `lc-0.2` set three of them from the
  five recorded practice swings, docs/10 §11.3). `p3` unchanged
  in behaviour.
* **First swings on the stick (2026-12-03):** the stick reset after each swing (task watchdog:
  the analysis's double `pow()` calls). Fixed in `39f8089`; waiting for the user's test.
* **3D view of the swing (2026-12-03, docs/09 step F; the user's request):** the StickS3 sends the
  club's orientation after each swing (`{"t":"trace"}`, docs/03 §5.2); the app shows "Swing in 3D"
  under the result (`web/swing3d.js`): head path by phase, club and face at a chosen moment, three
  camera views, replay. Orientation only (still hands). Not yet run on the stick.
* **StickS3 shaft cradle (2026-12-02): `docs/07_sticks3_cradle.md` v0.1**, model
  `sim/sticks3_cradle.py`, STLs in `sim/out/cad/sticks3_cradle*.stl`. Snap-in tray on a lined
  V-groove, two zip ties, roll arrow; 32.7 g with the stick. Not yet printed. M5Stack's IMU
  diagram puts X (not Y) along the stick: calibrate the mount per club.
* **Benchmark and audit (2026-11-30): `docs/06_benchmark.md` v0.1.** Firmware audit against the
  brief, feasibility matrix of the SSE-GL1 outputs, five brief-vs-design conflicts (open, for the
  user), missing real-world measurements mapped to gates A–H and HW-1…HW-8. Next: P0 capture
  tooling (`../WORKLOG.md` step 3).

## Where things stand
| Part | State |
|------|-------|
| Part 1 design | **v0.3** in `docs/01_design_requirements.md`; iterations in `docs/02_iteration_log.md` |
| Part 1 simulation | `pytest sim/tests` passes (121 tests, all parts, 2026-12-04). v0.3 meets every requirement for beginner / female 15 hcp / average male (driver ≤ ≈ 100 mph, irons ≤ ≈ 75 mph). Tempo is accurate at every speed |
| C++ analysis | Matches Python on 14 test recordings (double, float, streaming capture); the StickS3 lifecycle detector matches its reference on 23 scenarios (`sim/compare_lifecycle.py`, double and float) |
| **Part 2 design** | **v0.3** in `docs/04_presentation_design.md`: coverage zones, one cue per swing, 3 feedback modes, phone and device screens. All checks pass (§8 there) |
| Firmware | Two builds from one source tree via a board layer (`board.h`):<br>• `sticks3` (M5Unified): 1,019.6 kB flash, 62.3 kB RAM (two modes, Swing and Experiment, docs/03 §6.1; with P0, the lifecycle capture `lc-0.2` and the 3D trace, built 2026-12-04; 2 MB program + ~6 MB LittleFS);<br>• `p3` (product board: LSM6DSV320X driver, ST7789 via M5GFX, power management): 764.8 kB, 34.6 kB RAM (behaviour unchanged by P0 and the lifecycle work; +1.4 kB of shared screen code).<br>Zones, feedback modes and the screen are in both. `sticks3` has run on the stick (reset after each swing, fixed in `39f8089`, retest pending); `p3` has not run on hardware.<br>**P0 (StickS3, `docs/06_benchmark.md` §6):** full BMI270 register readback, I2C / FIFO diagnostics in `status`, `bench <hz> <s>` over USB serial (200–1600 Hz, framed dump with CRC32), raw swing export with `k0`, gaps and the mount; host tool `sim/raw_report.py`.<br>**Lifecycle (StickS3, `docs/09_g32_review.md` §5–6):** capture without a still address, schema-2 records, `reject` messages and "No swing" screens, `rec` (manual recording), raw export of the last swing and the last reject, StickS3 default mount.<br>**3D trace (StickS3):** `{"t":"trace"}` after each swing; reset reason in `hello`<br>**Experiment step 1 (StickS3, `docs/10_experiment.md`):** the Experiment mode of `sticks3` (until 2026-12-04 env `sticks3_exp`): raw recordings of every sensor to flash, USB commands `exp ls|get|rm|time|info|mic|cd`. Ran on the stick as `sticks3_exp`: five recordings (docs/10 §11). The two-mode build has not run on the stick yet |
| Web app | Now / Session / Progress / Setup, with the demo history. Schema 2: rejects shown with the reason, partial swings listed but not counted, follow-through; Setup → "Record 5 s", "Raw data of last motion". "Swing in 3D" card under the result (also in Demo). The Web Bluetooth path is untested with the sensor.<br>**Experiment download page** `web/experiment.html` (Web Serial, desktop Chrome/Edge): clock, list, ZIP download (.gsx, CSVs, WAV, metadata), delete; tested in Chromium against a simulated stick |
| **Part 3 design** | **v0.5**, with v0.6 in progress (clamp redesign, snap fits), in `docs/05_product_design.md`. Clip unit, 52 × 25 × 13.7 mm, 22.8 g with the v0.3 band in the CAD (the side module would have made it 35.9 g):<br>• ESP32-S3-MINI-1-N4R2;<br>• LSM6DSV320X at 1.92 kHz;<br>• ER-TFT1.14-2 screen (same panel type as Part 2);<br>• 502030 cell, 250 mAh;<br>• MCP73831 charger with load sharing;<br>• RT9080 LDO;<br>• USB-C.<br>Clamp: lined V-groove + strap, fits 12.5–16.5 mm shafts; **the tensioning mechanism is open again** (torsion bar not buildable, side module does not close). The CAD still shows the v0.3 band. Electronics as code in `hw/`: netlist, design-rule check, BOM, schematic sheets, and a **KiCad schematic** (`hw/kicad/`). **KiCad 10 is installed: its ERC passes with 0 violations and its own netlist matches the design.** The module uses its real pads. The display and IMU are checked against their datasheets. Concept CAD and STLs in `sim/out/cad/`. **No PCB or hardware yet** |

## Part 3 checks (virtual)
* `hw/check.py`: 13 electrical rules pass, with one written waiver: the display's
  3.3 V operating max vs the 3.37 V rail (R-P11). Real bugs found and fixed:
  * v0.2: the charger's 5 V status output would have driven a 3.6 V GPIO;
  * v0.2: the backlight was driven straight from a GPIO;
  * v0.3 (found from the datasheet in v0.5): R11 = 10 Ω would have driven the 20 mA-max
    backlight LED at up to 46 mA. Now 24 Ω, and checked by E13.
* **Display datasheet (v0.5):** the FPC pin order assumed before was wrong at all 8 pins.
  It is now corrected in `hw/design.py`.
* **IMU datasheet DS14623 (v0.5):**
  * pins, supplies and the SPI limit match the design;
  * it exposed two wake-on-motion firmware bugs, both fixed. The threshold was 4× too
    sensitive (31 mg, not 125 mg), and the accelerometer stayed in high-performance mode,
    which gave ~40 days of standby. It now uses low-power mode 1 at 15 Hz.
* **KiCad 10 (v0.5):**
  * the first ERC found that KiCad could not open the file, plus 4 pin-type errors and a
    missing footprint;
  * all fixed: **ERC 0 violations**, KiCad's netlist = `design.py`, ESP32 pads = KiCad's
    symbol (65).
* `sim/product_cad.py`:
  * fits every shaft from 12.5 to 16.5 mm with no clashes;
  * antenna keep-out clear;
  * mass and inertia computed;
  * STL and drawings written.
* `sim/study_product.py`, with the chosen parts:
  * clamp force: 381 N normal force needed. With friction on the shaft modelled, the v0.6 strap needs 140 N at the lever end (`clamp_mech.py` D). With the side module's own mass added: 315 N instead of 191 N for the worst target golfer, 272 N at the cam vs a 242 N cap;
  * liner modes ≥ 691 Hz;
  * swing weight −0.9 to −1.4 points;
  * battery 5.6 h typical / 2.7 h worst, standby ~235 days (display and IMU currents now from their datasheets);
  * memory 1.29 MB of 2 MB.
* Accuracy with the product IMU: every Part 1 requirement passes for every golfer
  and club, except the face angle for scratch/tour drivers (2.05–2.24°, marginal).
* KiCad: `hw/kicad_export.py` re-reads the generated schematic. Its connectivity matches the netlist (34 nets); every pin is labelled or flagged; no symbols overlap. It then runs KiCad's ERC and netlist export.
* Product firmware:
  * the FIFO assembler host test passes;
  * measured analysis memory is 1.64 MB of the 2 MB PSRAM (budget 1.7 MB);
  * both builds compile;
  * the screen draw calls are still identical (D-5).
* **Clamp mechanism (v0.6, `sim/clamp_mech.py`):**
  * detailing showed the v0.3 band + lever **cannot be built**: the spring needs ~720 N·mm
    (Ø9 × 23 mm, not the 3 × 5.5 mm housing drawn), the band holes tear out, and the
    stainless band bends permanently on small shafts;
  * **friction on the shaft (capstan):** while the lever closes, the strap slides round the
    shaft and its tension falls off from the lever end (to 26–56 % at the far end). The clamp
    needs 140 N at the lever end (+10 % → 154 N), not 99 N, and the springs must sit at the
    lever end;
  * **the hidden torsion bar (chosen 2026-11-30) cannot be built:** lever end overloaded
    (899 N) with the spring at the far end; bent ends at 2381 MPa vs 1618 MPa allowed; with
    the lever on the arm, the bar would reach 106 % of Sut;
  * **side module:** sized with the cam at the strap's entry it needed two Ø7.3 × 18.1 mm springs.
    **Laid out, it does not close** (`clamp_mech.py` F): the strap arrives 34–47° off the springs,
    so a roller turns it and the cam grips further on. That leaves 165 N needed at the cam and no
    2- or 4-spring set that fits. Its ~13 g sit ~21 mm from the shaft axis: unit 35.9 g (limit 30),
    clamp load ×1.65, 272 N at the cam vs a 242 N cap. An estimate settles only with friction ~1.0;
  * the buckle search now applies the thumb limit before picking the spring (bug fix).
    The CAD still shows the v0.3 band.
* **Snap fits (v0.6):** 4 hooks, 1.33 % strain (1.5 % allowed), retention 183 N; checked
  for clashes in CAD, including while snapping in.
* `pytest sim/tests`: 62 pass (2026-12-02; 6 of them the StickS3 cradle).
## Part 2 checks (all in the virtual environment)
* `web/dev/tests.html`: 15 checks pass (IR-3 raw export added 2026-11-30; the schema-2 flow and
  the reject raw export 2026-12-03).
  * UX-3 on 120 simulated learners.
  * JS = C++ on 38,400 swings.
  * Contrast in both themes, timing, DOM.
* `web/dev/device.html`: 7 checks pass.
  * 35 StickS3 screen states (10 for the lifecycle: ready, recording, "No swing", partial
    swing) drawn with the real M5GFX glyphs: nothing clipped or overlapping, contrast ≥
    4.66 : 1, verdict 18 px, tempo 46 px.
  * `ui.cpp` built on the PC draws the identical 1,484 calls.
* `sim/study_feedback.py`: zone controller variants scored on the population
  (v0.2 step controller vs v0.3 coverage zones).

## Next
0. **Experiment (the user's current task, `docs/10_experiment.md`):** step 1 done (five practice
   swings, §11); preliminary step 2 done (`lc-0.2`, bin `golfsense_sticks3_v0.4.0_lc02_b626e5c`).
   Two-mode firmware sent (Swing / Experiment, side key twice). Next (§12): the user records at the
   range with a ball, in Experiment mode (the strike
   sound, the impact with the shaft axis clipped, a real finish, a real address); the report
   replays each through `lc-0.2`. Wanted: the club's name, a charged battery.
1. **Part 3 → v0.6** (doc 05 §11):
   * **Clamp: the user's decision (R-P13).** Neither the torsion bar nor the side module works
     with today's assumptions. Options: measure liner and strap friction and the strap's stretch
     first (HW-P9); a lighter clamp close to the shaft; or revisit P3-2's 2× impact margin or
     P3-4's 30 g. Snap fits are done.
   * In KiCad 10:
     * choose a top-contact 8-pin FPC connector (R-P12);
     * lay out the PCB.
   * Print a prototype; run HW-P9 (strap) first, then HW-P1/P2/P4.
   * First boards: flash `p3`, then check `WHO_AM_I`, the FIFO tags, display offset,
     backlight, battery cut-off and wake-up.
2. **The StickS3 has arrived (2026-12-03). Bring-up guide: `docs/08_bringup.md`** (flash from
   Chrome with the merged image, the app on GitHub Pages, bench checks with `sim/bench_capture.py`,
   cradle, mount calibration, first swings). The plan for the brief's gates: `docs/06_benchmark.md` §5:
   * Print the cradle's fit test, then the cradle (`docs/07_sticks3_cradle.md` §5–6).
   * Flash, and run the "to check first" list in `firmware/README.md`.
   * Flash the lifecycle build (merged image `…_c4975ea…`), then send the serial `window …` and
     `no swing: …` lines of a few real swings, and labelled manual recordings (app "Record 5 s",
     then "Raw data of last motion"): they tune the detector (`docs/09_g32_review.md` §6).
   * Gate A first: `bench 1600 30` (and 200 / 400 / 800) still on the desk, with BLE connected,
     then `python sim/raw_report.py bench <serial log>`. Then six-face (`raw_report.py sixface`),
     then slow and faster swings with raw exports (`raw_report.py swing`).
   * The hardware tests HW-1…HW-8 (design §8).
   * Check the screen outdoors at 40 cm (P2-N3).
   * Re-fit the speed lever against a launch monitor (FR-11) and the impact
     thresholds (HW-7); feed both back into the simulator.
   * Re-run `study_feedback.py` on real session logs (P2-N1).

## How to re-run the checks
* Project folder: `C:\Users\alvin\Downloads\diy-work` (moved 2026-11-29). Preview server config: `.claude/launch.json` (recreated).
* Python venv (temp folder, may be cleared): rebuild with
  `sim/setup_env.ps1 -VenvPath C:\venvs\golfsim`, then
  `pip install ziglang platformio manifold3d trimesh kiutils`.
* PlatformIO keeps its toolchains in `C:\Users\alvin\.platformio`.
* KiCad 10.0.8 is installed per user at `%LOCALAPPDATA%\Programs\KiCad\10.0` (winget `KiCad.KiCad`).
  `hw/kicad_export.py` finds `kicad-cli` there, or through the `KICAD_CLI` variable.
  KiCad's default global library tables were copied to `%APPDATA%\kicad\10.0`.
* Part 1: `python -m pytest sim/tests`; `python sim/compare_cpp.py --float --capture`;
  `python sim/compare_lifecycle.py [--float]` (StickS3 lifecycle). `pytest` rewrites the KiCad
  files in `hw/kicad/` (new UUIDs): `git checkout -- hw/kicad/` before committing.
* Cloud (Linux) session: `bash sim/setup_env.sh /home/user/venvs/golfsim`, then
  `/home/user/venvs/golfsim/bin/pip install ziglang platformio`. The cloud environment
  "golf-swing-analyzer" (personal, 2026-11-30) allows the PlatformIO registry
  (`api.registry.platformio.org`, `dl.registry.platformio.org`) and runs these two steps as its
  setup script; the Default environment blocks the registry.
* Raw data (P0): `python sim/raw_report.py bench|swing|sixface … [--out DIR]` (docs/03 §3.1, §7).
* Experiment step 1: `python sim/exp_report.py <ZIP | folder | .gsx> [--out DIR]` (docs/10 §6).
* Part 3: `python sim/clamp_mech.py` (clamp mechanism, strap friction, torsion-bar and side-module checks, snap fits; ~1 min); `python hw/check.py`; `python hw/kicad_export.py`; firmware `pio run -d firmware -e p3` (and `-e sticks3`); `python sim/product_cad.py` (seconds), then `python sim/study_product.py`
  (≈ 3 min; `--skip-imu` for the quick part).
* Part 2:
  * `python sim/export_feedback_vectors.py` and `python sim/export_device_log.py`;
  * `python sim/study_feedback.py --export` (≈ 50 min the first time, cached
    afterwards);
  * then serve `web/` and open `/dev/tests.html` and `/dev/device.html`.

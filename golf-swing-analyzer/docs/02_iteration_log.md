# Iteration log

Each iteration = design (doc 01) → simulate (`sim/`) → findings → changes.
Numbers come from `sim/results/summary.md` (30 Monte-Carlo swings per cell,
each with its own random swing variation and random sensor errors) and from
targeted checks run while debugging. "p95" = 95th-percentile absolute error.

---

## Iteration 1 → 2 (2026-11-28)

### Problems found and what changed

| # | Finding (evidence) | Change in v0.2 | Type |
|---|--------------------|----------------|------|
| F1 | **Gyro saturates for average golfers.** With the screen facing the target (0°), the swing rotation lands on one gyro axis. Average male (93 mph driver): worst-case single axis 2224 °/s vs the ±2000 limit; 8–13 ms of clipping per swing | Turn the stick **60° about the shaft** on the butt-end adapter. Sweep of 0°…90° in 15° steps: the worst case for 93 mph drops to 1966 °/s (inside the limit). 45° is worse than expected (2199 °/s), because the face rotates *while* the club is fastest and passes the swing vector over one axis | Hardware (mount) |
| F2 | **Shaft mount saturates the accelerometer.** Below the grip: 35–43 g peak for 93 mph vs 22 g at the butt end (both above ±16 g) | **Butt-end mount confirmed.** Shaft mount dropped | Hardware |
| F3 | **When the gyro does clip, the face angle is wrong** (tour player: +5° error); a curve fit across the clipped peak fails because the clipping runs through impact | **Cross-axis reconstruction**: the swing rotation is perpendicular to the shaft and its direction turns at minus the roll rate (roll axis never clips), so the clipped axis = clean axis × tan(direction). One tour test swing: face error 5.1° → 1.0°. 30 scratch swings at the 0° mount: p95 11.8° → 8.6° (the geometry is ill-conditioned there); combined with the 60° mount: 1.9° | Software (SR-10) |
| F4 | **Strapping misalignment** (~3°) gives a 4° shaft-angle error and leaks swing rotation into the roll reading (+9 % closure rate) | **2-pose mount calibration** (SR-9): hold the club vertical (gives the shaft axis), then lay it flat with the face up (gives the face normal). Residual ≈ 0.7°. Shaft-angle p95 3.3–5.4° → 1.8–2.4°; backswing-angle p95 3.1–4.3° → 1.6–1.8°; closure-rate p95 110–161 → 36–58 °/s | Software + procedure |
| F5 | **Face angle needs the exact impact instant.** At 1000–3000 °/s closure, the 0.6 ms between samples (1600 Hz) is 0.6–1.9° of face rotation | Propagate the attitude from the last clean sample to the detected impact time (sub-sample). Keep **1600 Hz** (800 Hz and 400 Hz raise face and impact-time errors) | Software |
| F6 | **Top of backswing smeared by tremor.** The club approaches the top slowly (rate ∝ time²), so the zero crossing moves ±9 ms. Decomposition: a perfect sensor gives the same error, so it is the motion itself, not the sensor | Top = **onset of the downswing**, extrapolated from a fit of its first 2–15 % (the downswing starts sharply). Driver top p95 8.4 → 1.0 ms; tempo-ratio p95 0.11 → 0.02 | Software |
| F7 | **Putting takeaway hard to time** (12° stroke vs hand tremor): p95 24 ms | Putt-mode onset fit over 5–30 % of the stroke: p95 ≈ 10–11 ms, ratio p95 0.04–0.05. Limited by tremor, not the sensor (no-tremor error 1.6 ms) | Software |
| F8 | **The ω×length speed model is golfer-dependent** (+2.5 to +7 % bias, p95 up to 10 %; it assumes a fixed hand-speed share) | **Rigid-body speed** (`v_head = v_sensor + ω × r`, with v_sensor from strapdown integration from address) becomes primary; ω×L is kept as a fallback | Software |
| F9 | **ODR error** of ±1.7 % (datasheet) shows directly in the times: backswing-time p95 12–16 ms without calibration vs 1.8–3.5 ms with it | Keep SR-4 (rate measured against the ESP32 crystal) | Confirmed |
| F10 | Gyro gain error ±2 % without CRT: backswing-angle p95 rises by ≈ 1° (4.3 → 5.4° beginner) | Keep SR-3 (CRT at first boot) | Confirmed |

### Fixes to the simulator itself (verification environment, not the design)
* The follow-through started with an instant change in angular
  acceleration. This made a 1.8 g step that the impact detector mistook for a
  ball strike on practice swings. Now the acceleration carries on smoothly.
* The Part 3 IMU (LSM6DSV320X) is modelled as the merged low-g + high-g
  output the firmware would build. With only the noisy high-g channel, the
  stillness detector never triggered.
* A unit test caught a 50 ms start-up transient in the tremor generator. It
  does not affect swings, which start ≥ 1.2 s into a recording.

### Things v0.2 still cannot do (Part 1 limits with the M5StickS3)
See the validation results below: faster swings (scratch, tour, long drive)
still exceed the BMI270's ±2000 °/s on the fastest axis for 10–30 ms.
Reconstruction recovers part of that, but those swings are flagged
"low confidence" (FR-9). That is the main argument for the Part 3 IMU.

---

## Validation of v0.2

Source: `sim/results/summary.md`. There were 2490 simulated recordings,
with the same random swings and sensor errors in every design (paired
comparison).

> **Note on the comparison.** The campaign's "v0.1" row is the v0.1
> *hardware/configuration* (0° mount, no mount calibration, no
> reconstruction) running the *v0.2 algorithms*. So the table isolates the
> configuration changes. The algorithm-only gains (F5–F7) were measured
> before/after with targeted checks; they are quoted in the table above.

### Requirement check (95th-percentile |error|; ✔ pass, ✘ fail)

| Golfer · club | True speed | v0.1 config | **v0.2** | Part 3 IMU (LSM6DSV320X) |
|---|---|---|---|---|
| Beginner · driver | 65 mph | ✘ speed 5.3 %, ✘ backswing 4.3° | **✔ all** (speed 2.7 %, face 1.2°, Td 2.0 ms) | ✔ all |
| Female 15 hcp · driver | 80 mph | ✔ all | **✔ all** (speed 2.4 %, face 1.2°) | ✔ all |
| Avg. male · driver | 93 mph | ✘ face 4.0°, ✘ backswing 3.1° | **✔ all** (speed 3.3 %, face 1.6°) | ✔ all |
| Scratch · driver | 111 mph | ✘ speed 19 %, ✘ face 11.8° | ✘ speed (p95 4.7 % but σ > 2 %), ✔ face 1.9° | ✔ all |
| Tour · driver | 115 mph | ✘ | ✘ speed 8.4 %, ✘ face 3.2° | ✔ speed 2.5 %, ✘ face 2.7° |
| Long drive · driver | 141 mph | ✘ | ✘ | ✔ speed 2.1 %, ✘ face 2.4° |
| Beginner / female / avg · 7-iron | 52–74 mph | ✘ on 2 of 3 | **✔ all** | ✔ all |
| Scratch · 7-iron | 87 mph | ✘ | ✘ speed 5.9 % | ✔ all |
| Beginner / avg · wedge | 47–67 mph | ✘ | **✔ all** | ✔ all |
| Putting | 3 mph | tempo ratio 0.05; backstroke time 11.0 ms | **✔ revised PR-7** (ratio 0.05, face 0.4°) | same |

* **Tempo (the main muscle-memory metric) is accurate for every golfer,
  tour included.** Backswing time p95 ≤ 3.9 ms, downswing time ≤ 2.0 ms,
  ratio ±0.02. Gyro saturation does not affect it.
* **Detection:** 100 % of swings detected. 0 of 120 non-swing motions
  (waggle, half motion, ground tap, walking) counted. 0 % false impacts on
  practice swings. 100 % of FIFO-overrun swings flagged low confidence.
* **Factor study (avg. male, driver, face-angle p95):**
  * Mount roll: 0° → 4.0°, 45° → 2.9°, 60° → 1.7°.
  * Sample rate: 1600 Hz → 4.0°, 800 Hz → 4.4°, 400 Hz → 5.3° (impact-time
    error 0.3 / 0.6 / 1.9 ms).
  * Without ODR calibration, backswing-time p95 = 12.0–16.1 ms (fails PR-1).
  * Mount calibration: closure-rate p95 161 → 46 °/s; shaft angle 4.3 → 2.4°.
* **Saturation thresholds (truth sweep, driver):**
  * Gyro at 0° roll: first clips at 84 mph. At 45°: 89 mph. **At 60°: 106 mph.**
  * A ±4000 dps gyro does not clip up to 149 mph.
  * Butt-end accelerometer: first clips at 89 mph. Shaft mount: below 63 mph.

### PR-6 answer: valid range of v0.2 on the M5StickS3
**Driver up to ≈ 100 mph, irons up to ≈ 80 mph.** That covers beginners,
almost all female amateurs, and most male amateurs: more than half of male
golfers are at 87–103 mph [S8]. Faster swings still get accurate tempo;
their speed and face values are flagged "low confidence" (FR-9).

### Requirement changed in this iteration (approved by the user)
* **PR-7 (putting).** It was "backstroke and forward-stroke time ±10 ms". It
  is now **"tempo ratio ±0.10, times ±15 ms"**. Reason: the timing floor is
  hand tremor, not the sensor. A perfect sensor gives the same 10–11 ms; with
  no tremor the error is 1.6 ms. The ratio, which is what the golfer sees, is
  accurate to ±0.05. HW-2b will measure the real tremor.

---

## Open items → iteration 2 → 3

| # | Item | Why |
|---|------|-----|
| N1 | Bench and field data: HW-1 (axes), HW-2b (tremor), HW-7 (impact signature), HW-8 (0/45/60° mount) | The simulator's [A] assumptions set the 60° optimum, the putting floor and the impact detector margin |
| N2 | Swing model: out-of-plane motion, smooth transition at the top (the model has an acceleration step there; it doesn't affect the gyro-based metrics), left-handed golfers | The real swing is not planar |
| N3 | Validate hand speed (M5) | The butt-end accelerometer clips in 97 % of avg-male swings, which affects the sensor velocity |
| N4 | Part 3 IMU face error at tour speed (2.4–2.7°) | Probably impact timing × 2000+ °/s closure. Try the LSM6DSV320X's higher ODR (up to 7.68 kHz) |
| N5 | Firmware + web app (rest of Part 1) | Waiting on the transport decision (Q1) |

---

## Iteration 2 → 3 (2026-11-28): shaft clamp

**Trigger:** user decisions.
* The device must clamp on the **shaft as close as possible below the grip**
  (commercial design); the butt end is rejected.
* Android phone → BLE.
* Right-handed for now; PR-7 approved.
* No hardware yet.

Study: `sim/results/shaft_study.md` (20 swings per cell × 7 golfer/club cases ×
15 designs). Validation: `sim/results/summary.md` (30 swings per cell).

### Findings and changes

| # | Finding (evidence) | Change in v0.3 | Type |
|---|--------------------|----------------|------|
| G1 | **The accelerometer clips for 35–70 ms of every full downswing** at the clamp (≈ 0.20 m below the hands; starts at ≈ 63 mph). Rigid-body speed with the v0.2 method: bias −6 to −25 % | Rigid-body speed dropped for the BMI270 build | Software |
| G2 | **A lever-arm transfer fix did not rescue it.** The fix moves the measurement to the hands with the gyro and fills the clipped hand acceleration. Result: p95 still 9–15 %, because the gaps are too long to interpolate | Kept in the simulator as an option (`acc_reconstruct`), not ported | Rejected idea |
| G3 | **The gyro-only speed model works.** `v = ω × (L' + lever)` has σ ≈ 1.5–2 %. A per-club lever fitted on simulator truth (driver 0.143 m, 7-iron 0.131 m, wedge 0.138 m; ±0.006 m between golfer types) removes the bias | Primary speed method (SR-12); launch-monitor calibration added (FR-11) | Software |
| G4 | **Impact detected 5 ms late at 45–60° roll.** The accelerometer axes are already pinned at −16 g when the ball is struck, so the shock barely shows (2–3 g/ms). Simply lowering the threshold to 2 g/ms caused *early* triggers on fast swings | **Dual detector** (SR-13): accel jump > 6 g/ms OR raw-gyro magnitude drop > 80 °/s per ms. Margins over 20 swings per case: pre-impact jerk ≤ 3.7 g/ms, pre-impact gyro drop ≥ −25 °/s per ms; at impact −200 to −355 °/s per ms; practice swings ≥ −22. Impact timing p95 back to ≤ 0.8 ms | Software |
| G5 | **The gyro reconstruction's jumps look like an impact** if the detector uses the reconstructed gyro (up to 1300 °/s per ms before impact) | The detector uses the raw gyro magnitude | Software |
| G6 | **60° roll is still the best gyro orientation on the clamp.** The rotation is the same everywhere on a rigid club. Face p95, average male: 0° 2.0°, 45° 1.2°, 60° 1.1°, 90° 1.9° | Keep 60° | Hardware |
| G7 | **Part 3 IMU (LSM6DSV320X) on the clamp:** no clipping; rigid speed p95 ≤ 2.9 % for every golfer, hand speed ±0.5 m/s | Documented as needed for full spec on the clamp (design §10) | Part 3 |

### Validation of v0.3 (p95 against limits; full table in `summary.md` §5)

| Golfer · club | Speed (gyro model) | Face | Tempo | Verdict |
|---|---|---|---|---|
| Beginner · driver (65 mph) | 3.6 % | 1.2° | Td 1.9 ms | ✔ all |
| Female 15 hcp · driver (80) | 2.1 % | 1.2° | 1.4 ms | ✔ all |
| Avg. male · driver (93) | 3.4 % | 1.2° | 1.4 ms | ✔ all |
| Scratch · driver (111) | 3.0 % | **2.1°** | 1.4 ms | ✘ face (marginal) |
| Tour · driver (115) | **5.2 %** | **2.9°** | 1.7 ms | ✘ speed, face |
| Beginner / female / avg · 7-iron | 2.9–4.4 % | ≤ 1.5° | ≤ 1.7 ms | ✔ all |
| Scratch · 7-iron (87) | 4.3 % (σ > 2 %) | 1.3° | 1.6 ms | ✘ speed repeatability |
| Beginner · wedge | 4.3 % | 1.1° | 2.0 ms | ✔ all |
| Avg. male · wedge (67) | 4.1 % (σ 2.1 %) | 1.2° | 1.4 ms | ✘ speed repeatability (marginal) |
| Putting | ratio ±0.05 | 0.4° | Tb 11 ms | ✔ (revised PR-7) |
| Non-swings / practice / FIFO gap | 0/120 false swings; 0 % false impacts; gaps 100 % flagged | | | ✔ |

**PR-6 answer for v0.3 (BMI270 on the shaft clamp):** driver up to ≈ 100 mph and
irons up to ≈ 75 mph meet every requirement. Tempo is accurate at every speed.
Wedge speed repeatability is marginal (σ 2.1 % vs 2 %).

**C++ port:** updated to v0.3 (dual detector, per-club lever, clamp defaults).
It matches Python on 14 test recordings in both double and float builds
(largest differences: 9 µs in time, 0.0002 in tempo ratio, 0.0002 °/s in rate).

### Open items → iteration 3 → 4
| # | Item |
|---|------|
| N1 | Hardware tests HW-1…HW-8 once the StickS3 arrives; first, re-fit the speed lever (FR-11) and the impact thresholds (HW-7) |
| N2 | Swing model: out-of-plane motion; smooth transition at the top |
| N4 | Part 3 IMU face at tour speed (2.5°): try a higher ODR |
| N6 | ~~Firmware + web app~~ → done in simulation/compile terms, see below |

### Implementation of v0.3 (Part 1 software)
* **Streaming capture** (`swing_capture`): cuts address + motion + finish windows
  from the live stream. Streaming all 14 test recordings through it and analysing
  each window finds the same swings as the full-recording analysis. Metrics agree
  within 1 ms / 0.25° / 0.01 mph. The small differences come from the address
  slice the live capture keeps.
* **Firmware** compiles: 920 KB flash, 36 KB static RAM, zero warnings in our
  code; library versions pinned. Not yet run on a StickS3.
* **Web app**: tested in a browser at phone size, light and dark, with the demo
  replaying 30 simulated swings. Checked: history survives a reload, the charts
  show tooltips, speed calibration fits the lever (demo: 0.158 m vs default
  0.143 m), no console errors. Fixed during testing: page wider than the phone
  (table in a CSS grid); axis title collision; the hero card compared a putt
  with the driver target after a reload; the speed box not hiding for putts.

## Part 2 iterations (2026-11-28): data presentation

Full detail in `docs/04_presentation_design.md` §8–9. In short:

| Round | Finding (virtual test environment) | Change |
|-------|------------------------------------|--------|
| P2 v0.1 → v0.2 | Contrast below 4.5 : 1 for small tertiary text and button text; CRLF in the C++ vectors | New `--text-3` / `--accent-bg` tokens; LF vectors |
| P2 v0.2 → v0.3 | UX-3 as first written ("50–80 % in every session" for one learner) tests binomial noise: an ideal controller passes only ~6 % of the time | UX-3 restated on 120 simulated learners (38,400 swings through the full Part 1 chain) against an ideal-controller baseline |
| P2 v0.2 → v0.3 | Step-based zone adaptation lags: first 10 swings of a beginner 36 % / 41 % in zone; putting sessions in band 47 % (ideal 76 %) | **Coverage zones**: the width covers 80.6 % of the last 10 swings per metric; start at the widest zone. Now 61 % / 68 % and 94 % / 71 % in band (ideal 93 % / 76 %) |
| P2 v0.2 → v0.3 | Device and phone could disagree at a zone edge (unrounded vs recorded values) | The device judges the recorded values and sends the verdict in the record; the phone shows it |
| P2 v0.3 | Device screen: legibility at 40 cm on a 241.6 ppi panel needs capitals ≥ 18 px (16 arcmin) | Verdict in FreeSansBold 12 pt, tempo in the 46 px 7-segment font; short device wording of each cue |

Test tools added: `sim/study_feedback.py` (population, compiles the real
`feedback.cpp` and variants), `web/dev/device.html` (pixel-exact StickS3 mock
with the M5GFX glyphs; layout, contrast and size checks), and
`sim/export_device_log.py` (builds `ui.cpp` on the PC; its draw calls must equal
the mock's).

### Open items → Part 2 v0.4
| # | Item | Plan |
|---|------|------|
| P2-N1 | The learner population is a model (time constants, spreads) built from the Part 1 golfer profiles, not recorded beginners | Re-run `study_feedback.py` on real session logs once the sensor is in use |
| P2-N2 | Whether coverage zones help *learning* (retention), not only keep success at ~65 %, is not testable in simulation | Field test: zone feedback vs plain numbers, retention session after a week |
| P2-N3 | 16 arcmin floor taken from secondary sources (ISO 9241-303 text not accessible) | Check on the real panel outdoors (sunlight) at 40 cm |
| P2-N4 | Self-check timeout (8 s) and the learning set size (5) are design guesses | Tune with users |
## Part 3 iterations (2026-11-28): the product

Full detail in `docs/05_product_design.md` §6–8. Scope set by the user: no camera
for now, keep it simple: one clip-on unit, custom case, one clamp for every club.

| Round | Finding (virtual test environment) | Change |
|-------|------------------------------------|--------|
| P3 v0.1 | A rigid hinged arm cannot span 12.5–16.5 mm shafts compactly | Band clamp on a lined V-groove |
| P3 v0.1 | CAD fit checks: battery and display inside the antenna keep-out; PCB corners hit the case radii | Parts moved or resized |
| P3 v0.1 → v0.2 | Impact twists the unit about the shaft: up to 533 N·mm (average golfer) → ≈ 370 N clamp normal force needed (2× margin, friction 0.4). Rubber straps fail | Tensioned stainless band, ≥ 97 N |
| P3 v0.1 → v0.2 | The thumbscrew band needs 9.1 mm of take-up; the screw has 5 mm | Ladder band + over-centre lever + spring: 97–210 N whatever hole is hooked |
| P3 v0.1 → v0.2 | 3.84 kHz needs 2.6 MB of analysis memory (module: 2 MB PSRAM) | 1.92 kHz + float analysis: every requirement passes for the target golfers; speed now valid up to long drive |

Results (v0.2):
* **Unit:** 22.9 g; liner modes ≥ 716 Hz.
* **Club balance:** swing weight −0.9 to −1.4 points; inertia +0.5 %.
* **Battery:** 5.7 h typical, 2.8 h worst.
* **Accuracy:** face angle for scratch/tour drivers stays marginal (2.05–2.24°).

Open items are R-P1…R-P6 in doc 05 §9; the biggest is the unmeasured impact shock,
which sets the clamp force.
## Part 3, v0.2 → v0.3 (2026-11-29): real parts and the electronics

| Finding | Change |
|---------|--------|
| Electronics captured as code (`hw/design.py`) and checked (`hw/check.py`, 12 rules). E4: the MCP73831 STAT pin rises to VBUS (5.25 V) when charging ends, and the v0.2 pin map wired it to GPIO5 (max 3.6 V) | BAT54 + 10 kΩ pull-up: GPIO reads low while charging, never above 3.3 V |
| E5: the chosen display's backlight takes 30 mA; v0.2 drove it straight from a GPIO (20 mA) | High-side P-MOSFET + series resistor; the GPIO drives the gate |
| Real parts: the 250 mAh 502030 cell is 5.0 mm (stack +1 mm); the backlight is 30 mA, not the 20 mA assumed | Battery life re-checked: 5.5 h typical, 2.6 h worst; P3-5 still met |
| The taller stack moved the centre of mass 0.6 mm outward; impact torque +3 %. The clamp needs 380 N, but the v0.2 spring gave 373 N. It had been sized exactly at the old need, with no margin | 40 N/mm spring designed for 110 N (+10 %) → 423–1244 N. The study now reads the clamp force from the CAD model |
| IMU facts confirmed from ST's driver header and Zephyr: 1.92/3.84/7.68 kHz for every channel, ±4000 dps, ±320 g, `WHO_AM_I` 0x73 | `firmware/src/lsm6dsv320x_regs.h`; pinout and currents still to confirm |
## Part 3, v0.3 → v0.4 (2026-11-29): product firmware and KiCad schematic

| Finding | Change |
|---------|--------|
| The StickS3 firmware called M5Unified directly for keys, battery, display and power | Board layer (`board.h`) with StickS3 and product-board implementations; the PlatformIO env `p3` builds the product firmware; `ui.cpp` is unchanged apart from a display shim (draw calls still identical, D-5) |
| ST's driver header gave every bit field, the high-g batching bit and the FIFO tags verbatim | LSM6DSV320X driver written against it, with configuration read-back. A pure FIFO assembler merges low-g/high-g per axis (host test) |
| Measured analysis memory with the product settings: 1.64 MB, not the 1.29 MB estimated (analyzer arrays + window copies) | Product capture keeps motions ≤ 4 s so windows fit; a host test guards window ≤ analyzer ≤ ring; P3-7 still met, with a thin margin (R-P10) |
| FIFO burst wrap not confirmed for this part | One row per SPI transaction for now (~14 % of a core) |
| The netlist needed to become a real CAD schematic | `hw/kicad_export.py` writes a KiCad schematic (net-label style, footprints, power flags, no-connects) and re-reads it. Connectivity matches the netlist on all 34 nets; no overlaps. KiCad's own ERC is still to run |

## Part 3, v0.4 → v0.5 (2026-11-29): KiCad's own checks and the display datasheet
KiCad 10.0.8 was installed (winget, per user; hash verified) so that its own tools check the design.

| Finding | Change |
|---------|--------|
| KiCad could not open the generated schematic: kiutils omits the angle in property positions, and KiCad's parser requires it. The kiutils re-read was too lenient to notice | The exporter writes the angle everywhere. Every export now also runs KiCad's ERC and KiCad's netlist export against `design.py` |
| KiCad ERC: 4 errors (power outputs joined: USB-C VBUS pads; battery + charger) and 80 library warnings (no project symbol library; KiCad's global library tables not yet created) | Connector pads and the cell made passive, with a PWR_FLAG on VBUS. Project `golfsense.kicad_sym` + `sym-lib-table` written. KiCad's default global tables copied (its first-run step) |
| The module footprint `RF_Module:ESP32-S3-MINI-1` does not exist in KiCad | `RF_Module:ESP32-S2-MINI-1`: the same 65-pad land pattern, the one KiCad's own S3 symbol uses |
| U1 pins were GPIO names, so only one of the module's 24 GND pads would have been connected | All 65 pads from the module pin table, checked automatically against KiCad's symbol. GND pads stacked; 19 unused IOs flagged no-connect. **KiCad ERC: 0 violations; KiCad netlist = design.py (34 nets)** |
| The display datasheet (first copy that could be read): **the FPC pin order assumed in v0.3 was wrong at all 8 pins.** The backlight is one LED at 15 mA typical / 20 mA max, not 30 mA, so R11 = 10 Ω would have driven it at up to 46 mA. Panel logic is 8 mA, not 1.5 mA; sleep 15 µA, not 10 µA | J2 pins corrected; R11 = 24 Ω; new check E13 (LED current over rail and Vf spread). E3 gained operating-vs-absolute ratings and a written waiver for the panel's 3.3 V max vs the 3.37 V rail (R-P11). Battery re-run: 5.6 h / 2.7 h, standby ~250 days |
| The IMU datasheet DS14623 could not be fetched by the web tool (st.com and Mouser time out; DigiKey's copy is over the 10 MB fetch limit) | Downloaded from DigiKey with the user's OK (Rev 1, 212 pages) and read as text |
| DS14623: pins (Table 2), supplies (VDD 1.71–3.6 V, VDDIO 1.08–3.6 V), absolute maximums and SPI (10 MHz max; driver runs at 8 MHz) all match the design. SDx/SCx to GND and the aux pins left open are allowed | `design.py` U2 marked [DS], with operating vs absolute ratings |
| **Wake-on-motion bug 1:** one WK_THS step is 7.8125 mg by default (INACTIVITY_DUR, Table 161), not full-scale/64. The firmware's "4 ≈ 125 mg" was really 31 mg, so the unit would wake from bumps in the bag | Threshold step set explicitly to 31.25 mg; 4 steps = 125 mg |
| **Wake-on-motion bug 2:** the accelerometer was left in high-performance mode (about 200 µA), giving ~40 days of standby: fails P3-5 (≥ 3 months) | Low-power mode 1 at 15 Hz (~7.5 µA, interpolated from Table 4). Standby 37.6 µA → ~235 days. `p3` builds; 40 tests pass |
## Part 3, v0.5 → v0.6 (2026-11-30): detailing the clamp and the snap fits (in progress)
Detailing the lever for a printable prototype meant sizing every part of it (`sim/clamp_mech.py`).

| Finding | Change |
|---------|--------|
| The v0.3 spring (40 N/mm, 6 mm stroke, 240 N) stores 720 N·mm. The smallest music-wire spring for it is Ø9.0 × 23 mm; the housing drawn is 3 × 5.5 × 14 mm | — |
| The band's holes at 1.5 mm pitch in 0.3 mm stainless tear out at 240 N (1000 MPa vs 765 MPa shear strength). A 0.3 mm band on a 12.5 mm shaft strains 2.3 % (elastic limit 0.5 %), so it would take a set every clamping | — |
| Root cause: the spring must absorb the slack the adjustment leaves (w), and needs at least 2 × T_min × w of energy. A coarse ladder makes w large | Step-less adjustment: coated webbing strap + self-locking toothed cam. The spring then absorbs only slip and creep (~0.5 mm) |
| v0.6 buckle sized over every tolerance corner: 110–235 N strap tension. Eccentric 1.2 mm (stroke 2.4 mm); two Ø6.5 × 10.4 mm music-wire springs (47 % Sut; 60 % at solid, set removed); thumb ≤ 24 N; pins, cage and strap within limits | 3 tests guard it (`test_clamp_mech.py`), including that the v0.3 design stays rejected |
| Industrial cord-reinforced PU belts need ≥ 35–60 mm pulleys, so they cannot wrap a 12.5 mm shaft | Coated polyester webbing instead; its stiffness, break, cam slip and creep are assumptions until tested (R-P14, HW-P9) |
| Springs 10.4 mm long cannot sit below the case on the strap's line, and lower springs cut the strap wrap (and so the clamp force) | **Packaging choice for the user (R-P13):** a side buckle module (~34 mm wide) or a hidden torsion bar (Ø1.55 × 48 mm, ~31 mm wide) |
| Snap fits: 5.0 mm beams strain 1.61 % > 1.5 % (repeated assembly, PC/ABS) | 4 hooks, 5.5 × 0.9 × 4 mm, undercut 0.3 mm, 30° lead / 60° retaining faces, blind recesses (IP54), PCB notches. 1.33 % strain, retention 183 N. CAD clash check includes the beams' snapping-in sweep. 43 tests pass |

## Part 3, v0.6 continued (2026-11-30): the hidden torsion bar, detailed
The user chose the hidden torsion bar (R-P13). Laying it out in the strap's cross-section came first. The arm fits: the wrap rises to 110–153°, and the arm's effective length varies by only 2 % across shaft sizes. Then the force checks (`sim/clamp_mech.py` D, E).

| Finding | Change |
|---------|--------|
| **Friction on the shaft was not modelled.** While the lever closes, the strap slides round the shaft, so its tension falls off as e^(−μ × wrap) from the lever end (capstan). The far end carries 26–56 % of the lever end's tension | Strap model with friction (D): the strap's friction μ × ∫T dθ plus the V faces' reactions, solved from the strap's real end directions. The shaft stays on both faces |
| With friction, the clamp needs **140 N at the lever end** (+10 % → 154 N), not 99 N. The strap acts 190–761 N/mm stiff at the lever end, not 100–300 N/mm | The buckle is re-sized with these numbers. `study_product.py` B prints both models |
| **Torsion bar 1:** with the spring at the far end from the lever, the lever end would carry up to 894 N (cap 250 N) and need 89 N at the thumb | The springs must sit at the lever end |
| **Torsion bar 2:** a bent end carries the bar's torque as bending: 2368 MPa at the bend vs 1618 MPa allowed (Ø1.55 mm music wire, Ki 1.23). Square or splined ends on such a thin wire are not a stock process | — |
| **Torsion bar 3:** with the lever on the arm, the bar would have to store the new window's energy in two 15.5 mm halves: 106 % of Sut. A laminated strip pack fails too (its off-axis leaves are bent edgewise at the clamps) | **Hidden torsion bar dropped**; a test keeps it rejected |
| Side module re-sized (B): high preload and a low rate make the tension nearly independent of the strap's stiffness. Two Ø7.3 × 18.1 mm springs (55 N/mm, 160 N preload), eccentric 0.75 mm; **154–249 N at every corner**; thumb ≤ 21 N. The strap must enter the module level with the case side: 1.5 mm lower and further out, the wrap drops to 100–143° and no spring fits | Unit ~35 mm wide, module ~24 mm tall (estimates until it is in the CAD). Awaiting the user's go-ahead to detail it |
| The springs' size depends on assumed strap data. Strap friction 0.6 (verified) → Ø7.0 × 9.6 mm springs; strap EA known to ±30 % → Ø7.0 × 15.1 mm | HW-P9 extended: friction and capstan checks on painted and graphite shafts. R-P5, R-P14 updated. 46 tests pass |

## Part 3, v0.6 continued (2026-11-30): the side module, detailed

The user confirmed the side module (the hidden torsion bar cannot be built). Laying it out before drawing it in CAD showed that it does not close either.

| Finding | Consequence |
|---------|-------------|
| The strap reaches the pod 34–47° off the springs' vertical axis. A free roller (POM, Ø4 on a Ø1.5 mm pin) must turn it, and the cam grips it 6.8 mm further on (room for the roller and the carrier's travel). The roller cannot go higher: on a 12.5 mm shaft the strap would hit the foot's corner | `Strap` now models the roller (`strap_path`: shaft-to-roller tangent, roller wrap, pin friction). The first sizing (cam at the strap's entry) stays as `Strap(roller_r=0)` |
| Roller friction 3.2 %, wrap 106–143°, and ~15 mm more strap at full tension (strap 129–468 N/mm at the cam): 165 N needed at the cam, cap 242 N. No 2- or 4-spring set fits (OD ≤ 7.5, free length ≤ 20, thumb ≤ 30 N) | `clamp_mech.py` F; test `test_detailed_side_module_has_no_spring_set` |
| The module's parts (estimated from their sizes) weigh 9.2 g, plus ≥ 3.9 g of springs, ~21 mm from the shaft axis. Unit 22.8 → 35.9 g (P3-4: 30 g); inertia about the shaft ×1.95; the average male golfer's driver then needs 315 N, not 191 N; 272 N at the cam vs the 242 N cap | `study_product.py` B (`add_parts`, loads re-run with the module); test `test_side_module_is_too_heavy_for_its_own_load` |
| An estimate looped heavier springs back into the load. It settles only with liner and strap friction ~1.0 (2.5× today's assumption), and then at ~34 g | Friction is the biggest unknown; the clamp concept must be light and close to the shaft |
| The buckle search checked the 30 N thumb limit only after picking the shortest spring, so a heavy-lever pick could hide a workable design | Fixed: the limit is applied inside the search. B is unchanged; the first pass now finds a 19 N lever for the same Ø6.5 × 10.5 mm springs (torsion-bar check: 899 N, 73 N thumb, legs 2381 MPa) |

**State:** neither packaging option works with today's assumptions. The clamp concept is open again (R-P13), waiting for the user's decision. `pytest sim/tests`: 48 pass.


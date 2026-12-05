# Review against the G3.2 brief, and the G3.2 mount

| | |
|---|---|
| Document | 09 — Review of the project against the user's G3.2 brief; assessment of the G3.2 mount |
| Date | 2026-12-03 |
| Scope | Parts 1 and 2 (StickS3 / BMI270). The brief and the mount are the user's. They were provided in the session, not yet in the repository |
| Inputs | *G3.2 / StickS3 golf swing analysis: engineering agent brief* (cited as G3.2 §n); `G3_2_cap.stl` and `G3_2_backplate.stl`, the mount printed today; the user's first hardware feedback: "no data is showing" after Ready, frequent BLE connection failures |

---

## 1. Summary

* **Where we agree with the brief:**
  * audit first;
  * P0 capture tooling: readback, loss and clipping diagnostics, bench mode, raw export with gaps, report tool;
  * buffering and sending after the swing (SR-7);
  * address-relative orientation only;
  * honest labels on simulator-only results;
  * progressive, safety-first testing.
* **Where we fall short, most important first:**
  1. **Capture and segmentation are too strict, and silent.** This is the likeliest cause of "no data". The brief's lifecycle model (G3.2 §3) is the fix: an optional address, a looser finish, a timeout that keeps partial data, classes, and rejected candidates kept with a reason.
  2. Events carry no confidence or reason, and metrics no status. Follow-through and total duration are missing (G3.2 §5, §6).
  3. There is no manual record mode for labelled captures, and no video-labelling workflow (G3.2 §3, §7).
  4. The Part 2 feedback judges swings against a fixed 3:1 tempo and a square face. The brief wants a personal baseline and no good/bad score until validated (G3.2 §6). This is a design conflict for the user, §4 below.
* **The G3.2 mount is a reasonable quick test mount, with three issues** (§3):
  * the stick hangs on its two M2 screws only (no independent retention);
  * the 16 mm cap bore may not grip a 15 mm shaft without a liner;
  * it is probably heavier than the 35 g budget allows.

## 2. The brief against the project

| G3.2 item | Project today (files) | Status |
|-----------|----------------------|--------|
| §2 ranges read back, scaling verified | BMI270 full readback, `cfg_ok`, boot log line (`firmware/src/bmi270_fifo.h`, `imu_bmi270.cpp`) | done in code; to confirm on the stick |
| §2 start at 400 Hz, test 200/400/800 | 1600 Hz by design (SR-1); bench mode runs 200–1600 Hz | conflict 1 ([06 §4](06_benchmark.md)); bench data will decide |
| §2 per-sample time, sequence IDs, gaps, duplicates | k from FIFO + skip frames, rate measured against esp_timer; per-poll µs in bench mode; raw export with `k0` and gaps | mostly done; no sensortime frames |
| §2 per-axis clipping and near-rail | per axis and phase in `raw_report.py`; the firmware still totals takeaway → impact only | partly |
| §2 keyed mount, transform, mount distance, shaft ID, calibration revision | 2-pose calibration per club (SR-9); club profiles; `R_cs` in the raw export. No shaft ID, mount distance or calibration revision; nothing keyed | partly. The default mount is wrong on the StickS3 ([07 §4](07_sticks3_cradle.md), C-5) |
| §2 safety: inert mass, clamp strength, independent retention | bring-up guide ([08](08_bringup.md)) and cradle ([07](07_sticks3_cradle.md)) | the cradle has a tether; **G3.2 has no independent retention** (§3) |
| §3 lifecycle with optional address, finish, timeout, classes, rejected candidates kept | `swing_capture` needs ≥ 0.6 s still address (< 8 °/s, ± 0.08 g) **as a hard gate**. It ends on 0.4 s of the same stillness and drops motions over 6 s. The analyser then rejects anything with a backswing under 45°, a downswing under 300 °/s, no return through the address angle, or timing out of range. **Rejects reach only the serial log** | **gap: the main one** |
| §3 manual arm/record mode | bench mode (stationary only) | gap for real swings |
| §4 separate raw and motion paths; quaternions with measured dt; no gravity correction during the swing | yes (`swing_core.cpp`) | done |
| §5 P0: backswing, downswing, tempo, follow-through, total, peak rate per axis | backswing, downswing, tempo (`impact` says real or virtual), peak rate magnitude | follow-through, total and per-axis peaks missing |
| §5 P1: transition, finish stability, consistency, contact with confidence, relative orientation | zones and session spread (consistency); `impact` boolean; orientation internal | partly |
| §5 P2: speed proxy, release, plane, face, path | `head_mph` (ω model), `peak_before_ms`, face angle — all shown as plain numbers | conflicts 3, 4 |
| §6 schema: events with confidence and reason; metrics with unit and status; class; finish reason; clipping by phase; labels | swing record schema 1 ([03 §5](03_interfaces.md)) | gap |
| §6 UI: timeline including follow-through, confidence, raw debug view with relabelling, personal baseline, **no good/bad score yet** | Now / Session / Progress; verdict "In the zone" against 3:1 and 0° targets | conflict 6 (§4) |
| §7 validation with labelled video, precision/recall, timing error | simulator only (pytest, `compare_cpp.py`) | next, with real captures |
| §8 Stage A | P0 done in code; a capability report and real traces still to come | mostly done |
| §8 Stage B: lifecycle detector, replay, synthetic tests | capture + analyser, Python replay (`raw_report.py swing`), synthetic tests | redesign needed (§5) |

**The brief also says to prioritise reliable capture over decorative 3D output (G3.2 §1).** The
3D view the user asked about should wait until capture works. Even then it is only an
orientation-only view, which the brief allows as experimental.

## 3. The G3.2 mount (from the STLs)

| Part | What it is | Numbers |
|------|-----------|---------|
| Backplate | 26 × 48 × 4 mm plate. The stick's back is screwed to it through its two M2 holes. A half-bore saddle on the other side takes the shaft along the plate's long axis, with two bolt ears and nut traps | holes Ø2.3 mm, 18 mm apart, 8.5 mm from the notched end (the StickS3's M2 holes: the USB end goes at the notch). Saddle bore **Ø15.0 mm**, 28 mm long. Ears 45 mm across, holes Ø4.5 mm (M4) at ±17.5 mm. Shaft axis **12.5 mm** from the stick's back. 7.9 cm³ |
| Cap | Half-ring shell (Ø16 mm bore, 3 mm wall, 28 mm long) with two bolt ears | holes Ø4.5 mm at ±17.5 mm. Its flat face sits 0.75 mm off its bore centre, so the two bores line up when cap and saddle touch. 4.0 cm³ |

* **Grip on the shaft.** When the bolts are tightened, the cap rests on the saddle's faces. The
  cavity is then Ø15 below and Ø16 above, so a 15 mm shaft has 0.5 mm free on top: **no clamping
  force without a liner.** Shafts just below the grip are about 14–15.5 mm. Use ~1 mm rubber tape
  in the cap (and in the saddle on thinner shafts), and check that you cannot twist it by hand
  before swinging.
* **Stick retention.** Only the two M2 screws hold the stick to the plate. Both briefs say not to
  rely on the case screws alone (SSE-GL1 §5.1; G3.2 §2 "independent retention"). Add a tether
  through the stick's corner slot to the clamp, or a strap round stick and plate.
* **Mass** [A]:

  | Item | Estimate |
  |------|----------|
  | Printed parts | 14.7 g solid PLA, ~10–12 g at normal infill |
  | 2 × M4 bolts + nuts | ~7.5 g |
  | M2 screws | ~0.5 g |
  | **Mount total** | **≈ 18–20 g** |
  | Unit with the stick | ≈ 38–40 g, over HR-2's 35 g |

  Weigh it (R-7 in [06 §5](06_benchmark.md)). The heavier the unit, the more clamp force it needs
  ([07 §3](07_sticks3_cradle.md)).
* **Orientation.** The stick's long axis lies along the shaft and its back faces the shaft, the
  same as the design and the cradle; the USB-C end goes at the plate's notch, toward the grip. The
  round bore lets it turn freely, so set the roll by eye and mark it. Since lc-0.2 the StickS3
  default is the user's measured roll, **270°: the screen faces the same way as the toe** (away
  from the golfer at address, the side key away from the target; [10 §11](10_experiment.md)). At
  that roll the default mount fits and the calibration only refines it; at any other (such as the
  60° of [07 §4](07_sticks3_cradle.md)), run the mount calibration. The
  IMU sits ≈ 19–20 mm from the axis [A]; in simulation that changes nothing that matters
  ([07 §3](07_sticks3_cradle.md)).
* **Good points:** every key, port and the screen stay free, and two bolts can clamp far harder
  than zip ties.

**Compared with the cradle (doc 07):**

| | G3.2 | Cradle |
|---|------|--------|
| Holding the stick | 2 screws | snap pocket + end walls + tether |
| Shafts | 15–16 mm (liner needed) | 12.5–16.5 mm |
| Clamping | 2 × M4 | 2 zip ties ≥ 85 N |
| Mount mass | ~18–20 g | 12.7 g |
| Roll | by eye | engraved arrow |

## 4. New conflicts with the current design (for the user; nothing changed)

Numbering continues from [06 §4](06_benchmark.md).

| # | G3.2 brief | Current design | Proposal |
|---|-----------|----------------|----------|
| 6 | Personal baseline from comparable shots; no universal ideal tempo; **no good/bad score until validated** (§6) | Part 2 zones centre on a 3:1 tempo (2:1 putting) and a square face; the verdict says "In the zone" or gives a cue ([04](04_presentation_design.md)) | Centre zones on the golfer's own median once ~10 swings exist (the coverage-zone logic already adapts widths), and show the verdict as "within your usual range", not "good". A Part 2 design change |
| 7 | Address optional; onset > 30–60 °/s for 50–100 ms; finish < 20–40 °/s for 300–500 ms; timeout 8–10 s with partial data; keep rejected candidates (§3) | Still-address gate (< 8 °/s, 0.6 s); finish < 8 °/s for 0.4 s; motion ≤ 6 s; rejects dropped silently | Replace with the lifecycle detector (§5, step C). Changes shared `swing_core`, also used by `p3` |
| 8 | Follow-through and total duration are P0 metrics; events carry confidence and reason; metrics carry status (§5, §6) | Not computed or recorded | Schema v2 with the old fields kept (§5, step D) |

## 5. Proposed order of work (each step small and testable)

| Step | What | Why first | Touches |
|------|------|-----------|---------|
| 0 | Read the serial log of a few real swings (`bench_capture.py … log 60`) | Shows which gate drops them | nothing |
| A | **Make rejects visible:** "No swing: backswing 32° < 45°" on the stick; a `reject` message to the app; the window kept for raw export | The user sees "no data" with no reason | StickS3 firmware, app, protocol |
| A′ | **StickS3 default mount:** +X along the shaft toward the grip, once HW-1 confirms M5Stack's axes | Uncalibrated tempo is wrong today ([07 §4](07_sticks3_cradle.md)) | StickS3 firmware |
| B | **Manual record mode** (hold KEY2, or a button in the app): N s with pre-roll, exportable | Labelled real traces, with phone video, for tuning and validation | StickS3 firmware, app |
| C | **Lifecycle detector** (G3.2 §3): reference in `sim/swingsim/` first, configurable thresholds labelled unvalidated, synthetic tests (pauses, repeats, waggles, no contact, clipping, timeout), then the C++ port through `compare_cpp.py`; tuned on the user's traces from B | The core fix for capture | shared `swing_core` (asks: StickS3 only, or `p3` too?) |
| D | **Schema v2:** events with confidence and reason, metrics with status, follow-through and total duration, class, clipping by phase; v1 fields kept | The brief's data contract; the app can show "unavailable" honestly | firmware, app, docs 03 |
| E | Feedback on a personal baseline (conflict 6) | After the user decides | Part 2 |
| F | 3D orientation view (PC first, then app) | After capture works | `raw_report.py`, then app |

Pilot targets once real labelled data exists (G3.2 §7, proposed, not results):
* ≥ 95 % of labelled full swings captured;
* ≤ 5 % false detections on handling and waggles;
* median onset and top timing error < 50 ms, finish < 100 ms;
* no silent sample loss.

## 6. Status of steps A–D (2026-12-03, StickS3 only)

The user's go-ahead (2026-12-03): "go ahead with A–D, StickS3 only for now". Done, and checked on
the PC; **not yet run on the stick**.

| Step | Done | Where | Checks |
|------|------|-------|--------|
| C | Lifecycle detector: Python reference, C++ twin, equivalence check. Thresholds = G3.2's proposals (`lc-0.1`), unvalidated | `sim/swingsim/lifecycle.py`, `firmware/lib/swing_core/lifecycle.*` | `sim/tests/test_lifecycle.py` (25: pauses at the top, forward press, waggles, repeats, timeout, clipping, FIFO gap, manual); sweep: 0 false swings in 80 non-swing runs, 108/108 swings captured; `sim/compare_lifecycle.py` ALL MATCH (double, float) |
| D | Schema 2: class, events with confidence or reason, metrics with status, follow-through, total, clipping by phase, sample loss; schema-1 fields kept | `lifecycle_json.cpp`, docs/03 §5.1 | records ≤ 1.53 kB (buffer 2 kB); app tests |
| A | Rejects visible: "No swing" + reason on the stick; `{"t":"reject"}` to the app; the last reject's window kept for raw export next to the last swing's | `firmware/src/main.cpp`, `ui.cpp`, `web/app.js` | screen mock 35 scenarios, C++ = JS (D-5); app tests 15/15 |
| A′ | StickS3 default mount: IMU X along the shaft toward the grip (M5Stack's diagram) | `main.cpp` `buildConfig`; sim twin `swingsim.imu.sticks3_axes` | `sim/tests/test_sticks3_mount.py`: uncalibrated tempo error 0.02 (was 2.6), face p95 1.1° (was 3–8°). Still to confirm with HW-1 |
| B | Manual recording: app "Record 5 s", `{"c":"rec","s":N}`, serial `rec N` (1–8 s + 1.5 s pre-roll); raw export of the last motion | `main.cpp`, `web/app.js` | builds; the C++ manual window is in the equivalence check |

Not done, by choice or waiting on the user:
* **No key for manual recording**: KEY2 hold is already putt mode. The app and the serial port
  start it.
* **Step 0 and the tuning**: the thresholds need the user's real traces (serial log lines,
  manual recordings with labels). `python sim/raw_report.py swing <csv>` now shows the lifecycle
  class of an export next to the device's.
* **`p3`** keeps the v0.3 capture (the scope rule). Its code grew 1.4 kB (shared screen code);
  behaviour unchanged.
* Conflicts 2–6 are still open; nothing in A–D decides them (speed stays `estimated`, face
  `experimental` in the schema-2 status fields).

**Step F, 3D view (2026-12-03, the user's request: "the 3d view of the swing … below the current
swing tempo analysis section").** Done for the StickS3 and the app, checked on the PC; not yet run
on the stick:
* `analysis.club_trace` / `Analyzer::clubTrace`: the club → world orientation from the address,
  200 Hz, ≤ 800 points; sent as `{"t":"trace"}` after each swing (docs/03 §5.2).
  `sim/tests/test_club_trace.py` (12): shaft within 2–3° of the true club up to scratch speed;
  `sim/compare_lifecycle.py` checks C++ against Python (ALL MATCH, double and float).
* App: "Swing in 3D" card under the swing result on the Now tab (`web/swing3d.js`, canvas, no
  library): head path by phase, the club and where the face points at a chosen moment, Replay,
  Face-on / Down the line / Overhead, drag to turn. It says it is orientation only (still hands).
  Demo mode uses simulated traces (`sim/export_demo_traces.py`). `web/dev/tests.html` 3D-1, 3D-2.

**Bring-up fix (2026-12-03): the stick reset after each swing.** The onset fits called `pow()` on
doubles ~10^6 times per swing; with no double FPU the analysis could pass the 5 s task watchdog,
which resets the chip. Now multiplications (results unchanged: both equivalence checks pass); the
StickS3 analysis task runs at idle priority; `hello` and the boot log give the reset reason.
Still open: the analysis does most of its maths in double (software), so it is slower than SR-6's
200 ms on the stick. The serial `analysis … ms` line will show by how much.

Found while building it (each is in the code and its tests):
* **Downswing check:** it follows the rate direction during the backswing (the roll would hide
  the reversal) and ignores reversals before 15° of turn (a forward press; putter 2°).
* **Forward press:** it flipped v0.3's swing direction (taken from the first 0.35 s). New
  analyser flag `sign_from_peak` (direction from the peak rate): off by default, so `p3` is
  unchanged; on in the lifecycle path.
* **Pause at the top ≥ 0.4 s:** it split the v0.3 analysis (taken as a new address). Fixed with an
  optional onset for `analyze` (one motion from the last still run before the onset to the window
  end), off by default.
* **Analysis stack:** `analyzeWindow` keeps up to 8 v0.3 results on the stack (312 B each, the
  record 1.3 kB), so the StickS3 analysis task has 16 kB (`p3` keeps 12 kB).
* **Simulator:** `hitch_at_top_s` is ignored by the swing generator; the tests splice a pause in.

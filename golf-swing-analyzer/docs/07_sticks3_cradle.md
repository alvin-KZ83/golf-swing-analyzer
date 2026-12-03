# StickS3 shaft cradle — a printable mount for Parts 1 and 2

| | |
|---|---|
| Document | 07 — StickS3 shaft cradle |
| Version | **v0.1** (modelled and checked in software; **not yet printed or fitted**) |
| Date | 2026-12-02 |
| Scope | **Parts 1 and 2 only**: the M5Stack StickS3 on the user's clubs. Part 3 has its own clamp ([05](05_product_design.md)) |
| Builds on | Design v0.3 §3.4 mounting and HR-1…HR-6 ([01](01_design_requirements.md)); brief §5.1 ([`../../sse-gl1-update.md`](../../sse-gl1-update.md)); measurements R-7 in [06 §5](06_benchmark.md) |
| Source | StickS3 dimensions: M5Stack's model-size drawing and IMU axis diagram [S15] ([sources.md](sources.md)) |
| Model | `sim/sticks3_cradle.py` (checks, loads, STL, drawings); tests `sim/tests/test_sticks3_cradle.py` |
| Files to print | `sim/out/cad/sticks3_cradle_fit_test.stl` first, then `sim/out/cad/sticks3_cradle.stl` |

Values marked [A] are assumptions, as in [sources.md](sources.md). Nothing here has been printed
or measured yet.

---

## 1. What it is

![The cradle on a 14.5 mm shaft](../sim/out/cad/sticks3_cradle.png)

* **A tray the stick snaps into.** The stick lies screen-up with its back on the tray floor. Its
  top end (the Hat header end) goes toward the club head, against a solid end wall. Its USB end
  goes toward the grip, between two corner posts that leave USB-C and HY2.0 free. Lips along both
  long sides hold the front face.
* **A lined V-groove saddle** in three short ribs, for shafts of 12.5–16.5 mm, with a 1 mm
  rubber or TPU liner.
* **Two zip ties** go round the shaft over short extensions at each end of the cradle. The stick
  comes out without unclamping, for charging, bench runs or the six-face calibration.
* **An engraved arrow** on the head end sets the design's 60° roll (§4).
* **A tether hole** at the stick's lanyard slot takes a short cord: the secondary retention the
  brief asks for (§5.1).

| Item | Value |
|------|-------|
| Size | 65.4 mm along the shaft × 27.4 mm across × 25.3 mm from the saddle feet to the lips |
| Cradle (PETG) | 9.8 g |
| Stick + cradle + liner + 2 ties | **32.7 g** (HR-2: ≤ 35 g) |
| Stick's back above the shaft axis | 11.9 mm (12.5 mm shaft) … 14.7 mm (16.5 mm shaft) |

![Cross-sections](../sim/out/cad/sticks3_cradle_section.png)

## 2. The StickS3, as M5Stack draws it [S15]

The cradle is built round these. Stick frame: x from the stick's centre along its length, +
toward the USB end; y across, + toward KEY2; z up from the back face.

| Feature | Where | Position (mm) | Cradle |
|---------|-------|---------------|--------|
| Body | — | 48 × 24 × 14, corners R3 (plan view); front key 1 mm proud (15 mm overall) | pocket +0.15 / +0.20 / +0.15 mm clearance [A] |
| Screen window | front | x −20.0…6.2, y ±8.2 | lips stop 2.8 mm short of it |
| Front key (KEY1) | front, below the screen | x 12.1…14.8, y −6.1…5.8, raised 1.0 | open |
| KEY2 (side key) | right side (+y) | x −4.9…5.3, z 2.9…11.3 | window |
| Power key | left side (−y), near the USB end | x 12.9…18.1, z 3.2…11.4 | window |
| Unlabelled rectangles | both sides, near the top end | x −19.7…−15.3, z 3.8…9.3 | relief windows (may be the Hat cap's latches) [A] |
| Lanyard slot | right side and USB end, at the corner | x 18…24, z 4.5…8.3 (end face: y 8.5…12) | window and post hole; the tether goes through it. It looks like a lanyard slot; the drawing does not label it [A] |
| USB-C | USB end | y −4.7…4.6, z 8.2…11.6 | open; a 12.6 × 6 mm plug overmold also clears [A] |
| HY2.0 port | USB end | y −6.4…6.2, z 2.1…7.4 | open |
| Hat2 header (2 × 8) | top end | — | covered by the head wall (not used) |
| Back | — | flat, with a Ø12 mm magnet disc in the middle and two M2 holes 18 mm apart, 8.5 mm from the USB end; the last 7.4 mm toward the USB end is stepped in by 2 mm | rests on floor rails; screws not used |

**The magnet** is not used for retention (brief §5.1: no magnets). On a steel shaft it pulls the
stick into the tray, which does no harm.

**IMU axes (M5Stack's diagram):** X+ runs along the long axis toward the USB end, Y+ across
toward KEY2, Z+ out of the screen. The cradle frame in `sticks3_cradle.py` is the same frame.
The firmware's nominal mount assumes **Y** along the shaft (`swing::nominalMount`, design §3.4).
§4 gives the consequence.

## 3. How it holds

| Direction | What resists it | Peak demand (simulated, worst target golfer) |
|-----------|-----------------|----------------------------------------------|
| Stick toward the club head (the swing's centripetal pull) | the solid head-end wall | ≈ 9 N on the stick (the unit's 14 N axial load × 20 g / 32.7 g) |
| Stick toward the grip | the two corner posts | smaller |
| Stick off the front | the lips (flat underside, self-locking) | ≈ 1.2 N (the unit's 2 N pull-off load); lips hold tens of N [A] |
| Cradle sliding or turning on the shaft | two ties: band pressure + the V's wedge | normal force needed **547 N** (2 × peak / μ 0.4); ties give 652–1098 N at 100 N each |
| Everything above failing | a cord through the lanyard slot, tied round the right corner post | — |

* **Snap-in:** press the stick straight down into the tray. The walls flex 1.2 mm outward to pass
  the lips; root strain 1.35 % (limit 1.5 %, as for the Part 3 snap fits). The lips stop 6 mm
  short of the end walls, where the walls cannot flex. To remove, pull the left wall outward at its
  middle and lift the stick.
* **Clamp demand** comes from `study_product.unit_loads` with the cradle's mass properties, at the
  design roll. These are the same simulated swings and the same rule as the Part 3 clamp: 2 × the
  peak axial and roll-torque demand, μ 0.4 [A].

  | Golfers | Normal force needed |
  |---------|---------------------|
  | Target golfers (worst: average male, driver, at impact) | 547 N |
  | Everyone, including long drive | 897 N |
* **Tie capacity:** each tie gives band pressure (T × wrap) plus the V's wedge reaction to its
  pull (2T sin(wrap/2) / sin 45°). The tie wraps 106° on a 12.5 mm shaft and 156° on 16.5 mm. It
  is tightened at its head under the shaft and slides round while tightening, so the tension
  where it leaves the shaft is taken as T·e^(−0.25 · wrap/2) [A].

  | Tension per tie | What it covers |
  |-----------------|----------------|
  | ≥ 84 N | target golfers, μ 0.4 liner |
  | ≥ 56 N | target golfers, natural-rubber liner (μ ≈ 0.6 [A]) |
  | ≥ 137 N | everyone, including long drive |

  A 4.8 mm tie is rated about 216 N, so 100 N is a firm pull with pliers or a tie gun.
* **Accuracy is unchanged.** The IMU sits further from the shaft than the design assumed: about
  20 mm instead of 13 mm. Its height inside the stick is not published; 7 mm above the back is
  assumed [A]. The v0.3 analysis on 20 simulated swings each gives the same results within
  requirements (`sticks3_cradle.py --accuracy`).

  | Golfer / club | Tempo p95 | Speed p95, design → cradle | Face p95, design → cradle |
  |---------------|-----------|----------------------------|---------------------------|
  | beginner / driver | 0.016 | 3.1 → 3.1 % | 1.01 → 1.01° |
  | female 15 hcp / driver | 0.017 | 2.3 → 2.3 % | 0.96 → 0.96° |
  | average male / driver | 0.019 | 2.4 → 3.3 % | 1.04 → 1.35° |
  | average male / 7-iron | 0.020 | 2.6 → 2.6 % | 1.22 → 0.86° |

  Accelerometer clipping grows by about 1 ms. All 160 swings were detected, each with its impact.

## 4. Roll, alignment and the mount calibration

* **Setting the roll:** sole the club square to a target line. Turn the cradle on the shaft until
  the arrow engraved on its head end points along the target line, toward the target. The stick
  then sits at the design roll: 60° about the shaft from the face direction, toward the golfer
  (design §3.4; simulator club frame, `swingsim/kinematics.py`). The arrow points 60° from the
  screen normal toward the KEY2 side. By eye this is good to a few degrees; the mount
  calibration measures the real roll.
* **Then calibrate the mount for that club (SR-9),** every time the cradle is refitted:
  1. Hold KEY1 for 1 s.
  2. Hold the club vertical, grip up, for 2 s.
  3. Lay the club face-up for 2 s.

  This matters more than usual here. Until a club is calibrated, the firmware uses its nominal
  mount, which assumes the IMU's **Y** axis lies along the shaft. M5Stack's diagram puts **X**
  there, so the nominal mount is 90° off on the StickS3. **Every metric needs the calibration,
  tempo included.** In simulation (2026-12-03: 20 swings each, beginner and average male, 7-iron
  and driver), the default mount on the StickS3's axes gives tempo errors up to ±2.6 (p95) and
  face errors of 3–10°, and rejects a few swings. Calibrated, the same swings give ±0.02 and
  1.2–2.0°. (Correction: v0.1 of this doc said tempo was unaffected.) The fix is an open question
  (§7, C-5).
* **This cradle's mount, for reference:**

  | Club axis | In sensor axes (γ = 60°) |
  |-----------|--------------------------|
  | x (face normal) | (0, sin γ, cos γ) = (0, 0.866, 0.5) |
  | y | (0, −cos γ, sin γ) = (0, −0.5, 0.866) |
  | z (shaft toward the butt) | (1, 0, 0): +X, the USB end toward the grip |

  These are the rows of `R_cs` in `swing_core.h`.
* **Position:** fit the cradle's grip end 10–15 mm below the end of the grip, so the trail hand's
  little finger stays clear (HR-3). The stick's centre is then ≈ 0.22 m below the hands, against
  the design's 0.205 m. The analysis takes this from the club profile; the accuracy check above
  used 0.21 m.

## 5. Printing

| Setting | Value |
|---------|-------|
| Material | **PETG** (or ASA/ABS). Not PLA: the snap walls bend across layers, and PLA is brittle there |
| Orientation | as exported: V-groove ribs and tie extensions down on the bed. Every downward-facing surface is at 45° or steeper; the floor bridges ~13 mm between the ribs. No supports |
| Layers, walls | 0.2 mm layers; 4 perimeters (the 1.5 mm walls print solid); 40 % infill elsewhere |
| Bed adhesion | brim (the feet are narrow) |
| Fit test first | `sticks3_cradle_fit_test.stl` (8 mm slice of the tray, 0.7 g, prints flat on its floor). The stick must press in with a click and not rattle. If it is too tight or too loose, change `clr_y` / `clr_z` in `C` and re-run `python sim/sticks3_cradle.py` |

## 6. Parts and fitting

| Part | Notes |
|------|-------|
| Cradle | `sticks3_cradle.stl`, 9.8 g in PETG |
| Liner | three pads of 1 mm rubber (bicycle inner tube) or printed TPU, ≈ 6 × 23 mm, folded into the V of each rib (glue or double-sided tape); 0.5 g |
| Ties | two 4.8 mm nylon ties, ≥ 150 mm long (≈ 1.2 g each, trimmed) |
| Tether | ≈ 10 cm of 1 mm cord or a phone lanyard loop |
| Tools | pliers or a tie gun (tie tension ≥ 85 N, §3) |

1. Glue the liner pads into the ribs.
2. Thread the cord through the stick's lanyard slot and the cradle's right corner post. Tie it
   short, so the stick can only drop a few millimetres if it ever escapes.
3. Put the cradle on the shaft 10–15 mm below the grip. Set the roll with the arrow (§4).
4. Fit a tie round the shaft and through each end channel, with the head under the shaft.
   Pull hard (≥ 85 N) and trim.
5. Snap the stick in, then run the mount calibration for this club (SR-9).
6. Weigh the club with and without the unit, and measure where the stick sits. These are R-7
   in [06 §5](06_benchmark.md).

**Before every session** (brief §5.1 stop conditions):
* Mark the cradle's position and roll on the shaft with a paint pen.
* After a few swings, check for slip against the marks; stop at once if it moved.
* Nylon ties relax over hours, so re-tension or replace them each session.
* Start with slow swings, then faster ones, in a clear space, never indoors.
* A driver at full speed needs the full tie tension (§3); long-drive speeds need more than two
  ties give.

## 7. Assumptions and open items

| # | Item | Status |
|---|------|--------|
| C-1 | Clearances (0.15–0.20 mm) and the lips' grip are guesses for PETG | Print the fit test first |
| C-2 | The corner slot is a lanyard slot | Check on the stick; if not, tie the cord round the stick's USB end instead |
| C-3 | IMU height inside the stick (7 mm above the back) | Only changes the reported radius; HW-1 / six-face data will show it |
| C-4 | Tie tension (100 N), liner μ (0.4; rubber 0.6), capstan μ 0.25 | Check for slip (§6); hose clamps are an option if ties slip |
| C-5 | **Nominal mount:** firmware assumes IMU Y along the shaft; M5Stack's diagram and this cradle put X there | Open question for the user: give the StickS3 build a board-specific nominal mount (+X toward the grip)? Until then, calibrate (SR-9) |
| C-6 | Not yet printed, fitted or swung | First print: fit test, then the cradle |

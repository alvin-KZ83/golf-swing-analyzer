# StickS3 bring-up — installing Parts 1 and 2 and the first checks

| | |
|---|---|
| Document | 08 — Bring-up guide (the first day with the StickS3) |
| Date | 2026-12-03 |
| Scope | **Parts 1 and 2**: the `sticks3` firmware (Part 1 measurement + Part 2 device screens) and the web app (Part 2) on the phone |
| Firmware | v0.4.0 with the P0 capture tools ([06 §6](06_benchmark.md)) and, since 2026-12-03 (commit `c4975ea`), the lifecycle capture of [09 §5](09_g32_review.md) steps A–D: no still address needed, "No swing" with the reason, manual recording, the StickS3 default mount. Built 2026-12-03: 957 249 bytes flash, 42 572 bytes static RAM. **Not yet run on a StickS3 in this version** |
| Builds on | [firmware/README.md](../firmware/README.md), [03](03_interfaces.md) (protocol, serial bench commands §7), [06](06_benchmark.md) (gates A–H), [07](07_sticks3_cradle.md) (cradle) |

Work through the steps in order. Each step says what you should see. When something differs,
note it and carry on where you can: everything here is the first contact with real hardware,
and every difference is a finding.

---

## 0. What you need

| Item | For |
|------|-----|
| StickS3 and a **data** USB-C cable (charge-only cables show no port) | flashing, bench runs |
| PC with Chrome or Edge | flashing without installing anything (§1 A); the bench tools need Python (§4) |
| Android phone with Chrome, Bluetooth on | the app (§3) |
| The repository on the PC (`git pull` first) | bench tools, reports, PlatformIO route |
| For swings: the printed cradle, 2 × 4.8 mm zip ties, 1 mm rubber, a short cord, pliers | §5 |

## 1. Flash the firmware

### A. From Chrome, nothing to install (recommended for today)
1. Get the merged image `golfsense_sticks3_v0.4.0_<commit>_merged.bin`. It came with this
   guide; to rebuild it, see "Merged image" below.
2. Plug in the StickS3 and open Espressif's web flasher, https://espressif.github.io/esptool-js/,
   in Chrome or Edge.
3. Click **Connect** and pick the stick's port (Windows: "USB JTAG/serial debug unit" or "USB
   Serial Device (COMx)").
   * If nothing connects, put it in download mode: hold the **power button** until the green LED
     blinks, release, then Connect again.
4. Optional, for a clean start: **Erase Flash**. It removes the factory firmware's data.
5. Flash address **0x0**, choose the merged file, **Program**. It takes about 30 s.
6. Disconnect, then press the power button once (or unplug and replug) to start the new firmware.

### B. With PlatformIO (for development)
```powershell
cd <your clone>\golf-swing-analyzer\firmware
pio run -e sticks3 -t upload
pio device monitor --echo
```
If the upload cannot find the stick, use download mode as in A.3.

**Merged image** (what A uses), after `pio run -e sticks3`:
```powershell
python $env:USERPROFILE\.platformio\packages\tool-esptoolpy\esptool.py --chip esp32s3 merge_bin -o golfsense_sticks3_merged.bin --flash_mode keep --flash_freq keep --flash_size 8MB 0x0 .pio\build\sticks3\bootloader.bin 0x8000 .pio\build\sticks3\partitions.bin 0xe000 $env:USERPROFILE\.platformio\packages\framework-arduinoespressif32\tools\partitions\boot_app0.bin 0x10000 .pio\build\sticks3\firmware.bin
```

## 2. First boot: what you should see

**Screen:** the GolfSense layout with "Ready" in the status bar and "Address the ball and
swing." The header dot turns green after the stick has been still for 0.3 s (a still address
is no longer required; it only helps the analysis). An "IMU init failed" screen means the BMI270 did not
answer or rejected its configuration: note the second line, which names the cause.

**Serial log** (`pio device monitor --echo`, or `python sim/bench_capture.py --port COMx log 10`
right after a reset):

| Line | Expected | If not |
|------|----------|--------|
| `free PSRAM …, free internal …` | PSRAM in the millions (8 MB part) | PSRAM missing: wrong board settings |
| `M5Stack StickS3, IMU BMI270 at 1600 Hz` | — | — |
| `BMI270 readback ok: 00=24 02=00 21=01 40=ac 41=03 42=ec 43=00 48=00 49=d0 7c=00 7d=0e (INTERNAL_STATUS 1)` | `ok`, and `21=01` | `MISMATCH`: copy the line. Any `21=` value other than `01` means the config blob did not load (README check 1) |

The serial command `regs` prints the same line again
(`python sim/bench_capture.py --port COMx regs`).

## 3. Put the app on the phone

Web Bluetooth only works from an `https://` page. The simplest host is GitHub Pages for this
repository. It is public already, so this publishes nothing new.

1. On GitHub: the repository → **Settings → Pages** → Source "Deploy from a branch", Branch
   `main`, folder `/ (root)` → **Save**. A `.nojekyll` file at the root makes Pages serve the
   files as they are.
2. After a minute or two, open the app in **Chrome on Android**:
   https://alvin-kz83.github.io/golf-swing-analyzer/golf-swing-analyzer/web/
3. Chrome menu → **Add to Home screen**. The app then works offline at the range.
4. **Connect** → pick `GolfSense-XXXX`. Allow Chrome "Nearby devices"; some phones also need
   Location on.
5. Check:
   * the header shows "Connected · GolfSense-XXXX · NN %" (battery);
   * Setup → the log shows `sensor GolfSense-XXXX, firmware 0.4.0, BMI270 at 1600 Hz`.

Without Pages, for development only: `adb reverse tcp:8765 tcp:8765`, then serve `web/` on the PC
(`python -m http.server 8765`) and open http://localhost:8765 on the phone.

## 4. Bench checks on the desk (Gate A, HW-1, HW-3)

The bench tools run on the PC from the repository root. They need Python with pyserial (the
simulator's venv plus `pip install pyserial`, or any Python with PlatformIO). Close any serial
monitor first: only one program can hold the port.

```powershell
python sim/bench_capture.py --list
python sim/bench_capture.py --port COMx bench 1600 30
```
The stick records for 30 s with swing capture paused. It then dumps the run, and the tool saves
it under `logs/` and prints the report. Leave the stick **still on the desk** for these runs.

| Run | Command | What to look at in the report |
|-----|---------|-------------------------------|
| A1 | `bench 1600 30`, phone **not** connected | CRC ok; readback ok; measured rate 1600 ± 27 Hz; **lost 0** (Gate A: < 1 %); poll interval ≈ 4 ms with p99 well under 20 ms; FIFO max far below 2048 B |
| A2 | `bench 1600 30` with the **app connected** (phone on the Now tab) | the same: Bluetooth must not cost samples (HW-3) |
| A3 | `bench 800 30`, `bench 400 30`, `bench 200 30` | rates and noise at each ODR (conflict 1 in [06 §4](06_benchmark.md)) |
| HW-1 | three 5 s runs: `bench 400 5` with the stick **screen up**, then **USB end down**, then **KEY2 side down** | static means: screen up → `az` ≈ +1000 mg; USB end down → `ax` ≈ −1000 mg; KEY2 down → `ay` ≈ −1000 mg. That confirms M5Stack's axis diagram ([07 §2](07_sticks3_cradle.md)) |

Optional, Gate B: the **six-face** calibration. Run `bench 400 60` and, during the run, rest the
stick for at least 5 s on each of its six faces against something square and flat. Then:
```powershell
python sim/raw_report.py sixface logs\<that file>.log
```
The front face has the raised front key, so lift that pose on two equal spacers under the ends.
A printed jig would do this better; ask for one if the residuals look large.

Every report can also be written to a folder with plots: `python sim/raw_report.py bench <log>
--out reports\A1`.

## 5. Fit the cradle

Follow [07 §5–6](07_sticks3_cradle.md). In short:
1. Print `sim/out/cad/sticks3_cradle_fit_test.stl` in PETG. The stick must click in and must not
   rattle; tell me if it doesn't.
2. Print `sticks3_cradle.stl` with the ribs down and a brim.
3. Glue the rubber pads into the ribs and tie the tether cord through the lanyard slot and the
   right corner post.
4. Fit the cradle on a **7-iron** first, 10–15 mm below the grip. Turn it until the engraved arrow
   points at the target with the club soled square.
5. Tie it on with ≥ 85 N per tie (pull hard with pliers). Mark its position with a paint pen.
6. Weigh the club with and without the unit (R-7).

## 6. Calibrate the mount — every club, every refit (SR-9)

1. Hold the **front key** for 1 s (or use Setup → Mount calibration in the app).
2. Hold the club **vertical, grip up**, still for 2 s.
3. Hold the front key again, then lay the club **flat, face up**, still for 2 s.
4. Setup shows "Calibrated for this club".

Still do it. Since 2026-12-03 the StickS3's default mount follows M5Stack's axis diagram (IMU X
along the shaft toward the grip, [09 §5](09_g32_review.md) A′); in simulation that brings
uncalibrated tempo errors from ±2.6 down to 0.02 (`sim/tests/test_sticks3_mount.py`). But the
diagram is not yet confirmed on your stick (HW-1, §4), and the default roll (60°) is only by
eye: the calibration measures both. Face angle needs it.

## 7. First swings

Outdoors or in a net bay with room. Never full swings indoors. Brief §5.1 stop conditions apply:
stop at once if the cradle moves against its paint mark.

No still address is needed: the stick captures from 1.5 s before the takeaway to 0.5 s after
the club comes to rest. Every captured motion gives a result:
* a swing: the verdict as before (full swings and putts), or **"Partial swing"** with the tempo
  only (a backswing under 150°: not judged, not in the statistics);
* anything else: **"No swing"** with what it was and why, on the stick and the phone, e.g.
  "Aborted swing / never returned through address" or "Not a swing / peak 80 deg/s". Picking the
  club up after a swing does not hide the swing's result. The serial log has one line per
  motion: `window <class>, end <how it ended>, analysis <ms> ms, …`.

1. **7-iron, slow half swings** (10). Each one should give a result on the stick and the phone
   within about 0.5 s of the finish. Half swings may come out as "Partial swing": that is
   expected. Check the paint mark.
2. Setup → **Raw data of last swing** (or **Raw data of last motion** for a "No swing": the
   files are then named `reject_<n>`). The phone saves `golfsense_raw_<id>.csv` and `.json`.
   Copy them to the PC and run:
   ```powershell
   python sim/raw_report.py swing golfsense_raw_<id>.csv --out reports\swing_<id>
   ```
   Look at the plot, the events, and the clipping by phase (Gate D).
3. **Faster swings, 7-iron**, then full swings. After every 10, check the paint mark and the ties.
4. **Driver**: calibrate the mount for it first (§6), then build up the speed the same way.
5. Practice swings without a ball should show "Practice swing: tempo only" (no impact).
6. Ground taps and mat strikes: note what the record says. Impact labels are conflict 5 in
   [06 §4](06_benchmark.md); this is HW-7 data.
7. **Labelled traces for tuning** ([09 §5](09_g32_review.md) B; the detector's thresholds are
   G3.2's proposals, not yet tuned on real swings). Film the swing with the phone if you can.
   Setup → **Record 5 s** (or `rec 5` on the serial port), swing or move within 5 s, then
   Setup → **Raw data of last motion**. Note what you did (full swing, waggle, pause at the
   top, ...). Do a few of each, especially motions the stick got wrong.

## 8. What to keep

Put these in `logs/` and `reports/` (or send them over):
* the bench logs (A1–A3, HW-1, six-face);
* two or three raw swing exports per club and speed;
* the boot log line with the readback;
* slip observations and the weights;
* screen readability outdoors (P2-N3).

They answer R-1…R-12 in [06 §5](06_benchmark.md), and the next session turns them into findings
in the docs.

## 9. Troubleshooting

| Symptom | Try |
|---------|-----|
| No port appears | A data cable; another USB port; download mode (hold power until the green LED blinks) |
| The flasher connects but fails to write | Lower the baud rate to 115200; use download mode |
| Screen stays dark after flashing | Press the power button once; unplug and replug |
| "IMU init failed" | Note the second line; run `regs` and send the line |
| `bench_capture` saves no dump | Close every other serial program; check that the stick is on; give a longer run time |
| CRC failed | Run it again; if it keeps failing, send the log (a line inside the dump breaks the CRC) |
| Phone finds no `GolfSense-XXXX` | Bluetooth and "Nearby devices" on for Chrome; stick awake; nothing else connected to it |
| "Not calibrated: using the nominal 60° mount" | Do §6 for the current club |
| Values look grey with "~" on the stick | Low confidence (clipping or a gap); that swing's speed and face are uncertain |
| "No swing" after a real swing | Read the reason line; save Setup → Raw data of last motion and send it with the serial log line. The thresholds are not tuned yet: these are the traces that tune them |
| "Hold still" stays on | A motion ran past 8 s (timeout): rest the club for a moment |
| Nothing at all after a swing | Serial log: is there a `window …` line? If not, the motion never started a capture (send the raw data of a manual recording of the same motion) |

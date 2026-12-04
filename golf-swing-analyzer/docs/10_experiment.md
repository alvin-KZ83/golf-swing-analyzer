# 10 — Experiment step 1: raw recordings of every StickS3 sensor

**Status (2026-12-04):** **run on the StickS3**: the user recorded five practice swings (no ball)
and downloaded them; everything worked (§11). The findings set three thresholds of the normal
StickS3 firmware (lifecycle `lc-0.2`, §11.3: the preliminary Experiment step 2). Next: the same
recordings at the range with a ball (§12). **Since 2026-12-04 the recorder is the Experiment mode
of the normal StickS3 firmware**: a double press of the side key switches between Swing and
Experiment mode ([03 §6.1](03_interfaces.md)); no separate firmware to flash.

## 1. Goal
The user's restart (2026-12-03): before tuning any automatic swing detection, record swings in
a controlled way and look at everything the stick's sensors produce.

* **Experiment step 1 (this document):** the StickS3 in its current attachment. Press the
  button → the screen shows red, red, green → one swing → press the button to end it. Five
  swings. The stick does no processing: it stores **all sensor readings** for analysis on a
  computer, to learn what each sensor outputs and what can be used for swing analysis.
* **Experiment step 2 (later):** use what step 1 shows to redo the automatic capture (the stick
  waits for the ready moment at address, then records the swing on its own).

The recorder was a separate firmware build (`sticks3_exp`, fw `0.4.0-exp1`) for the first five
recordings. Since 2026-12-04 it is the **Experiment mode** of the StickS3 firmware (env `sticks3`,
fw `0.4.0-exp2` in the recordings; same recorder, same file format), next to the Swing mode (the
GolfSense app). The app and Part 3 are unchanged.

## 2. What the stick records
| Sensor | Chip | Stored as | Rate | What it may tell us |
|--------|------|-----------|------|---------------------|
| Accelerometer | BMI270 | raw counts, ±16 g (2048 counts/g), sensor axes | 1600 Hz (FIFO, every sample) | tilt and stillness at address, swing forces, the impact jolt, clipping |
| Gyroscope | BMI270 | raw counts, ±2000 °/s (16.384 counts per °/s) | 1600 Hz, same frames | club rotation: takeaway, top, downswing, tempo; whether 2000 °/s is enough |
| IMU temperature | BMI270 | °C | 10 Hz while recording | gyro bias against temperature |
| Microphone | ES8311 codec + MEMS mic | 16-bit PCM at unity gain, codec ADC at 0 dB | 16 kHz | the strike sound (contact, its timing), the swing "whoosh", button clicks (aligning mic and IMU) |
| Chip temperature | ESP32-S3 | °C | 1 Hz | warm-up (context only) |
| Battery | M5PM1 | mV and % | 2 Hz | voltage sag, battery life |
| USB power | M5PM1 | VBUS mV, charging yes/no | 2 Hz | whether it was plugged in |
| Buttons A and B | — | press and release events with times | — | the stop press, handling marks |
| Clock | RX8130 | date and time at the start | — | which recording is which (set by the download page) |

Every FIFO read, every microphone block and every event carries a microsecond timestamp
(`esp_timer`), so the analysis measures each sensor's true rate and aligns them in time. The
StickS3 has no magnetometer; its IR LED and receiver do not help here and are not recorded.

**Recording starts at the button press**, not at green: the two red lights (2.6 s) are the club
held still at address. The recording ends at the second press, or after 20 s.

## 3. Switch to Experiment mode
The StickS3 firmware (merged image `golfsense_sticks3_v0.4.0_modes_<commit>_merged.bin`, flashed as
[08 §1 A](08_bringup.md): Espressif's web flasher in Chrome or Edge, flash address **0x0**) has
two modes. **Press the side key twice** (the larger key on the side, opposite the power key;
within half a second): the stick shows "Experiment mode / Starting..." and restarts in it (about
2 s). Press it twice again (while idle) to go back to the Swing mode. The stick starts in the
mode it was last in.

> **Flash layout** (`partitions_sticks3.csv`): 2 MB program, about 6 MB of storage shared by
> the swing log and the recordings. It is the old experiment firmware's layout, so flashing the
> two-mode firmware over it **keeps the recordings**. Coming from an older normal firmware, the
> storage is formatted once at the first start (the swing log and settings go; sync the app
> first if you want them).

In Experiment mode the screen shows **Experiment**, the battery, "Saved: n  Free: x MB",
"A: record (red, red, green)" and, at the bottom, "Side key twice: Swing mode". Button A is the
big button on the front.

## 4. Record five swings
Charge the stick first. The club and the stick's attachment stay as they are now.

1. Take your address with the club. Press **A**.
2. **Red** (1 s), dark, **red** (1 s), dark: hold the club still at address.
   * Pressing A during the countdown cancels; nothing is saved.
3. **Green, "GO"**: swing once. A ball is fine and useful: the strike sound is one of the things
   to look at. The screen shows the recording number and the seconds so far.
4. When the swing is finished, press **A** again. The screen shows "Saving…" for a few seconds,
   then "Saved #n". Each recording is at most 20 s.
5. Repeat for five swings. **Write down for each number** what it was: club, ball hit or not,
   anything unusual (a waggle, a mishit, a bump). Those notes are the ground truth.

If the screen shows **Storage full**, download and delete (§5). "IMU" or "microphone" errors on
the screen or in the USB log mean that sensor did not start: note it and send the log.

## 5. Download to a computer
1. Plug the stick into a computer (Windows, Mac or Linux) with a USB-C data cable.
2. In Chrome or Edge open the experiment page:
   https://alvin-kz83.github.io/golf-swing-analyzer/golf-swing-analyzer/web/experiment.html
   (also linked in the app: Setup → Experiment recordings).
3. **Connect the stick (USB)** and pick the port (often "USB JTAG/serial debug unit"). The page
   shows the firmware, free space and battery, and sets the stick's clock to the computer's. If
   the stick is in Swing mode, the page says so: press the side key twice, then Disconnect and
   Connect again.
4. **Download all (ZIP)**. Each file is checked (length and CRC-32) as it arrives.
5. After checking the ZIP, **Delete selected…** frees the stick (it asks first).

The ZIP has one folder per recording:

| File | Contents |
|------|----------|
| `rNNNN.gsx` | everything, as recorded (for `sim/exp_report.py`) |
| `rNNNN_imu.csv` | `t_s,seq,ax_g,ay_g,az_g,gx_dps,gy_dps,gz_dps,gap`: seconds from the press, the sensor's sample number, acceleration in g, rotation in °/s (sensor axes), samples lost just before the row |
| `rNNNN_raw.csv`, `rNNNN_raw.json` | the same samples as raw counts in the brief's CSV format; `python sim/raw_report.py swing rNNNN_raw.csv` reads them |
| `rNNNN_mic.wav` | the microphone, 16-bit mono (opens in Audacity); its first sample is at `derived.mic.t_first_s` |
| `rNNNN_events.csv` | `t_s,event,arg`: start, the lights, green, button presses and releases, stop |
| `rNNNN_slow.csv` | `t_s,sensor,value`: temperatures, battery, USB voltage, charging |
| `rNNNN_meta.json` | the sensor settings and scale factors, plus `derived`: the measured IMU and mic rates |

The page can also turn saved `.gsx` files into the same ZIP without the stick ("Convert saved .gsx files").

## 6. The report
```powershell
cd <your clone>\golf-swing-analyzer
python sim/exp_report.py golfsense_experiment_2026-12-05_101500.zip --out experiment_report
```
It writes `experiment_report/report.md`, `summary.json` and two figures per recording:

* `rNNNN_overview.png`: accelerometer, gyro, microphone level, microphone spectrogram,
  temperatures and battery on one time axis; the countdown shaded; takeaway, top and impact (or
  the passage, without a ball) from the firmware replay marked.
* `rNNNN_timing.png`: ±80 ms around the impact (or passage) and around the stop press:
  acceleration and its jolt, rotation rate and the microphone waveform, with the IMU jolt and
  the sound onset marked.

Per recording it reports:
* **what the normal StickS3 firmware would have done** with the recording: its lifecycle capture
  and analysis replayed on the samples (windows, how each ended, class, takeaway, top, passage or
  contact, tempo, speed, face). Options `--club` (default driver) and `--roll` (the stick's roll
  about the shaft, default 270°: the firmware's nominal mount since lc-0.2);
* a model-free cross-check of the phases (rotation across the shaft: takeaway, top, peak);
* the half second before the takeaway: rotation RMS and maximum, how long the club was still
  under 3 / 8 / 15 / 30 °/s, green → takeaway, and when the firmware's "Ready" was last on;
* the IMU's measured rate, lost samples and FIFO read timing; at address the gyro bias and noise,
  accelerometer noise, the direction of gravity and **the stick's roll estimated from the data**;
  in the swing the peak rotation and acceleration, clipped samples per axis and the impact jolt;
* the microphone's measured rate, floor, loudest sound, clipped samples, the backswing and
  downswing levels and the **whoosh** against the floor, and a **ball strike** only if, above
  1 kHz, a 1 ms frame jumps 15 dB within 50 ms before to 80 ms after the passage (onset, main
  frequency, delay after the IMU's jolt);
* at the stop press: mic − IMU, and the button event's lag behind the press;
* temperatures and battery. A summary table compares the recordings.

The IMU is read in the StickS3's axes (X along the stick); right-handed.

## 7. Serial commands (USB, 115200)
The download page uses these; a serial monitor works too. Answers are one JSON line; log lines
start with `exp:`. While recording or saving, everything but `exp info` answers `{"t":"exp_busy"}`.
In Swing mode every `exp` command answers `{"t":"exp_mode","mode":"swing","msg":…}` ([03 §7](03_interfaces.md)).

| Command | Answer |
|---------|--------|
| `exp info` | `{"t":"exp_info","fw","imu_ok","mic_ok","fs_ok","recs","next","free","total","rtc","batt_mv","batt_pct","mic_vol","red_ms","gap_ms","max_s","state","err","reset","mode"}` (`mode` "experiment" since fw 0.4.0-exp2) |
| `exp ls` | `{"t":"exp_ls","files":[{"id","name","bytes","dur_s","rtc_start","end"}],"free","total"}` |
| `exp get <id>` | `exp_begin {"id","name","bytes"}`, lines `d <base64 of ≤ 768 bytes>`, `exp_end {"id","bytes","crc32","lines"}` (CRC-32 as zlib, over the file) |
| `exp rm <id>` / `exp rm all` | `{"t":"exp_rm","removed","free"}` |
| `exp time YYYY-MM-DDTHH:MM:SS` | sets the clock (local time): `{"t":"exp_time","ok","rtc"}` |
| `exp mic <0-255>` | codec ADC volume register (191 = 0 dB, 0.5 dB steps; kept): `{"t":"exp_mic",…}` |
| `exp cd <red_ms> <gap_ms> <max_s>` | countdown timing and limit (kept): `{"t":"exp_cd",…}` |
| `regs` | the BMI270 configuration readback |
| `mode swing` | switch to the Swing mode (idle only; restarts), as the side key pressed twice |

## 8. The recording file (.gsx)
Defined in `firmware/src/exp/exp_format.h`; readers: `sim/swingsim/gsx.py` and `web/experiment.js`.
`"GSX1"`, then sections `tag (4 bytes) | u32 length | payload`, little-endian, in this order;
readers skip unknown tags. Times are `esp_timer` µs since boot.

| Section | Contents |
|---------|----------|
| `META` | JSON: `rec`, `fw`, `rtc_start`, `t0_us` (the press), `t_end_us`, `dur_s`, `end` (stop / timeout), `reset_reason`, `countdown`, `imu{…}` (rate, scale, ranges, register readback, frames, loss, FIFO read statistics), `mic{…}` (rate, gain, ADC volume, clip levels, blocks, failures), names of the `slow` kinds and `events` codes |
| `IMUS` | int16 × 6 per frame: gx gy gz ax ay az, raw counts |
| `IMUK` | 16-byte records `index, k, lost`: the first frame's sample number, then one per jump (FIFO loss) |
| `POLL` | 16-byte records `t_us, k_end, fifo_bytes, frames`: one per FIFO read (the IMU's clock) |
| `MICS` | int16 PCM |
| `MICT` | 16-byte records `t_us, n_end, flags`: one per 256-sample block (the mic's clock) |
| `SLOW` | 16-byte records `t_us, kind, value` (float) |
| `EVNT` | 16-byte records `t_us, code, arg` |

**Timing.** A FIFO read or a finished mic block is stamped after its samples. The readers fit
`t = t₀ + period × index` to the lower edge of the stamps (`gsx.fit_clock`), which gives each
sensor's true rate (the BMI270's own oscillator is not exactly 1600 Hz) and puts the IMU and the
microphone on one time axis within about a millisecond. The report checks this alignment on
the stop click and on the strike.

## 9. Checked on hardware (2026-12-04, five recordings)
* Recording, saving, the USB download and the CRC checks: all five recordings complete.
* The microphone at unity gain and ADC 0 dB: works, no clipping (loudest: the button clicks at
  −17 to −20 dBFS); **a ball strike is still untested** (§12).
* The countdown, the buttons and the battery readings: work. The clock was not set yet (the page
  sets it from now on).

**What to send back:** the ZIP of the five recordings, the notes per recording number, and if
anything failed, the USB log (`pio device monitor`, or the page's USB log) from power-on.

## 10. Afterwards: Experiment step 2 (the plan before the recordings)
With the five recordings: which signals mark "ready at address" reliably (stillness, tilt,
duration), how the swing starts and ends in each sensor, whether the gyro or accelerometer clip,
whether the strike sound helps to confirm impact or to time it, and what the stop press looks
like in the data (so step 2's automatic capture can cut it off). Step 2 then turns these into
the capture rules of the normal firmware, tested again with the same procedure.

## 11. Findings from the first five recordings (2026-12-04)
The user's five practice swings (no ball), "all the same flow, backswing, swing, follow-through";
the last one ended with the club still pointing up; every swing started after green. Club not
yet named (the report assumed a driver; only speed and lever depend on it). Report:
`python sim/exp_report.py golfsense_experiment_2026-12-04_124933.zip`. The recordings stay with
the user (not in the repository).

### 11.1 Sensors and timing
| | Result |
|---|---|
| IMU | 62,916 frames, **0 lost**; measured **1592.6 Hz** (1592.58–1592.66; nominal 1600, −0.46 %). The normal firmware already analyses with its measured rate (SR-4) |
| FIFO reads | every 4.0 ms (max 7 ms), ≤ 11 frames (143 of 2048 bytes) |
| Microphone | 15999.75 Hz, no lost blocks; first sample 20–28 ms after the press |
| Sensor alignment | the stop click: mic − IMU jolt = −0.35 to −1.7 ms (within ~1 ms) |
| Button event | 18–24 ms after the press itself (its jolt and click) |
| Temperatures | IMU 45–47 °C, chip 45–48 °C, slowly falling |
| Battery | 3.44 → 3.32 V (17 → 3 %): nearly empty. Charge before the next session |

### 11.2 What the data show
* **The attachment.** At address, gravity is 26–32° from the stick's X axis: **X runs along the
  shaft toward the grip** (confirms HW-1). The stick's **roll about the shaft is 270°** (268–273°
  from gravity, the 180° ambiguity settled by the takeaway's direction, right-handed). The
  firmware assumed 60° (the v0.3 product design): tempo and face hardly depend on it, but the 3D
  view was mirrored (the takeaway shown going toward the target).
* **Before the takeaway the club was not always still.** Last 0.5 s before the takeaway:

  | Rec | \|ω\| RMS (°/s) | max (°/s) | still under 8 °/s (50 ms RMS) | green → takeaway (s) |
  |---|---|---|---|---|
  | 1 | 1.5 | 3.9 | 1.02 s | 0.33 |
  | 2 | 1.3 | 2.3 | 1.67 s | 0.52 |
  | 3 | 12.6 | 41 (a waggle 0.3 s before, \|a\| 1.8 g) | 0 | 1.29 |
  | 4 | 10.9 | 21 | 0.08 s | 0.41 |
  | 5 | 13.3 | 32 | 0.01 s | 0.41 |

  A still-address rule (v0.3: under 8 °/s for 0.4 s) would miss 3 of 5. The lifecycle detector
  needs no still address, and found all five. Its "Ready" display (under 15 °/s for 0.3 s) was
  never on after green for #4 and on 3 % of the time for #5.
* **The swing.** The firmware's analysis (replayed): tempo 2.66, 2.76, 2.33, 2.88, 2.97 (backswing
  0.92–1.21 s, downswing to the passage 0.39–0.42 s), backswing 261–287°. The model-free check
  agrees: backswing 0.91–1.12 s, top → peak rotation 0.37–0.39 s, ratio 2.50–2.90. #3 is the
  quickest backswing in both. Peak rotation 1413–1922 °/s: **the gyro never clipped** (largest axis
  70 % of 2000 °/s).
* **The accelerometer's X axis (along the shaft) clips at +16 g in every swing**, around the
  fastest rotation (4–92 samples; up to 82 in a row, 51 ms); the other axes stay under 4.5 g.
  16 g is the BMI270's largest range. The firmware already uses the gyro for speed (SR-12); an
  impact shock must come from the other axes, the gyro or the microphone.
* **No rest after the swing.** The club kept moving (still 32–127 °/s 0.8–1.2 s after the passage,
  then faster again while reaching for the button). The finish rule (under 30 °/s for 0.35 s)
  never fired, so the capture would have run to its 8 s timeout: the result 6–7 s after the swing.
  #5's raised finish only broke the old v0.3 analysis ("never returned through the address").
* **Microphone.** Floor −82 to −85 dBFS (−71 and −73 in #3 and #4, sound during the countdown).
  The **downswing whoosh** is clear: 31–47 dB over the floor on average from the top to the
  passage, peaking 47–60 dB over it (−24 to −26 dBFS) 19–79 ms before the fastest rotation. The
  backswing is near the floor (−4 to +10 dB). No strike (no ball): the first strike test counted
  wind gusts at 100–150 Hz as strikes, so the report now listens above 1 kHz only.

### 11.3 Changed in the normal StickS3 firmware (lifecycle lc-0.2, preliminary step 2)
The user: "use what we have for preliminary findings to update the other app". Replaying the
five recordings through the normal firmware found every swing; three things changed:

| | lc-0.1 | lc-0.2 | On the recordings |
|---|---|---|---|
| Window end without a rest | at the 8 s timeout | **`follow`: 2 s after the downswing** is seen; then the capture waits for a rest before it arms again (as after a timeout) | the result 1.6–1.7 s after the passage instead of 6–7 s |
| "Ready" display (never a gate) | under 15 °/s for 0.3 s | **under 30 °/s** (= the quiet limit) | on until the takeaway for #1, #2, #4, #5; #3 until its waggle |
| Gyro bias at a moving address | the address's mean rate | **zero** if that mean exceeds 1 °/s (the BMI270's offset was < 0.5 °/s); also for the 3D trace | #3: face 28° → 18° (the others 10–18°), backswing 276 → 282° |
| Nominal mount (uncalibrated) | roll 60° | **roll 270°** (the user's attachment) | the 3D view: takeaway away from the target |

Checked: the Python reference and the C++ twin match (`sim/compare_lifecycle.py`, double and float,
23 scenarios including a swing without a rest and a creeping address), `compare_cpp` matches,
`pytest sim/tests` passes; the `p3` build is unchanged in behaviour. Not changed: the takeaway and
top methods (they found all five), the capture's onset, and impact detection (no ball yet).

## 12. Next: at the range with a ball
Use the **Experiment mode** for the range session (side key twice): only it records the
microphone, and the strike is the main open question. Five to ten swings with the same club and
attachment, noting for each number whether the ball was hit well, thin, fat or missed. Then the
report replays each recording through lc-0.2, so it also shows what the normal firmware would say.
For live results in between, switch to the Swing mode (side key twice again).

Open questions the range recordings answer:
* the strike sound: level (does the mic at 0 dB clip? the whoosh already peaks at −24 dBFS; `exp
  mic` lowers the ADC), onset against the IMU's jolt, frequency, and whether it marks contact;
* the impact in the IMU with the shaft axis clipped (the shock on Y and Z, the drop in rotation);
* a real finish (held, or not) and the follow window;
* the address before a real shot (stiller or not).
Also: the club's name (for speed), and a charged battery.


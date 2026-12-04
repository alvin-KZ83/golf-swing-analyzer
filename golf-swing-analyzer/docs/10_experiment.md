# 10 — Experiment step 1: raw recordings of every StickS3 sensor

**Status (2026-12-04):** firmware, download page and report are built and tested on the PC
(`pytest sim/tests`: 115 passed, including the page in Chromium against a simulated stick).
**Not yet run on a StickS3.** §9 lists what is unverified on hardware.

## 1. Goal
The user's restart (2026-12-03): before tuning any automatic swing detection, record swings in
a controlled way and look at everything the stick's sensors produce.

* **Experiment step 1 (this document):** the StickS3 in its current attachment. Press the
  button → the screen shows red, red, green → one swing → press the button to end it. Five
  swings. The stick does no processing: it stores **all sensor readings** for analysis on a
  computer, to learn what each sensor outputs and what can be used for swing analysis.
* **Experiment step 2 (later):** use what step 1 shows to redo the automatic capture (the stick
  waits for the ready moment at address, then records the swing on its own).

The experiment is a separate firmware build (`sticks3_exp`). The normal GolfSense firmware, the
app and Part 3 are unchanged.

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

## 3. Flash the experiment firmware
Use the merged image `golfsense_sticks3_exp1_<commit>_merged.bin` the same way as
[08 §1 A](08_bringup.md): Espressif's web flasher (https://espressif.github.io/esptool-js/) in
Chrome or Edge, **Connect**, flash address **0x0**, **Program**, then press the power button once.

> **The experiment firmware has its own flash layout** (2 MB program, about 6 MB for
> recordings). Flashing it **erases the normal firmware's swing log** on the stick. Sync the app
> first if you want to keep it. To go back, flash the normal image (for example
> `golfsense_sticks3_v0.4.0_80029c9_merged.bin`) at 0x0; download the recordings before that,
> because they are erased in turn.

After it starts, the screen shows **Experiment**, the battery, "Saved: 0  Free: 5.x MB" and
"A: record (red, red, green)". Button A is the big button on the front.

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
   shows the firmware, free space and battery, and sets the stick's clock to the computer's.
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
  temperatures and battery on one time axis; the countdown shaded; takeaway, top and impact
  from the reference analysis marked.
* `rNNNN_timing.png`: ±80 ms around the impact and around the stop press: acceleration and its
  jolt, rotation rate and the microphone waveform, with the IMU jolt and the sound onset marked.

Per recording it reports: the IMU's measured rate, lost samples and FIFO read timing; at
address the gyro bias and noise, accelerometer noise and the direction of gravity; in the
swing the peak rotation and acceleration, clipped samples per axis and the impact jolt; the
reference analysis (the firmware's v0.3 settings, nominal mount: tempo, backswing, downswing,
head speed) and the lifecycle detector's class; the microphone's measured rate, floor, loudest
sound, clipped samples, the strike sound (level, onset, main frequency) and the whoosh against
the floor; the mic − IMU delay at impact and at the stop click; temperatures and battery. A
summary table compares the recordings.

## 7. Serial commands (USB, 115200)
The download page uses these; a serial monitor works too. Answers are one JSON line; log lines
start with `exp:`. While recording or saving, everything but `exp info` answers `{"t":"exp_busy"}`.

| Command | Answer |
|---------|--------|
| `exp info` | `{"t":"exp_info","fw","imu_ok","mic_ok","fs_ok","recs","next","free","total","rtc","batt_mv","batt_pct","mic_vol","red_ms","gap_ms","max_s","state","err","reset"}` |
| `exp ls` | `{"t":"exp_ls","files":[{"id","name","bytes","dur_s","rtc_start","end"}],"free","total"}` |
| `exp get <id>` | `exp_begin {"id","name","bytes"}`, lines `d <base64 of ≤ 768 bytes>`, `exp_end {"id","bytes","crc32","lines"}` (CRC-32 as zlib, over the file) |
| `exp rm <id>` / `exp rm all` | `{"t":"exp_rm","removed","free"}` |
| `exp time YYYY-MM-DDTHH:MM:SS` | sets the clock (local time): `{"t":"exp_time","ok","rtc"}` |
| `exp mic <0-255>` | codec ADC volume register (191 = 0 dB, 0.5 dB steps; kept): `{"t":"exp_mic",…}` |
| `exp cd <red_ms> <gap_ms> <max_s>` | countdown timing and limit (kept): `{"t":"exp_cd",…}` |
| `regs` | the BMI270 configuration readback |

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

## 9. Not yet checked on hardware
* The microphone with these settings: unity gain and the codec's ADC at 0 dB instead of
  M5Unified's +32 dB for speech (chosen so a ball strike does not clip; `exp mic` changes it).
  Whether the codec register write after `M5.Mic.begin()` takes effect, and the block timing.
* Saving speed to flash (about 0.5 MB for a 10 s recording) and USB download speed.
* The countdown and screens on the stick, the button events, the clock (RX8130) and the
  battery readings.

**What to send back:** the ZIP of the five recordings, the notes per recording number, and if
anything failed, the USB log (`pio device monitor`, or the page's USB log) from power-on.

## 10. Afterwards: Experiment step 2
With the five recordings: which signals mark "ready at address" reliably (stillness, tilt,
duration), how the swing starts and ends in each sensor, whether the gyro or accelerometer clip,
whether the strike sound helps to confirm impact or to time it, and what the stop press looks
like in the data (so step 2's automatic capture can cut it off). Step 2 then turns these into
the capture rules of the normal firmware, tested again with the same procedure.

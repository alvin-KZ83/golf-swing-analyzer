# GolfSense web app (Part 2 design)

A single page for Chrome on Android. It connects to the sensor over Web
Bluetooth, tells the golfer after each swing whether it was "in the zone" (and if
not, the one thing to change), and tracks consistency per session and over weeks.
History stays on the phone (IndexedDB). There are no external libraries, and it
works offline once installed (service worker). Design:
`docs/04_presentation_design.md`.

## Try it now (no sensor needed)
```powershell
cd web
python -m http.server 8765
```
Open http://localhost:8765 and press **Demo**. It loads 7 simulated past weeks,
then replays the 8th session swing by swing, through the same path the sensor's
messages use.

## On the phone
Web Bluetooth only works on a secure page (https), or on `localhost`. Options:
* Host the `web/` folder on any static HTTPS host (for example GitHub Pages),
  open it in Chrome on Android, then use "Add to Home screen" so it works
  offline at the range.
* For development: `adb reverse tcp:8765 tcp:8765` with the phone on USB, then
  open http://localhost:8765 on the phone.

## Tabs
* **Now:** after each swing:
  * the verdict (icon + words);
  * the big tempo ratio;
  * tempo and face **zone gauges** (shaded zone, last 10 swings as dots);
  * speed and backswing length;
  * a strip of the last 10 swings ("7 of last 10 in the zone").

  In **Learning** mode it shows only "Swing 3 of 5", then a set summary. In
  **Self-check** mode it asks "How did it feel?" first.
* **Session:** zone-hit %, best streak, mean ± spread per metric with the change
  since the previous session, per-swing charts and the swings table (the charts'
  table view). Includes the CSV export.
* **Progress:** per club, across sessions: zone-hit %, tempo spread, face
  spread, speed. Also personal bests and "what to practise next".
* **Setup:**
  * feedback mode and zone mode (sent to the sensor);
  * mount calibration (2 poses) and speed calibration against a launch monitor
    (FR-11);
  * sync and raw data;
  * clear data.

## Files
| File | What |
|------|------|
| `index.html`, `app.js`, `style.css` | The app |
| `feedback.js` | Zone logic (coverage zones, one cue per swing). Twin of `firmware/lib/swing_core/feedback.cpp` |
| `demo_history.json`, `demo_swings.json` | Simulated swings for the demo (`sim/export_progress.py`, `sim/export_demo.py`) |
| `sw.js`, `manifest.webmanifest`, `icon.svg` | Offline install |
| `experiment.html`, `experiment.js` | Experiment step 1: download the StickS3 experiment recordings over USB (Web Serial, desktop Chrome/Edge) as a ZIP: `.gsx`, IMU CSV, the brief's raw CSV, mic WAV, events, slow sensors, metadata (docs/10_experiment.md). Twin reader of `sim/swingsim/gsx.py` |
| `dev/experiment_e2e.js` | Browser test of `experiment.html` with a simulated stick on a fake serial port (run by `sim/tests/test_experiment.py`) |
| `dev/tests.html` | Browser checks: UX-3 on the learner population, JS = C++, contrast, DOM, timing |
| `dev/device.html`, `dev/device_ui.js` | Pixel-exact StickS3 screen mock and its checks (twin of `firmware/src/ui.cpp`) |
| `dev/make_fonts.py` → `dev/m5fonts.json` | M5GFX glyphs for the mock (also writes the host font metrics for `ui.cpp`) |
| `dev/fb_*.csv`, `dev/fb_pop_expected.json`, `dev/device_*.txt` | Test vectors written by `sim/export_feedback_vectors.py`, `sim/study_feedback.py --export`, `sim/export_device_log.py` |

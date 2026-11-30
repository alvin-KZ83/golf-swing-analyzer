# Part 2 — Presenting the data: design & requirements

| | |
|---|---|
| Version | **v0.3** (after two evaluation rounds, §9). v0.1 was the first design; v0.2 fixed contrast and tuned the zone steps; v0.3 replaces the zone controller and adds the device screen |
| Date | 2026-11-28 |
| Builds on | Part 1 design v0.3 (`01_design_requirements.md`), protocol (`03_interfaces.md`) |

## 1. The problem

Part 1 answered *what* the sensor can measure. Part 2 answers *how to show it so
a beginner actually builds a repeatable swing*. A screen full of accurate
numbers is not the goal. The goal is the right message, at the right moment,
in a form readable in two seconds between shots.

## 2. What motor-learning research says (design basis)

| # | Finding | Source | Design consequence |
|---|---------|--------|--------------------|
| L1 | **Guidance hypothesis.** Feedback after every attempt can make learners depend on it instead of their own feel. Reduced-frequency or summary feedback often gives better *retention*, but the evidence is mixed | Salmoni, Schmidt & Walter 1984 (via Winstein, Pohl & Lewthwaite 1994; Wulf & Schmidt 1989; Winstein & Schmidt 1990) [P2-1] | Offer a **Learning mode**: per-swing detail is hidden and a summary comes every 5 swings. Default to every-swing feedback only for the first sessions |
| L2 | **Bandwidth feedback.** Feedback is given only when the error is outside a tolerance band. It reduced error and stabilised performance more than giving the same amount of feedback at random; wide bands suit complex skills | Lee & Carnahan 1990; Sherwood 1988; judo study 2018 [P2-2] | Every metric is judged against a **zone**. Inside the zone the message is just "in the zone". Details appear only outside it. Beginners start with **wide** zones |
| L3 | **Self-controlled feedback.** Learners who choose when to see feedback learn better. They mostly ask after trials they felt were good, and experiencing success matters | Chiviacowsky & Wulf 2002; Chiviacowsky, Wulf & Lewthwaite 2012 [P2-3] | **Self-check mode**: the golfer first says how it felt (good / off), then sees the result. "Show details" is always one tap away. Zones adapt so success is common but not automatic |
| L4 | **External focus.** Attention on the club's motion gave more accurate golf shots than attention on the arms (beginners and experts); one study found the opposite for low-skill golfers | Wulf & Su 2007; Perkins-Ceccato et al. 2003 [P2-4] | Tips talk about **the club and the rhythm**, never body parts ("smooth, slower takeaway", not "rotate your wrists") |

## 3. Users and moments

| Moment | Where the eyes are | Time available | What is needed |
|--------|-------------------|----------------|----------------|
| **A. Between shots** (at the mat) | StickS3 screen on the club, or the phone on the bench | 2–5 s glance | Was that swing in the zone? If not, the *one* thing to change |
| **B. End of a set** (after 5–10 balls) | Phone | 10–30 s | How consistent was the set? Better or worse than before? |
| **C. After the session** (at home) | Phone | minutes | Progress over weeks, per club; what to practise next time |

## 4. Feedback model

### 4.1 Zones (bandwidth feedback, L2) **[v0.3]**
| Metric | Target | Starting half-width | Limits | Why this metric |
|--------|--------|---------------------|--------|-----------------|
| Tempo ratio (full swing) | 3.0 : 1 | ±0.60 (= the maximum) | ±0.10 … ±0.60 | The core rhythm metric; measured accurately at every speed |
| Tempo ratio (putt) | 2.0 : 1 | ±0.45 | ±0.08 … ±0.45 | Tour putting tempo 1.9–2.1 [S11] |
| Face angle at impact (full swing) | 0° (square to address) | ±9° | ±1.5° … ±9° | The direction-control metric |
| Face angle at impact (putt) | 0° | ±4.5° | ±0.8° … ±4.5° | |

The minimum widths sit just above the measurement error (tempo ±0.10 is the
PR-2 accuracy; face ±1.5° is above the 1.2° p95 face error for beginners).
Speed is shown, but **not** zoned: chasing speed works against rhythm for a
beginner. Its spread still appears in the summaries.

**Adaptive width: "coverage zones" (L2 + L3) [v0.3].** After each swing with a
club, each zone's half-width is set to the value that would have covered a share
*q* of that club's last 10 swings on that metric (*q* = 0.806 = √0.65, so about
65 % of swings land inside both zones). Technically: the order statistic of rank
*q*·(*n* + 1) of the recent absolute errors, interpolated, then clamped to the
limits. A new club starts at the widest zone for its first 5 swings. The zone
follows the golfer's own spread: it narrows as they become consistent and opens on
a bad day, so success stays common but is never automatic. Zones are kept per
club (putts on any club use the putter's zones) and survive power-off. They can
be frozen ("fixed") in Setup.

*Why not the v0.1/v0.2 step controller* ("every 5 swings, if ≥ 80 % in zone
narrow, if < 50 % widen"): it reacts too slowly. A true beginner got 36 % of their
first 10 swings in the zone, and only 47 % of putting sessions stayed in the
50–80 % band (§9).

### 4.2 The one message per swing
1. Every zoned metric inside its zone → **"In the zone"** (good status, check icon).
2. Otherwise, pick the metric furthest outside its zone, measured in zone
   widths, and show its cue (warning status, icon + words):

| Out of zone | Cue on the phone (≤ 6 words) | Same cue on the device (fits the 240 px bar) |
|-------------|------------------------------|-----------------------------------------------|
| Tempo below the zone (backswing rushed) | "Smoother, slower takeaway" | "Slower takeaway" |
| Tempo above the zone (downswing late or slow) | "Swing through without pausing" | "Swing through" |
| Face open | "Let the clubface close through impact" | "Let face close" |
| Face closed | "Hold the clubface square longer" | "Hold face square" |

A practice swing (no ball) is judged on tempo only.

**Who judges [v0.3].** The sensor judges every swing and sends the verdict in the
record (`zone`: in, cue, the widths used). It judges the values as written in the
record (ratio to 0.01, face to 0.1°), so the phone, which parses the same numbers,
always reproduces it; the phone shows the sensor's verdict as given (UX-11).

### 4.3 Feedback modes
| Mode | After each swing | After 5 swings | For whom |
|------|------------------|----------------|----------|
| **Every swing** (default for the first 3 sessions) | Verdict + numbers | Set summary | Early sessions: learning what "in the zone" feels like |
| **Learning** | "Swing 3 of 5": no result at all, not even in/out [v0.3] | Set summary (zone hits, tempo mean ± spread, face mean ± spread) | Building retention (L1) |
| **Self-check** | "How did it feel?" good / off → then verdict + whether the feel matched | Set summary + feel-match rate | Training internal feel (L3) |

The mode is chosen on the phone and sent to the sensor, which shows the same flow
on its screen. In self-check the question appears on both; whichever is answered
first closes the other (§03 interfaces). With no answer within 8 s the result is
shown anyway.

## 5. Screens

### 5.1 StickS3 (240 × 135, moment A) **[v0.3]**
**Legibility basis.** The 1.14" 240 × 135 panel has 241.6 px per inch (0.105 mm
per pixel). The golfer reads it at about 40 cm, holding the club up between
shots. Screen-text guidance puts character height at 16–22 arcmin, with 16 as
the floor (ISO 9241-303 and related reviews [P2-5]). At 40 cm, 16 arcmin is
1.86 mm, or 18 px. So:
* the verdict uses FreeSansBold 12 pt: capitals 18 px tall (16.3 arcmin);
* the tempo uses the 7-segment Font 7: digits 46 px tall (42 arcmin);
* values use Font 4 (capitals 18 px);
* labels use Font 2 (capitals 10 px, 9 arcmin). Labels are read up close only;
  nothing needed at a glance is that small.

Every-swing layout (drawn pixel-exact by `web/dev/device.html`):
```
┌──────────────────────────────────────────┐
│ Driver                    ● BLE  86%      │  header (Font 2); ● = capture state
├──────────────────────────────────────────┤
│ (✔) In the zone                           │  verdict bar: colour + icon + words
│ ┌─┐  ┌─┐                  74 mph          │  tempo (Font 7)   speed (Font 4)
│ │3│. │0│ : 1              1.2° open       │                   face (Font 4)
│ ├────[··•●··|·····]────┤          7/10    │  zone gauge: band = zone, dots = last 10,
└──────────────────────────────────────────┘  ● = this swing; in-zone count
```
Other screens (all in the mock):
* no swing yet ("Hold still" / "Ready");
* learning mode, "Swing 3 of 5" plus 5 progress dots (no result);
* learning set summary (hits of 5, tempo mean ± spread, face mean ± spread, the
  5 swings on the gauge);
* self-check question ("front key good · side key off", 8 s countdown), then the
  verdict with "feel match / differs";
* session summary (in zone n/N, best run, tempo and speed or face mean ± spread);
* calibration and error.

Colours are status colours with dark text (green 6.3 : 1, amber 11.4 : 1). The
lowest text contrast on any screen is 4.66 : 1, computed in RGB565.

### 5.2 Phone (moments A, B, C): three tabs
* **Now**
  * Verdict banner (icon + words).
  * Big tempo with a **zone gauge**: shaded zone plus the last 10 swings as dots, so
    the tightness of the cluster *is* the consistency.
  * Face gauge.
  * The one cue.
  * Small secondary numbers.
  * Set strip: last 10 swings as filled (in zone) or hollow dots, with "7 of 10".
* **Session**
  * Zone-hit %, best streak, mean ± spread per metric.
  * Comparison with the previous session (Δ, with direction words).
  * Per-swing charts and the table.
* **Progress**
  * Per club, across sessions: zone-hit % per session, tempo spread per session,
    face spread per session, speed.
  * Personal bests.
  * "What to practise next": the metric with the lowest zone-hit %.
* **Setup:** feedback mode, zone mode (auto or fixed widths), mount and speed calibration, data export.

## 6. Requirements (UX)

| ID | Pri | Requirement | Verify |
|----|-----|-------------|--------|
| UX-1 | M | Glanceable. Phone hero ≥ 56 px. **[v0.3]** Device: verdict capitals ≥ 18 px and tempo digits ≥ 40 px (≥ 16 arcmin at 40 cm on the 241.6 ppi panel). The verdict is always icon + words + colour, never colour alone | tests.html (DOM), device.html (glyph sizes) |
| UX-2 | M | Exactly one message per swing ("in the zone" or one cue), chosen by the rule in §4.2 | Logic tests |
| UX-3 | M | **[v0.3, restated]** Adaptive zones keep success common but not free, tested on a population of simulated learners (each improving over 8 sessions, every swing through the full sensor chain). (a) The mean in-zone rate of every session, per club, is 55–75 %. (b) The share of learner-sessions inside 50–80 % is ≥ 90 % of what an ideal controller would reach (one with a fixed 65 % success chance, so only binomial noise). *Why restated:* one learner cannot test "50–80 % in every session"; with 12 putts a session, even the ideal controller misses the band in 1 session of 4 | sim/study_feedback.py (C++), tests.html (JS twin, same population) |
| UX-4 | S | Three feedback modes (every swing, learning, self-check) on the device and the phone | Logic tests + demo + device mock |
| UX-5 | M | Session view: zone-hit %, best streak, mean ± spread, Δ vs the previous session | Harness + demo |
| UX-6 | M | Progress view: per-club trends across ≥ 2 sessions (zone-hit %, tempo spread, face spread, speed) | Harness + demo |
| UX-7 | S | Self-check: record the feel; show the feel-match rate | Logic tests |
| UX-8 | M | Cues use club / rhythm language, ≤ 6 words, no jargon (L4) | Review (string table) |
| UX-9 | M | Accessibility: text contrast ≥ 4.5 : 1 (large text ≥ 3 : 1) in light and dark, and on the device in RGB565; status = icon + label; every chart has a table view | tests.html, device.html (computed contrast) |
| UX-10 | S | Speed: Now view updates < 50 ms after a swing arrives; Progress view with 2000 swings renders < 300 ms | Harness (timing) |
| UX-11 | M | The device and the phone show the same verdict for the same swing. **[v0.3]** The sensor's verdict travels in the record and is judged on the recorded values | Shared test vectors (C++ and JS), over the demo history and the whole population |
| UX-12 | M | Works offline, no account; all data stays on the phone and the sensor | Inspection |
| D-1 | M | **[v0.3]** Device screen: no text clipped or overlapping other text or graphics, in every screen state | device.html (pixel check, real glyphs) |
| D-5 | M | **[v0.3]** The firmware screen code draws exactly what the reviewed mock draws | device.html vs `ui.cpp` built on the PC (draw-call logs) |

## 7. Virtual test environment (Part 2)
1. **Progression data** (`sim/export_progress.py`): one simulated beginner over 8
   sessions for the demo. Their tempo, face and speed spreads shrink and their mean
   tempo moves toward 3 : 1. The data goes through the full Part 1 chain (swing
   model → BMI270 model → analysis), so it carries real measurement noise.
2. **Learner population** (`sim/study_feedback.py`) **[v0.3]**: 120 learners, the
   same beginner model with individual differences:
   * learning time constant 2–5 sessions;
   * own starting tempo (±6 %) and face bias (±2°);
   * day-to-day form (spread × e^N(0, 0.15)).

   Each learner makes 8 sessions × (28 driver swings + 12 putts), 38,400 swings in
   all, every one through the full chain. The study builds the **real firmware
   file** `feedback.cpp` (and candidate variants) on the PC and scores each one
   against UX-3.
3. **Feedback logic** in one small module (`web/feedback.js`) with a C++ twin
   (`firmware/lib/swing_core/feedback.*`). Both run the same test vectors (UX-11):
   the demo history (320 swings, widths compared to 1e-12) and the whole population.
4. **Test page** (`web/dev/tests.html`) runs in the browser:
   * logic tests (UX-2/3/8/11), with the JS twin over the population;
   * contrast for every text/surface token pair in both themes (UX-9);
   * DOM checks (UX-1);
   * render timing with 2000 swings (UX-10).
5. **Device screen mock** (`web/dev/device.html`, `device_ui.js`) **[v0.3]**:
   * The StickS3 screen is drawn into a 240 × 135 RGB565 raster with the M5GFX
     glyph bitmaps, extracted from the library sources by `web/dev/make_fonts.py`.
     Text width and placement follow LovyanGFX's own rules.
   * It renders 25 scenarios covering every screen state and checks:
     * clipping and overlap (D-1);
     * contrast (UX-9);
     * glyph sizes (UX-1).
   * `sim/export_device_log.py` builds `firmware/src/ui.cpp` on the PC against a
     fake M5 canvas that logs every call. The mock must produce the identical log
     (D-5).

## 8. Results (v0.3)

| Check | Result |
|-------|--------|
| UX-3 driver: mean in-zone % per session 1 → 8 | 58 · 64 · 68 · 69 · 68 · 68 · 69 · 68 ✔ |
| UX-3 putter: mean in-zone % per session 1 → 8 | 67 · 71 · 73 · 73 · 70 · 69 · 69 · 66 ✔ |
| UX-3 learner-sessions inside 50–80 % (driver / putter) | 94 % / 71 % vs ideal 93 % / 76 % (ratio 1.02 / 0.93) ✔ |
| First 10 swings of a true beginner in the zone (driver / putter) | 61 % / 68 % (v0.2: 36 % / 41 %) |
| UX-11 JS = C++ | 320 demo swings (verdicts and widths to 1e-12) and 38,400 population swings: identical |
| UX-9 phone contrast | lowest 4.85 : 1 (dark, tertiary text) ✔ |
| Device D-1, UX-9, UX-1 | 25 scenarios: nothing clipped or overlapping; lowest contrast 4.66 : 1; verdict 18 px, tempo 46 px ✔ |
| Device D-5 | 1201 draw calls, identical ✔ |
| UX-10 | Now view 3.3 ms per swing; Progress 9 ms with 2240 swings ✔ |
| Firmware build (PlatformIO, StickS3) | OK: RAM 38.4 KB, flash 938 KB |

## 9. Evaluation rounds
| Round | Finding | Change |
|-------|---------|--------|
| v0.1 → v0.2 | CRLF in the C++ vector file gave false JS/C++ mismatches | Vectors written with LF; the test page accepts both |
| v0.1 → v0.2 | Small tertiary text 3.5 : 1 and white on the accent button 4.42 : 1 (light) / 3.64 : 1 (dark) | `--text-3` and `--accent-bg` tokens: 5.27 / 4.85 : 1 and 5.39 : 1 |
| v0.1 → v0.2 | Only 11 of 16 session cells of the demo learner in 50–80 % | Steer the overall success rate; wider starting zones. Still 5 of 16 |
| v0.2 → v0.3 | The single-learner test measured noise: an ideal controller passes all 16 cells only about 6 % of the time (0.93⁸ × 0.76⁸) | UX-3 restated on a population, against the ideal-controller baseline |
| v0.2 → v0.3 | Population: the step controller lags. Session 1 at 41 % / 43 %, first 10 swings 36 % / 41 %, putting sessions in band 47 % (ideal 76 %) | Coverage zones (§4.1). Window 10 beat 15; starting wide fixed session 1. Smoothing and a higher *q* were worse |
| v0.2 → v0.3 | The device verdict could differ from the phone's at a zone edge, because the device judged unrounded values and the record holds rounded ones | The device judges the recorded values; the phone takes the device's verdict |
| v0.2 → v0.3 | Device mock: "/10" drawn over the count (width measured after a font change); "best 6 in a row" and "Mount calibration" too wide | Fixed in the mock before the port; the C++ port then matched on its first build |

## 10. Sources (Part 2)
| ID | Source |
|----|--------|
| P2-1 | Winstein, Pohl & Lewthwaite (1994), *Effects of physical guidance and knowledge of results on motor learning: support for the guidance hypothesis* — https://experts.nau.edu/en/publications/effects-of-physical-guidance-and-knowledge-of-results-on-motor-le/ ; review in Marschall, Bund & Wiemeyer (2007) — https://orbilu.uni.lu/bitstream/10993/4589/1/Publikation_Marschall_Bund_Wiemeyer_2007_EJournal%20Bewegung%20und%20Training.PDF |
| P2-2 | Lee & Carnahan (1990), *Bandwidth knowledge of results and motor learning: more than just a relative frequency effect* — https://experts.mcmaster.ca/display/publication1313886 ; Sherwood (1988), *The effect of bandwidth knowledge of results on movement consistency* — https://vivo.colorado.edu/display/pubid_105370 ; bandwidth KP in judo (2018) — https://repositorio.ufmg.br/bitstream/1843/50742/2/Effects%20of%20the%20bandwidth%20knowledge%20of%20performance%20in%20the%20acquisition%20of%20a%20judo%20motor%20skill.pdf |
| P2-3 | Chiviacowsky, Wulf & Lewthwaite (2012), *Self-controlled learning: the importance of protecting perceptions of competence* (describes Chiviacowsky & Wulf 2002) — https://www.frontiersin.org/articles/10.3389/fpsyg.2012.00458/full |
| P2-4 | Wulf & Su (2007), *An external focus of attention enhances golf shot accuracy in beginners and experts* — https://pubmed.ncbi.nlm.nih.gov/17941543/ ; Perkins-Ceccato, Passmore & Lee (2003), *Effects of focus of attention depend on golfers' skill* — https://pubmed.ncbi.nlm.nih.gov/12875310/ |
| P2-5 | Character size on screens: recommendations mostly 16–22 arcmin (ISO 9241-303 and related), review — https://pmc.ncbi.nlm.nih.gov/articles/PMC3428264 ; study raising sizes to 22 arcmin per ANSI/HFES 100-2007 and ISO 9241-303 — https://link.springer.com/10.1111/opo.13170 . (The standards' own text was not accessible; the 16 arcmin floor is taken from these secondary sources.) |

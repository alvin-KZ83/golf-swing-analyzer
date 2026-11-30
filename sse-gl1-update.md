# Club Hugger: M5Stick S3 swing analysis inspired by Sony SSE-GL1

**Research and implementation brief for the development agent**  
**Date:** 2026-11-30  
**Target hardware:** existing M5Stack StickS3 (M5Stick S3), onboard Bosch BMI270, one rigidly attached near-grip sensor.  
**Status:** design and feasibility plan, not tested firmware or a validated measurement system.

## 1. Mission and scope correction

Use the Sony Smart Golf Sensor SSE-GL1 as a commercial functional benchmark. Determine how much of its swing-analysis capability can be independently achieved with the existing S3 through better inputs, sensor configuration, calibration, signal processing, physical modeling, and personal calibration data. Preserve the existing Club Hugger mount and software where practical. The user wants a useful personal practice instrument, especially for rhythm, repeatability, strike consistency and investigating hooks, rather than a commercial clone.

**Do not purchase, repurpose, reverse-engineer, pair with, or emulate Sony's Bluetooth protocol, firmware or application.** Sony's internals are not the implementation target. Do not copy its UI or proprietary algorithm. Reuse its publicly documented measurement concepts as inspiration. Do not assume a new sensor is needed until measured evidence demonstrates a hard limitation of the S3.

Primary research question: which Sony-like outputs can be supported by the current inputs, and what low-cost refinements increase their accuracy, repeatability and usefulness?

Secondary question: which desired outputs are fundamentally underdetermined or limited by the IMU dynamic range, even with clever software?

### Evidence labels

- **Documented:** published by Sony, M5Stack or Bosch, with a reference.
- **Proposed:** independent implementation or initial experimental parameter, not Sony's disclosed method.
- **Observed:** reserve for measurements actually made on this S3.
- **Unknown:** not established; do not fill with invented values.

## 2. Sony benchmark and what to borrow

Sony's SSE-GL1 was a near-grip inertial sensor (~18 g), attached below the grip to shafts of roughly 13–16 mm diameter. It measured acceleration and angular rate, transmitted data wirelessly and used a phone for visualization and synchronized video. Its exact IMU, range, sample rate, sensor-fusion algorithm and validated accuracy are not established in the sources reviewed. See [1–4]. Its original software is not required for this project.

| Sony output or interaction | Meaning | S3 implementation target |
|---|---|---|
| Face angle | Impact face direction relative to address face; positive open/right for right-handed player | Relative face-normal orientation from calibrated rotation; difficult near high-rate impact |
| Horizontal swing path | Horizontal direction of clubhead movement near impact | Estimate velocity direction only if translation, orientation and geometry are credible |
| Attack angle | Vertical slope of clubhead movement at impact | Estimate from modeled head velocity; not shaft pitch |
| Clubhead speed | Magnitude of head velocity at impact, m/s | Physics baseline and optional personal radar calibration |
| Tempo | Backswing duration divided by downswing duration | Event segmentation; high-priority |
| 3D swing trace | Reconstructed club motion in multiple views | Start with orientation and relative arc, only later translation |
| Video review | Camera record aligned with swing | Phone video and synchronized timestamps/audio |
| Swing counting and comparisons | Historical records and visual comparisons | Local swing journal, repeatability, quality tags |

Sony's data guide [1] provides a particularly useful distinction: face angle is relative to the initial face at address. A golfer who starts misaligned can therefore obtain a misleading apparently square result. Its qualitative angle categories should not be confused with instrument accuracy. Its tempo guidance emphasizes personal successful rhythms rather than a universal ideal ratio.

### Practical lessons from Sony

1. Standardize the sensor-to-club orientation through a physical alignment mark and a repeatable clamp.
2. Require a short, still address pose to initialize each swing.
3. Include a club profile rather than treating every club as identical.
4. Convert raw motion into meaningful phases before deriving metrics.
5. Complement inertial estimates with phone video and previous swings.
6. Compare the same golfer and same club against a personal baseline before generalizing.

Sony patent US20210383101A1 / US11721027 [4] describes calibrated shaft-mounted motion data and classification of golf-swing patterns using image representations of time series. This is a useful conceptual lead, not proof the consumer product deployed the patented classifier, not a disclosure of production firmware, and not evidence of a specific accuracy. Explore independent, simpler time-series classifiers first; investigate IP separately before commercializing.

## 3. Hardware we actually have

| Parameter | StickS3 / BMI270 |
|---|---|
| SoC | ESP32-S3-PICO-1-N8R8, dual-core, up to 240 MHz |
| Memory | 8 MB flash, 8 MB PSRAM |
| IMU | BMI270, three-axis accelerometer + three-axis gyroscope |
| IMU bus | Internal I2C, address 0x68; SCL GPIO48, SDA GPIO47 |
| Accel range | ±2, ±4, ±8 or ±16 g per axis |
| Gyro range | ±125, ±250, ±500, ±1000 or ±2000 degrees/s per axis |
| Native digital output | 16 bits per axis |
| Resolution at proposed max ranges | 2048 counts/g and approximately 16.4 counts/(degree/s) |
| Accel supported ODR | Up to 1600 Hz |
| Gyro supported ODR | Up to 6400 Hz |
| Onboard microphone | MEMS microphone through audio codec; optional independent impact cue |
| Display | 135 × 240 LCD |
| Battery | 250 mAh nominal |
| Size and mass | 48 × 24 × 15 mm; 20 g before clamp |
| Transport | USB-C, Wi-Fi; ESP32-S3 BLE capability, subject to firmware |
| Magnetometer | Not documented on StickS3; treat as absent |

Sources: M5Stack [5], Bosch [6–8]. ODR is a chip capability, not the achieved six-channel logging rate or effective bandwidth of this board. In particular the internal bus, sensor FIFO mode, filter mode and driver may limit practical throughput. The board's shared I2C also serves other components; avoid competing driver ownership. The board mass is not the mounted total mass; measure the cradle and retention system separately.

### First software audit (mandatory)

Inspect the current repository and firmware before editing. Identify actual IMU class, initialization, configured ranges, ODR, filter mode, FIFO use, axis remapping, units and timestamp method. Identify any existing swing event detection, UI, phone application, data storage and mount geometry. Preserve user work and existing APIs. Report exact paths and commit/version. Do not assume a library polling loop configured at 400 Hz actually produces 400 fresh samples per second.

M5Unified provides a convenient starting point [9], and Bosch's official BMI270 SensorAPI provides explicit configuration and FIFO examples [8]. Pin dependencies, inspect the installed version and verify config readback; no guessed register writes. If M5Unified hides the required controls, implement a narrow alternative BMI270 backend using Bosch's API with a single owner of the IMU, retaining other board initialization and power management. Verify internal bus sharing and wake/sleep behavior first.

## 4. Feasibility tiers

| Output | Initial confidence | What must be established |
|---|---|---|
| Swing counting, elapsed time, backswing time | High | Reliable sampling and event labels |
| Tempo ratio, transition consistency | High | Top and end detection against video |
| Raw acceleration and angular rate profiles | High | Calibration, timestamping, clipping flags |
| Repeatability and relative angular motion | High–moderate | Repeatable mount and phase alignment |
| Shaft orientation at address and slow checkpoints | Moderate–high | Six-axis fusion and mount transform |
| Impact candidate timing / strike-vs-dry classification | Moderate | Ground truth, possible microphone cue; ground strike confound |
| Relative face orientation near impact | Moderate–low | No relevant gyro clipping; accurate orientation; shaft torsion caveat |
| Clubhead speed | Moderate–low | Lever arm, translation model, saturation and radar validation |
| Horizontal path / attack angle | Low initially | Accurate 3D velocity and reference frame |
| Absolute 3D head trajectory | Low | External positional constraints and drift control |
| Actual ball flight, spin, carry, strike location | Unsupported by IMU alone | Independent ball/impact observations |

These are engineering judgments, not test results. Do not equate ability to calculate a number with ability to measure it accurately. Prefer repeatable personal metrics over unsupported launch-monitor-like precision.

## 5. Input refinement: mechanical and user inputs

### 5.1 Mounting

- Use one repeatable near-grip shaft location, below the grip, where it does not interfere with hands. Mark longitudinal position and rotational orientation; align a known cradle edge with clubface/leading edge using a jig or fixture.
- Measure actual device + cradle + fasteners mass, sensor-to-head geometry, offset from shaft centerline, and distance from sensor to grip end. Recheck after each redesign. Near-grip placement generally reduces rotational acceleration compared with the head, but does not eliminate saturation or hand translation.
- Check for axial slippage and rotation before/after each trial. Use non-slip liner, rigid retention, and a short secure secondary retention system that cannot interfere with the swing. Do not rely on the two case screws alone as proof of safe retention. Avoid magnets or flexible decorative features that can shift the sensor. Keep the decorative shell separate from the rigid measurement reference when possible.
- Validate slow motions first, then progressively increase speed in a controlled clear area only after mount integrity is established. Stop immediately if the attachment shifts, cracks or loosens. Do not conduct full swings in confined indoor spaces.

### 5.2 Club profile inputs

Store `club_id`, type, handedness, actual sensor-to-head vector in club coordinates (meters), sensor-to-shaft offset, shaft length, shaft/clubface reference orientation, mount alignment version; optional loft/lie and shaft model for later work. Manufacturer listed club length is not identical to the sensor-to-head lever arm. Measure the point on the head whose velocity is being estimated and document its definition. Use driver and 7-iron initially; add wedges and other clubs only after baseline validation.

### 5.3 Per-swing address calibration

1. User selects club and places it at normal address, square to a marked target line if directional metrics are wanted.
2. Capture 1–2 seconds of stationary data; require low gyro RMS and acceleration magnitude close to gravity. Initial candidate thresholds: gyro magnitude <5 deg/s and acceleration magnitude within 0.1 g of 1 g for at least 0.5–1 s. Tune from recordings; reject waggle and unstable address.
3. Estimate stationary gyro bias (only when truly stationary), initial tilt from gravity and heading from physical club alignment/target input. Never assume gravity measures yaw. The target line must be explicitly supplied or assumed square at address.
4. Store calibration quality, timestamp and reference quaternion. Provide a ready beep/display. Recalibrate after a mount shift or club change; use separate profile IDs.

A phone screenshot or target alignment marker is a cheap way to refine the input without adding another club-mounted sensor. For relative-only metrics the address heading can be arbitrary and set to zero; for target-relative claims it cannot.

## 6. Input refinement: acquisition and sensor limits

### 6.1 Proposed starting configuration

- Begin at ±16 g and ±2000 deg/s, both at 400 Hz nominal, then test 200 and 800 Hz. Higher rate is useful only if fresh samples, timestamps and FIFO reads are reliable. Use chip performance/normal filter modes documented by Bosch; record actual bandwidth and group delay.
- Measure at 200/400/800 Hz under display updates, BLE transfer, and microphone recording separately and together. Decouple display/network tasks from acquisition. Avoid per-sample serial printing during live capture.
- Prefer FIFO and sensor timestamps or reliable data-ready timing when supported; extend wraparound and reconstruct sample timestamps correctly. The StickS3 routes IMU interrupt through the power-management circuitry [5]; do not assume a direct MCU interrupt pin. If polling, use monotonic microseconds and detect duplicate/overwritten/missed samples. Host receipt time is not sample time.
- Use an in-memory circular pre-trigger buffer (~1–2 seconds) plus capture through follow-through (~1–2 seconds or until settled). Save a complete swing, including address and post-event rest if present. Keep raw data even if downstream filters change.
- Batch data transfer after each swing initially; use USB for reliable bench logs and BLE later for wireless review. Use versioned packet schema, sequence numbers, checksum/CRC where appropriate, and confirm host receives complete frames. Log gaps rather than interpolate silently.

At 400 Hz, six int16 channels plus an illustrative 8-byte time/sequence field total about 8 kB/s before headers. A six-second capture is roughly 48 kB. This is a planning estimate, not a measured bus throughput. FIFO capacity depends on firmware/configuration; do not assume unlimited buffer or confuse chip FIFO with PSRAM.

### 6.2 Saturation is the major hard limit

BMI270 limits are per axis: ±16 g (approximately ±157 m/s²) and ±2000 deg/s (34.91 rad/s). Vector magnitude can exceed either single-axis value without any one axis clipping. Check raw channel values individually, both positive and negative, including contiguous samples near rail. Start with a near-rail warning at 95–98% of full scale and a separate rail-clipping flag; verify whether filtered output may obscure upstream clipping. Record clip fraction, longest run, axes, phase and event timing for every swing.

Illustration, not a speed prediction: for a rigid club rotating at 34.9 rad/s perpendicular to a 0.9 m sensor-to-head vector, the rotational velocity term alone is ~31.4 m/s. An actual clubhead at 40 m/s does not imply the sensor necessarily exceeds range because translation and geometry contribute; nor does a low measured rate prove it did not clip. At a radius of 0.2 m, centripetal acceleration for that rotation is ~244 m/s² (~25 g), illustrating why some motions can exceed accelerometer limits even near the grip. These are simplified examples with assumed radii, not measured golf swing kinematics.

Do not reconstruct missing peak data as ground truth. Filtering, machine learning and higher sampling cannot restore unobserved information reliably. If clipping is confined to post-impact shock, some pre-impact estimates may remain usable. If it affects downswing orientation or impact velocity, withhold those metrics or mark them low confidence. Test a slower swing first; characterize progressively with driver and iron. Only consider an external higher-range IMU if necessary after this evidence, and keep it outside the baseline scope.

## 7. Input refinement: calibration and signal processing

### 7.1 Sensor calibration

- Collect stationary gyro bias at startup and before swings; record temperature if accessible and stable. Do not zero gyro during motion. Repeat across sessions to assess bias drift.
- Run six-face accelerometer calibration using a rigid fixture: +X/-X, +Y/-Y, +Z/-Z; collect stable means. Estimate offset and scale (or matrix if data support it), retain residuals. A one-pose gravity check alone cannot estimate all axis offsets/scales.
- Use a known-angle fixture and slow rotation to check sign, scale and cross-axis orientation. A calibrated rate table is needed to substantiate high-rate gyro scale accuracy; slow rotation alone is not that validation. Record firmware calibration coefficients separately from raw counts; avoid stacking hidden library and custom corrections.
- Distinguish sensor coordinate frame S, club-fixed frame C, and world/target frame W. Measure a fixed proper rotation R_CS (sensor to club) and enforce orthonormality/determinant +1. Example W: X toward target, Z up, Y = Z × X. Define right-handed golf sign conventions explicitly; test mirrored conventions for left-handed players. Define quaternion storage order and active/passive convention in the schema.

### 7.2 Two signal paths

Keep unmodified raw input. Create separate streams for low-noise motion and impact/transients:

- Motion: calibrated acceleration/angular velocity; low-pass filtering with documented cutoff and order. Sweep 20/40/80 Hz for candidate kinematic features, selecting empirically and accounting for native hardware bandwidth. Offline zero-phase filtering is useful for retrospective analysis, but noncausal and may smear abrupt impact; don't use it as live event timing ground truth.
- Impact: raw or sufficiently high-bandwidth acceleration, jerk, gyro changes and optional audio envelope. Do not apply aggressive smoothing that erases impact timing. Account for differing group delay across channels and clocks. Clipping is flagged before filtering.
- Resample only for models requiring uniform times, use actual sample timestamps, and keep gaps/masks. Anti-alias before downsampling. Never normalize away actual duration or amplitude in the primary archive. Preserve both time-domain and phase-normalized representations.

### 7.3 Orientation estimation

Implement a gyro-propagated quaternion baseline with bias correction and measured dt. Compare with a six-axis complementary/Mahony/Madgwick-style filter or error-state EKF. Accelerometer measures specific force, not gravity alone. During rapid motion reduce/gate accelerometer attitude correction; norm-near-1g is only a heuristic and can fail under dynamic acceleration. Use stronger tilt correction during verified stationary periods. Six-axis fusion cannot observe absolute heading; yaw drift and clipping must be surfaced. Do not force end orientation equal to address.

For gyro in rad/s and q mapping sensor vectors to W, a common convention is `q_dot = 0.5 * q ⊗ [0, omega_S]` for body rates, followed by quaternion normalization; verify library convention with synthetic rotations. Transform calibrated specific force to W and add gravity vector: `a_W = R_WS @ f_S + g_W`, where `g_W = [0,0,-9.80665]`. Validate static sign so stationary reconstructed acceleration is near zero. Don't double-remove gravity if API already returns linear acceleration.

## 8. Swing segmentation and event refinement

Start with transparent state machine before ML:

```text
IDLE -> ADDRESS_STABLE -> READY -> TAKEAWAY -> BACKSWING
     -> TOP/TRANSITION -> DOWNSWING -> IMPACT_CANDIDATE
     -> FOLLOW_THROUGH -> SETTLED -> SAVE / REVIEW
```

Maintain an explicit invalid/aborted state for waggles, club repositioning, gaps, clipping and missing transitions. Use hysteresis, duration constraints, and per-club tuning; no single gyro axis universally identifies the top. Detect reversal of projected motion or orientation trajectory, not merely a low gyro magnitude. Compare acceleration jerk and angular-rate changes near expected impact. Ball impact, mat/ground strike and abrupt dry swing can be confounded. Use separate labels `ball_strike_confirmed`, `ground_contact`, `dry_swing`, `impact_candidate`, `unknown`, rather than inferring a hit from a peak alone. For dry swings, define a reproducible virtual impact using address-plane crossing or video labeling, not pretend a true impact occurred.

Define `T_back = t_top - t_takeaway`, `T_down = t_impact_or_virtual - t_top`, `tempo = T_back / T_down`. Always report whether true or virtual impact was used. Record each timing estimate, algorithm version and confidence. Keep event labels editable by user/video reviewer; revised labels must not overwrite raw input.

### Optional microphone refinement (same S3 hardware)

Use onboard microphone or phone audio as a parallel impact cue, e.g. 16 kHz recording/envelope if supported by the actual firmware. Measure audio buffer latency and shared-clock offset. Compare short-duration acoustic impulses with inertial candidate times, and label ball vs mat/ground vs neighboring golfers. Wind, indoor echo, handling noise and automatic gain can produce false triggers. Check audio+IMU CPU/power effects. Record only short local event windows with user's permission, not ambient conversations; discard raw audio if a timestamp/envelope is sufficient. This is proposed, not a verified Sony feature or S3 impact detector.

## 9. Mapping motion to Sony-like metrics

### 9.1 Rigid-body model (research baseline)

For known fixed lever arm r_SH from sensor origin to head reference point, transformed into W:

```
r_W = R_WC @ r_SH_C
v_H_W = v_S_W + omega_W × r_W
speed_H = norm(v_H_W)
a_H_W = a_S_W + alpha_W × r_W + omega_W × (omega_W × r_W)
```

This is rigid-body kinematics; actual shaft bending/torsion violates the rigid assumption. The sensor origin translates as hands move. The rotational term alone is not the full clubhead velocity; multiplying total angular speed by club length also ignores axis direction. If estimating sensor translation by integrating gravity-compensated acceleration, initialize velocity to zero only at confirmed stationary address, integrate using real dt, and investigate endpoint/zero-velocity constraints only when genuinely stationary. Do not force head position to initial position. Position errors compound rapidly. Propagate quality flags and compare velocity models against external reference.

Start with relative angular speed and `norm(omega × r)` as an explicitly named rotational speed proxy. Only label a model clubhead speed after calibration/validation, and report estimated units and expected error. Do not extrapolate to unseen clubs/speeds without evidence.

### 9.2 Directional estimates

For target-aligned W as above, head velocity components (vx, vy, vz): horizontal heading `atan2(vy, vx)` and attack angle `atan2(vz, hypot(vx,vy))`. With Y pointing golfer's left when looking downrange under the example right-handed world axes, negate horizontal heading to get Sony's positive-right convention. Verify signs with fixture motions and explicitly implement handedness conventions. Face direction: transform a calibrated clubface normal, project onto horizontal, compute signed heading relative to initial face or target as specified. Loft makes the full normal different from shaft direction; test geometry. Do not compute an absolute face-to-path from a relative face angle and an absolute path unless references are reconciled.

A face-to-path proxy can be useful for investigating hooks only if both direction estimates are valid and share a common frame. Actual shot curvature also depends on impact location, spin and club/ball dynamics. Log observed flight as a separate user/radar/launch-monitor input. Never claim a hook diagnosis from a shaft rotation peak alone.

### 9.3 Visualization tiers

1. Phase timeline, duration, gyro/accel profiles and clip warnings.
2. Orientation-only club model anchored at a fixed reference, explicitly labeled illustrative (not a position trace).
3. Relative arc/trajectory from rigid-body model plus estimated translation; visualize uncertainty and compare camera data.
4. Validated 3D head path only when independently supported. A smooth animation is not evidence of spatial accuracy.

## 10. Personal learning and input enrichment

Build a per-club, per-user dataset: raw channels + quality flags + events + club geometry + observed result (straight/left/right, contact feel, ball/ground/dry, optional video and radar). Separate subjective result from measured features. Personalize toward repeatability and good contact, not fastest swing or a universal 3:1 tempo.

Start with robust descriptive features: phase durations, peak pre-impact angular rates by axis, RMS/angular excursion, transition slope, relative orientation at checkpoints, clip indicators, and phase-normalized shape. Compare median and IQR to the user's own confirmed good shots. Dynamic time warping or phase resampling can compare pattern similarity while retaining tempo separately. For small datasets use interpretable thresholds, regularized regression or nearest-neighbor models before neural nets. Patent-inspired images/spectrograms or 1D CNNs are optional experiments only after sufficient labels; compare against simpler methods. Do not infer body posture faults (e.g. early extension) from a single club IMU without validating against video or coach labels.

### Optional external inputs, ranked by value

| Input | Benefit | Cost/constraint |
|---|---|---|
| Physical alignment marker and measured club geometry | Reduces coordinate/reference errors | Near-zero cost, baseline requirement |
| User tap/label after each swing | Distinguishes observed results and dry/ball/ground | Small interaction cost |
| Phone slow-motion video | Event labels, target alignment, approximate motion checks | Existing phone if supported; 2D projection limits |
| Onboard or phone audio | Independent impact timing cue | Low cost; synchronize and validate |
| Borrowed Yupiteru/PRGR speed radar | Personal speed calibration and trend validation | Measures speed; not face/path/attack reference |
| TrackMan or comparable validated club-data launch monitor | Direction/speed reference and held-out tests | Use a range/fitting session if available |
| Calibrated multi-view video or motion capture | 3D pose/position constraints | Optional advanced experiment |

Phone video at 120/240 fps, if available, gives nominal frame intervals of 8.3/4.2 ms; actual exposure, timestamps, rolling shutter and synchronization affect accuracy. Start with clearly visible club and ball/mat, fixed tripod, calibration scale, target markers and a visible/audio sync event. Match using a common event; do not assume phone and ESP32 timestamps have the same epoch or drift. A single uncalibrated camera does not provide full 3D truth. Camera–IMU fusion is promising research [12], but optional; the primary deliverable remains useful with one S3.

## 11. Data architecture and implementation contract

```text
BMI270 raw samples + clock -> immutable session capture
    -> calibration + axis transform + quality masks
    -> motion branch / impact branch (+ optional audio/video)
    -> phase events and orientation
    -> validated metric estimators and comparison
    -> local journal / phone visualization / export
```

Firmware should prioritize reliable capture, minimal event triggering and upload. Host Python (existing `uv` environment if applicable) can replay and iterate offline. Port proven lightweight algorithms back to ESP32 only when needed. No cloud dependency. Store raw counts and metadata separately from derived values; every derived output is reproducible by algorithm version and parameters.

Proposed raw CSV fields (adapt to existing schema without breaking it):

```csv
session_id,swing_id,seq,t_sensor_us,t_host_us,ax_raw,ay_raw,az_raw,gx_raw,gy_raw,gz_raw,flags
```

Metadata JSON (example, not a recorded trial):

```json
{
  "schema_version": 1,
  "hardware": "StickS3/BMI270",
  "firmware_commit": null,
  "club_id": "7i",
  "handedness": null,
  "mount_id": "prototype_v1",
  "r_sensor_head_club_m": null,
  "R_club_sensor": null,
  "acc_range_g": 16,
  "gyro_range_dps": 2000,
  "requested_odr_hz": 400,
  "measured_odr_hz": null,
  "actual_register_config": null,
  "calibration_id": null,
  "reference_frame": "address-relative",
  "target_alignment_confirmed": false,
  "ground_truth": null
}
```

Derived records must include `event_times_us`, `event_type`, `quality_flags`, `algorithm_version` and metrics with unit, validity, method and optional empirical uncertainty. Example `{"clubhead_speed_mps": {"value": null, "valid": false, "method": "rigid_body_v0", "reason": "gyro_clipping_downswing"}}`. Do not use zero for missing, nor invent a confidence probability. Keep flags scoped to relevant phase and metric. Preserve raw data on failed analyses.

## 12. Experiment plan and decision gates

All thresholds below are **proposed acceptance targets for personal use**, not demonstrated performance or Sony specifications. Adjust only with documented evidence. Report achieved performance, including unsuccessful trials.

| Gate | Trial | Candidate criterion / deliverable |
|---|---|---|
| A: acquisition | Stationary 30 s and slow manual rotations at 200/400/800 Hz | Correct range/ODR readback; measured fresh rate, jitter, gaps; <1% sample loss as initial target |
| B: calibration | Six-face pose and repeat remounts; known rotations | Residual errors, signs, alignment offsets; repeatable address orientation (e.g. within 2° on fixture) |
| C: events | 10 each slow swings, dry swings, waggles, controlled strikes when mount safe | Annotated video/audio, counts, confusion matrix; aim ≥90% valid-swing detection and low false starts; target median timing error ≤20 ms for labeled events |
| D: dynamic range | Progressively faster safe swings, 7i and driver | Clip axes/phase, near-rail rate and affected metric; no unsupported full-swing outputs if important data missing |
| E: tempo/repeatability | 20–30 swings per initial club across sessions | Timing MAE, bias, within-user distributions, compare video; aim tempo absolute error ≤0.2 on held-out swings if supported |
| F: speed model | Paired radar swings, varying speeds/clubs; 20–30 per club as pilot | Bias, MAE, RMSE, scatter, error vs speed and clip rate; illustrative held-out target ≤3 m/s MAE, not guaranteed |
| G: directional metrics | Paired club-data launch monitor, defined common frames | Bias/MAE for path/face/attack; only expose if errors small enough for coaching decision, e.g. target ≤3° MAE, otherwise experimental/unavailable |
| H: field use | Wireless capture, multiple mounts and sessions | Runtime, lost frames, successful capture rate, interaction burden, mechanical inspection |

Use all attempted swings in accounting, including misses and rejected/clipped trials. Report coverage of valid outputs separately from error on valid subset. Split training and test by session/remount (and club if claiming cross-club generalization), not random adjacent samples from the same swing. Keep video label disagreements and radar error in mind. Use paired agreement, not correlation alone; report bias and limits of agreement where sample size supports it. A small personal pilot does not establish population validity. Independent literature [10–11] documents challenges with near-grip tracking and commercial IMU estimates; do not transfer their error numbers directly to the S3.

Ablation studies: compare (1) raw/default settings, (2) maximum range + verified capture, (3) bias/axis/mount calibration, (4) per-swing address + adaptive fusion, (5) refined event/audio alignment, (6) club geometry + optional radar calibration. Use identical replay files when comparing software changes, and paired comparable physical trials for hardware settings. Record each gain or regression in timing, clipping, accuracy, coverage and battery/latency. This isolates which input refinements actually improve the result.

## 13. Agent deliverables and priority order

First inspect existing code; do not create a competing application or rewrite mount files automatically. Return a feasibility matrix comparing existing implemented functionality with target outputs, and cite exact source/firmware files. Identify missing real-world measurements. Implement in small reversible changes with test fixtures.

1. **P0 capture:** known ranges, stable timestamps, raw export, loss and clipping diagnostics; static tests and real log summary.
2. **P1 core personal feedback:** address calibration, event segmentation, tempo, angular-rate profile, dry vs confirmed strike tags, personal comparison and local storage.
3. **P2 refined input:** calibrated axes/lever arm, quaternion fusion, optional onboard audio, phone video synchronization; compare ablations.
4. **P3 speed:** rotational proxy plus candidate translation/calibration models, external reference and held-out results. Mark unsupported values unavailable.
5. **P4 direction/trajectory:** only after relevant data quality gates pass; compare with independent directional reference. Add optional visualization, explicit uncertainty and fallback mode.
6. **P5 learning:** small interpretable personal model with labels, held-out evaluation and clear limitations. No generic fault predictions unsupported by data.

Suggested additions (adapt to existing repo): `docs/benchmark.md`, `docs/calibration.md`, `firmware/imu_capture.*`, `analysis/replay.py`, `analysis/events.py`, `analysis/orientation.py`, `analysis/metrics.py`, `tests/fixtures/`, `data/` (private, gitignored), `reports/validation.md`. Synthetic fixtures must be labeled as synthetic and never counted as physical validation. Maintain existing application compatibility and rollback path.

**Immediate next action for agent:** inspect current S3 firmware, configure/read back the highest IMU ranges and measured sample timing, then collect actual raw data from stationary, slow and progressively faster safe swings. Show per-axis plots, saturation by phase and sample timing. Only then decide whether accurate clubhead speed and face/path estimates are realistic. Do not purchase other hardware or replace the S3 by default.

### Stop conditions

- Unsafe or shifting mount: no full-speed test.
- Unresolved timing/units/axis mapping: no derived motion claims.
- Repeated clipping in needed phase: withhold impacted quantities; refine configuration or scope before proposing hardware.
- No independent reference: label inferred quantities as experimental, not verified.
- Improvement not measurable on held-out data: retain simpler method rather than adding complexity.

## 14. References

Primary product documentation and publicly accessible research checked 2026-11-30. This is an independent implementation plan; no Sony internal code, teardown, S3 swing dataset or empirical test results were available.

1. Sony Network Communications, Smart Golf Lesson data guide (face/path/attack/speed/tempo/3D definitions): https://ict.sonynetwork.co.jp/sports/golf/data/beginner/index.html
2. Sony Group, 2018-01-11 announcement: https://www.sony.com/ja/SonyInfo/News/Press/201801/18-001/
3. Sony, sensor manual v2.0 (alignment and stationary initialization): https://ict.sonynetwork.co.jp/sports/golf/support/pdf/SmartGolfSensor_manual_ver2.0.pdf ; product page: https://pur.store.sony.jp/smartsports/products/golf/SSE-GL1_product/
4. Sony patent US20210383101A1, Transforming sports implement motion sensor data to two-dimensional image for analysis: https://patents.google.com/patent/US20210383101A1/en ; granted US11721027.
5. M5Stack StickS3 official hardware documentation, pin map and software setup: https://docs.m5stack.com/en/core/StickS3
6. Bosch Sensortec BMI270 product specifications: https://www.bosch-sensortec.com/en/products/motion-sensors/imus/bmi270
7. Bosch BMI270 datasheet (registers, ranges, filter delays, FIFO, sensor time): https://www.bosch-sensortec.com/media/boschsensortec/downloads/datasheets/bst-bmi270-ds000.pdf
8. Bosch official BMI270 SensorAPI and FIFO examples: https://github.com/boschsensortec/BMI270_SensorAPI
9. M5Unified: https://github.com/m5stack/M5Unified ; basic IMU example: https://github.com/m5stack/M5Unified/blob/master/examples/Basic/Imu/Imu.ino ; StickS3 power-management example: https://docs.m5stack.com/en/arduino/m5sticks3/m5pm1
10. Comparison of Optical and Inertial Tracking of Full Golf Swings, Procedia Engineering (2012): https://www.sciencedirect.com/science/article/pii/S187770581201692X
11. Validation of an Inertial Sensor System for Swing Analysis in Golf (2018), Zepp Golf 2 vs TrackMan: https://doi.org/10.3390/proceedings2060246
12. Golf Swing and Human Motion Estimation Using an RGB-D Camera and a Club-Mounted IMU, IEEE (2026), abstract: https://ieeexplore.ieee.org/abstract/document/11668999
13. Wireless MEMS inertial sensor system for golf swing dynamics, Sensors and Actuators A (2008): https://www.sciencedirect.com/science/article/pii/S092442470700667X

**Conclusion:** Sony establishes a useful feature benchmark, not hardware equivalence. The existing S3 should be sufficient to investigate swing timing, tempo, event profiles and relative repeatability; impact speed, face angle, path and full trajectory remain conditional. Better calibration, input geometry, data acquisition and reference measurements are the route to discovering the actual ceiling of the hardware.

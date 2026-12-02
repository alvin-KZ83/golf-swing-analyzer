# Sources

How each source is used in the design is marked: **[P]** primary (manufacturer
datasheet or peer-reviewed / measured data), **[S]** secondary (industry data or
expert statements reported by a publication), **[A]** an assumption we made
that still has to be checked against real hardware.

| ID | Source | Used for |
|----|--------|----------|
| S1 | M5Stack, *StickS3 (K150) documentation* — https://docs.m5stack.com/en/core/StickS3 | [P] SoC, IMU part and pins, battery, PMIC, size, weight, temperature range, current table |
| S2 | Zephyr Project, *M5Stack StickS3 board page* — https://docs.zephyrproject.org/latest/boards/m5stack/m5stack_sticks3/doc/index.html | [P] cross-check (BLE 5.0 on the SoC, BMI270 on I2C) |
| S3 | Bosch Sensortec, *BMI270 datasheet*, BST-BMI270-DS000-07, rev 1.5 (Mar 2023) — https://cdn.sparkfun.com/assets/5/c/0/0/d/bst-bmi270-ds000.pdf | [P] Ranges, noise, offsets, sensitivity error, ODR and bandwidth, FIFO, I2C speed (Tables 2, 3, 20; §4.7) |
| S4 | Grober & Cholewicki, *Towards a Biomechanical Understanding of Tempo in the Golf Swing*, arXiv:physics/0611291 — https://arxiv.org/abs/physics/0611291 | [P] Tour pros: backswing ≈ 0.7–0.8 s, downswing ≈ 0.27 s (24/8 video frames at 30 fps); tempo ratio ≈ 3, range 21/7 to 30/10; amateurs ≈ 3 on average but much wider spread; shaft-mounted accelerometers at ≈ 250 Hz |
| S5 | Neal et al., *Body Segment Sequencing and Timing in Golf*, Annual Review of Golf Coaching 2007 — https://people.stfx.ca/smackenz/Courses/DirectedStudy/Articles/Neal%202007%20Body%20Segment%20Sequencing%20and%20Timing%20in%20Golf.pdf | [P] Elite amateurs, driver: peak segment speeds (pelvis ≈ 488, torso ≈ 671, arm ≈ 819, hand ≈ 945 °/s; filtered 30 Hz data, so these are lower bounds). Peak hand axial (forearm-roll) speed occurs < 2 ms before impact; peak wrist uncocking ≈ 100 ms before impact |
| S6 | TrackMan, *What is club speed* — https://www.trackman.com/blog/what-is-club-speed (and GOLF.com, *How fast you should swing driver based on handicap* — https://golf.com/instruction/how-fast-swing-driver-based-handicap/) | [S] Male amateur driver speed: scratch 110, 5 hcp 101, 10 hcp 95, 14.5 hcp 94 mph. Female: scratch 90, 15 hcp 79 mph |
| S7 | Golf Monthly (TrackMan 2023 data) — https://golfmonthly.com/features/the-game/how-far-lpga-tour-players-hit-every-club-in-the-bag ; https://www.golfmonthly.com/features/how-far-does-the-average-pga-tour-player-hit-his-7-iron | [S] PGA Tour driver ≈ 113–115 mph, LPGA ≈ 94–96 mph, PGA Tour 7-iron ≈ 92 mph, pitching wedge ≈ 84 mph |
| S8 | GolfWRX, *Hit it like a girl for more distance* — https://golfwrx.com/326700/hit-it-like-a-girl-for-more-distance/ | [S] Fewer than 2 % of amateurs reach ≥ 113 mph; more than 50 % of male golfers are at 87–103 mph |
| S9 | GOLF.com / Prof. Sasho Mackenzie, *What is rate of closure* — https://golf.com/instruction/what-is-rate-of-closure-golf-swing-sasho-mackenzie/ | [S] Clubface closure rate near impact 1800–3600 °/s for golfers of any level; shaft twist (roll) on the PGA Tour 650–2500 °/s |
| S10 | GOLF.com, *10 data revelations from Ping's hi-tech swing program* — https://golf.com/instruction/10-data-revelations-ping-hi-tech-swing-program/ | [S] Tour closure rates 2207–3337 °/s (Ping ENSO) |
| S11 | TrackMan, *Parameters — Tempo (Putting)* — https://support.trackmangolf.com/hc/en-us/articles/39762233521691-Parameters-Tempo-Putting | [S] Tour putting tempo (backstroke ÷ forward stroke) 1.9–2.1 |
| S12 | STMicroelectronics, *LSM6DSV320X* product page and datasheet DS14623 — https://www.st.com/en/mems-and-sensors/lsm6dsv320x.html | [P] Part 3 candidate: gyro up to ±4000 dps, low-g accel ±2–16 g, high-g accel ±32–320 g |
| S13 | R&A / USGA *Equipment Rules* — https://www.randa.org/en/rog/2023/rules/equipment-rules | [P] Ball mass ≤ 45.93 g; driver face COR ≤ 0.830; max club length 48 in |
| S14 | Cochran & Stobbs, *The Search for the Perfect Swing* (1968) — book, not checked online | [A] Impact lasts ≈ 0.45 ms; the double-pendulum swing model |
| S15 | M5Stack, *StickS3 (K150)* model-size drawing (K150-sticks3.pdf) and IMU axis diagram (IMU-StickS3.jpg), linked from https://docs.m5stack.com/en/core/StickS3 (files on m5stack-doc.oss-cn-shenzhen.aliyuncs.com/1207/), read 2026-12-02 | [P] Case 48 × 24 × 14 mm + 1 mm front key, R3 corners; positions of the screen, KEY1, KEY2, power key, USB-C, HY2.0, Hat2 header, back magnet and M2 holes; IMU axes X along the long axis toward the USB end, Z out of the screen (doc 07 §2) |

Typical club dimensions (driver 45.5 in, 7-iron 37 in, wedge 35.5 in, putter
34 in) and grip/hand positions are **[A]**. The firmware takes them from a
per-club profile, so the user can enter their own clubs.

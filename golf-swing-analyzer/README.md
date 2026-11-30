# Golf Swing Motion Analyzer

Helps beginners build muscle memory by measuring every swing (tempo, club
speed, clubface rotation) with a sensor clamped on the club just below the grip,
and showing current and past swings on the sensor's screen and in a web app.

| Folder | Contents |
|--------|----------|
| `docs/01_design_requirements.md` | Part 1: design and hardware/software requirements (current: **v0.3**, M5StickS3, shaft clamp below the grip) |
| `docs/02_iteration_log.md` | What each design → simulate → improve iteration found and changed (all parts) |
| `docs/03_interfaces.md` | Bluetooth protocol between the sensor and the web app |
| `docs/04_presentation_design.md` | Part 2: how the data is shown (zones, one cue per swing, feedback modes, screens), **v0.3** |
| `docs/05_product_design.md` | Part 3: the product (own electronics, case, clamp for every club), **v0.4** |
| `docs/sources.md` | Verified sources for Part 1 specifications and reference values |
| `sim/` | Virtual test environment: swing physics, sensor models, reference analysis, the learner-population and product studies, the parametric product model, tests |
| `sim/results/` | Part 1 campaign (`summary.md`, `runs.csv`, `figures/`) and the shaft-clamp study |
| `sim/out/` | Generated: product CAD (`cad/`: STL, drawings, mass properties), product study, feedback study |
| `hw/` | Part 3 electronics as code: parts and nets (`design.py`), design-rule check + BOM + netlist + schematic sheets (`check.py` → `hw/out/`), KiCad schematic (`kicad_export.py` → `hw/kicad/`) |
| `firmware/` | Firmware for the StickS3 (env `sticks3`) and the product board (env `p3`). PlatformIO, Arduino, NimBLE. Both compile; verified on the PC; not yet run on hardware |
| `web/` | Web Bluetooth app for Chrome on Android, with a demo mode; `web/dev/` holds the browser test pages and the device-screen mock |
| `STATUS.md` | Where the work stands and what comes next |

Project parts:
1. **Data collection.** What the device can measure and how accurately; record →
   transfer → web view. (v0.3)
2. **Intuitive presentation of the data.** (v0.3)
3. **Full product:** own electronics (ESP32-S3 module, LSM6DSV320X IMU), custom case,
   one clamp for every club. Camera dropped for now. (v0.4: real parts, checked netlist,
   KiCad schematic, product firmware; validated in simulation; no PCB or hardware yet)

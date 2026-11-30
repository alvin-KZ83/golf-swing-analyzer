# Part 3 — The product: clip-on unit, case and clamp

| | |
|---|---|
| Version | **v0.6 (in progress)**: the v0.3 clamp mechanism turned out not to be buildable when detailed. A step-less buckle is sized. Friction on the shaft (capstan) raises the tension needed to 154 N at the lever end and puts the springs at the lever end. The hidden torsion bar chosen on 2026-11-30 cannot be built. The side module, detailed the same day, does not close either: the strap's real path into it leaves no spring set that fits, and its own ~13 g raise the clamp load by about 65 % (unit ~36 g). **The clamp concept is open again** (§4.4, R-P13). Case snap fits are detailed and checked in CAD (§4.5). **v0.5**: KiCad 10 installed. Its ERC passes and its own netlist matches the design. The ESP32-S3 module now uses its real pads. The display pinout and backlight come from the panel's datasheet: the pin order was wrong and R11 was too small. The IMU's datasheet confirms its pins and fixed two wake-on-motion bugs (§3, §8). v0.4: product-board firmware and a generated KiCad schematic. v0.3: real parts, netlist with a design-rule check |
| Date | 2026-11-29 |
| Builds on | Part 1 design v0.3 (`01_design_requirements.md`), Part 2 v0.3 (`04_presentation_design.md`), protocol (`03_interfaces.md`) |
| User decisions | Shaft clamp directly below the grip (commercial). Part 2 kept as it is. **Camera dropped for now; keep Part 3 simple** (2026-11-28) |

## 1. Scope
**In:**
- one clip-on unit with its own electronics, replacing the M5StickS3;
- a custom case;
- one clamp that fits every club from driver to putter.

The screen (Part 2 §5.1), the phone app and the BLE protocol stay as they are.

**Out (for now):**
- the ball-facing camera;
- a charging dock;
- packaging and retail.

## 2. The concept in one picture
![Clip unit on a 14.5 mm shaft](../sim/out/cad/iso.png)
![Section at the clamp](../sim/out/cad/section.png)

* **Unit:** 52 × 25 mm, 13.7 mm tall. The screen top sits 17 mm above the shaft surface, and the unit weighs **22.7 g** (estimated). For comparison, the SkyPro clip-on sensor is 23.5 g and 46 × 18 mm [P3-1].
* **Clamp:**
  * a V-groove foot lined with TPU sits on the shaft, so hard plastic never touches it;
  * a lined stainless **ladder band** wraps under the shaft;
  * an **over-centre lever** pulls the band through a spring, so the clamping force is set by the spring, not by the user.
* **Use:**
  1. Put the unit on the shaft right below the grip, screen facing you.
  2. Hook the band hole that just reaches, then flip the lever.
  3. The first time on each club, do the 2-pose mount calibration (Part 1 SR-9). Any roll angle of the unit around the shaft works.

## 3. Electronics
Schematic sheets, BOM and netlist are generated from `hw/design.py` by `hw/check.py`:
- `hw/out/sch_power.png`, `sch_mcu.png`, `sch_display.png`;
- `bom.csv`, `netlist.csv`, `check_report.md`.

The sheets are net-label schematics: pins with the same net name are connected. They
are the source for drawing the KiCad schematic.

### 3.1 Parts
| Ref | Function | Part | Key data | Source |
|-----|----------|------|----------|--------|
| U1 | MCU + BLE | Espressif **ESP32-S3-MINI-1-N4R2** | 4 MB flash, 2 MB PSRAM, 15.4 × 20.5 × 2.4 mm, PCB antenna, pre-certified | [P3-5] |
| U2 | IMU | ST **LSM6DSV320X** (LGA-14L 2.5 × 3 × 0.83 mm) | Gyro ±4000 dps (140 mdps/LSB). Low-g accel ±2…16 g, high-g ±32…320 g. Low-g, gyro and high-g all run at 1.92 / 3.84 / 7.68 kHz. `WHO_AM_I` 0x0F = 0x73. FIFO rows of 7 bytes (tag + 6 data). VDD 1.71–3.6 V, VDDIO 1.08–3.6 V (absolute max 4.8 V). Current: 0.67 mA gyro + low-g, +0.225 mA high-g. SPI ≤ 10 MHz | [P3-17] datasheet Tables 2, 4, 6, 9; [P3-8], [P3-9]; register facts in `firmware/src/lsm6dsv320x_regs.h` |
| J2 | Display | EastRising **ER-TFT1.14-2** (1.14" IPS, 135 × 240, ST7789V, 4-wire SPI) | Outline 17.6 × 31.0 × 1.6 mm. 8-pin 0.5 mm FPC for a **top-contact** ZIF connector. Pins: 1 LEDA, 2 GND, 3 RESET, 4 RS (D/C), 5 SDA, 6 SCL, 7 VDD, 8 CS; the LED cathode is tied to GND inside the panel. VDD 2.5–3.3 V, 8 mA typical / 10 mA max; sleep 15 µA. Backlight: 1 LED, Vf 2.9–3.1 V, **15 mA typical / 20 mA max** | [P3-10] datasheet §2, §4 |
| BT1 | Battery | **502030** LiPo with protection board, e.g. Jauch LP502030JH+PCM | 5.0 × 20 × 30 mm, **250 mAh** (min), 3.5–5 g by maker | [P3-14] |
| U4 | Charger | Microchip **MCP73831T-2ACI/OT** | 4.20 V. Charge current = 1000 V / R_PROG, so R4 = 4.7 kΩ gives **213 mA** (0.85 C, ~1.5 h) | [P3-12] |
| Q1, D1 | Load sharing | P-MOSFET DMG2305UX + 1 A low-leakage Schottky (Microchip AN1149) | With USB connected the unit runs from USB and the battery only charges. Without USB, Q1 connects the battery | [P3-13] |
| U3 | 3.3 V | Richtek **RT9080-33GJ5** (LCSC C841192) | 600 mA, Iq 2 µA, input 1.2–5.5 V, dropout 360 mV at 600 mA | [P3-11] |
| J1, U5 | USB | HRO **TYPE-C-31-M-12** (LCSC C165948) + USBLC6-2SC6 ESD | 16-pin USB 2.0; 5.1 kΩ Rd on CC1/CC2 so C-to-C chargers supply 5 V | [P3-15] |
| Q2, R11 | Backlight switch | DMG2305UX, high side, + R11 = **24 Ω** | The GPIO only drives the gate (§3.3). R11 sets the LED current: 12.4 mA typical, ≤ 19.5 mA worst case (E13) | [P3-10] §4.4 |
| D2, R10 | Charge status | BAT54 + 10 kΩ pull-up | Keeps the charger's 5 V status output away from the GPIO (§3.3) | — |
| SW1, SW2 | Keys | SMD tact switches: top (KEY1), side (KEY2) | Part 2 key map | [A] |

The full list is in `hw/out/bom.csv`. Parts marked [A] there are
placeholders to choose at layout.

### 3.2 Pin map (ESP32-S3)
| Signal | GPIO | Signal | GPIO |
|--------|------|--------|------|
| IMU SCK / MOSI / MISO / CS | 12 / 11 / 13 / 10 | Display SCK / MOSI / CS | 17 / 18 / 8 |
| IMU INT1 (FIFO) / INT2 (wake-on-motion) | 14 / 21 | Display DC / RST / backlight gate | 9 / 15 / 16 |
| KEY1 / KEY2 | 1 / 2 | Battery ADC (1 MΩ / 1 MΩ divider) | 4 (ADC1) |
| Charge status (via D2) / USB present (100 k / 100 k) | 5 / 6 | USB D− / D+ (flashing, logs) | 19 / 20 |
| Strapping pin GPIO0 | test pad (BOOT) | GPIO 3, 45, 46 | unused |

* The IMU and the display have separate SPI buses, so 64 kB screen updates never block the 1.92 kHz FIFO reads.
* The IMU sits with its axes matching the StickS3's: Y along the shaft toward the grip, Z out of the screen. The simulator, calibration and analysis conventions therefore carry over.
* There is no power switch: "off" is deep sleep. KEY1 or the IMU's wake-on-motion (INT2) wakes the unit; both are RTC GPIOs.

### 3.3 Design-rule check (`hw/check.py`)
| Check | Result |
|-------|--------|
| E1 connectivity | 35 nets, every used pin connected, NC pins open |
| E2 drivers | one source per net (VBAT: charger + cell, by design) |
| E3 supply ranges | every supply input inside its operating rating (charger VDD 4.75–5.25 V, LDO input ≤ 5.0 V). **One written waiver:** the display's VDD is rated 3.3 V max for operation, and the 3V3 rail can reach 3.37 V (+2 %). The absolute maximum is 4.6 V, and ST7789 panels commonly run from 3.3 V rails. To be measured on the first board (R-P11) |
| E4 voltage limits | **found:** the charger's STAT pin rises to VBUS (5.25 V) when charging ends, but GPIO5 is rated 3.6 V. **Fixed** with D2 + R10 |
| E5 drive current | **found:** the backlight LED (then assumed to be 30 mA) exceeds a GPIO's 20 mA. **Fixed** with the Q2 switch + R11 |
| E6 decoupling | every IC supply net has capacitors (3V3: 10 µF + 4 × 100 nF/1 µF; VBUS, VBAT 4.7 µF; VSYS 1 µF) |
| E7 ESP32-S3 pin rules | no strapping pins for signals; USB on 19/20; battery on ADC1; wake sources on RTC GPIOs |
| E8 USB-C sink | 5.1 kΩ on CC1 and CC2 |
| E9 reset | 10 kΩ + 1 µF on EN |
| E10 charger | 213 mA = 0.85 C; 253 mA from USB with the unit running (port 500 mA) |
| E11 power path | USB + battery: runs from USB (4.65 V), battery isolated. Battery only: Q1 on. 3V3 stays ≥ 3.0 V at 500 mA peaks down to a battery voltage of 3.35 V, so the firmware cut-off is **3.40 V** |
| E12 standby | 37.6 µA → ~235 days on a full cell (self-discharge dominates). From the datasheets: display sleep 15 µA (10 µA had been assumed). IMU wake-on-motion in low-power mode 1 at 15 Hz: 7.5 µA, interpolated between the datasheet's 1.875 Hz and 60 Hz figures (5 µA had been assumed) |
| E13 backlight LED | R11 24 Ω (+ Q2): 12.4 mA typical. Over the rail (3.23–3.37 V) and the Vf spread (2.9–3.1 V): 5.4–19.5 mA, within the LED's 20 mA max. **found:** v0.3's 10 Ω would have driven the LED at up to 46 mA |

E4 and E5 were real bugs in the v0.2 pin map, and E13 is a real bug in v0.3. Tests in
`sim/tests/test_hw.py` keep the checker able to catch them. With the datasheet LED
(15 mA typical), a GPIO could nominally drive the backlight, so E5 no longer fires
for v0.2. Its GPIO-driven backlight is still caught, because nothing would limit the
current (E13).

### 3.4 KiCad schematic (`hw/kicad_export.py` → `hw/kicad/`)
* **Files:**
  * `golfsense.kicad_sch` + `.kicad_pro`: written in KiCad 7 format; KiCad 10 opens it.
  * `golfsense.kicad_sym` + `sym-lib-table`: the same symbols as a project library.
  * `golfsense_preview.png`: a render of the file.
  * `footprints.csv`: the footprints chosen per part.
* **Contents:** one A2 sheet in three areas, with 39 parts and 3 power flags.
  * Every pin ends in a net label.
  * Unused pins carry no-connect flags: 5 on the parts, plus 19 unused module IOs.
  * PWR_FLAGs on GND, VSYS and VBUS, so KiCad's ERC knows those nets are driven.
  * Footprints come from KiCad's libraries; for example, the USB-C uses `USB_C_Receptacle_HRO_TYPE-C-31-M-12`.
* **Checked, every run of `hw/kicad_export.py`:**
  * re-reading the written file: connectivity rebuilt from label and pin positions matches `design.py` exactly (34 nets); every pin is labelled or flagged; no symbol, including its labels, overlaps another or leaves the frame;
  * **KiCad 10's own ERC** (`kicad-cli`, all severities): **0 violations**. This includes that every footprint exists in KiCad's libraries;
  * **KiCad's own netlist export** matches `design.py` net for net and pin for pin (34 nets);
  * the module pad table matches KiCad's `RF_Module:ESP32-S3-MINI-1` symbol (65 pads).

  The KiCad checks are skipped, with a message, on a PC without KiCad.
* **What KiCad's first ERC found in v0.4, now fixed:**
  * KiCad could not open the file at all: its parser needs an angle in every `(at x y angle)`.
  * Four power-output pins were joined: the USB-C VBUS pads with each other, and the battery with the charger output. Connector pads and the cell are now passive, with a PWR_FLAG on VBUS (the KiCad convention).
  * The project symbol library was not registered.
  * `RF_Module:ESP32-S3-MINI-1` is not a KiCad footprint. The S2-MINI-1 and S3-MINI-1 share one land pattern, and KiCad's own S3 symbol uses `RF_Module:ESP32-S2-MINI-1`.
* **Pin numbers:**
  * Pad numbers for the SOT parts, MOSFETs, diodes, passives, keys and battery.
  * The USB-C is split into its 16 pads (A1…B12, shield).
  * **The ESP32-S3 module uses its 65 pads** (Espressif's pin table, cross-checked with KiCad's symbol). The 24 GND pads are stacked behind one pin, as in KiCad's symbol. Pads 23 and 24 are GPIO19/20 (USB). GPIO26 is the PSRAM chip select on the N4R2 and is left unused.
  * Display FPC and IMU: from their datasheets (§3.1). The IMU's pin order also matches KiCad's LSM6DSM symbol (same package).

### 3.5 Firmware for the product board (PlatformIO env `p3`)
| Item | Implementation |
|------|----------------|
| Board layer | `board.h`, with `board_sticks3.cpp` (M5Unified) and `board_p3.cpp`; `app_config.h` holds the per-board constants. `main.cpp` and `ui.cpp` are shared; `display.h` gives `ui.cpp` either display |
| Display | M5GFX (the StickS3's graphics core) with an ST7789 135 × 240 panel on SPI2. RAM offset (52, 40), inverted [V]. Backlight PWM inverted for the high-side Q2 |
| IMU driver | `imu_lsm6dsv320x.cpp` on SPI3 at 8 MHz:<br>• `WHO_AM_I` check (0x73), software reset;<br>• gyro ±4000 dps, low-g ±16 g and high-g ±320 g, all at 1.92 kHz, high-performance mode;<br>• FIFO in stream mode with all three channels batched (high-g via `COUNTER_BDR_REG1.xl_hg_batch_en`);<br>• the configuration is read back and checked |
| FIFO → samples | `lsm6_fifo.cpp` (pure C++) groups rows by `tag_cnt`. Per axis it uses the low-g value below 15.5 g, else the high-g value, giving one ±327 g channel at 100 LSB/g. A missing channel reuses its last value and is counted. Host test: `test_host/lsm6_fifo_test.cpp` |
| Analysis | Float build; rigid-body speed (`speed_rigid`); capture limited to 4 s motions so windows fit (§6 G) |
| Memory (measured on the PC with the product settings) | Analyzer 1136 kB + capture ring 192 kB + window copies 315 kB = **1.64 MB** of the 2 MB PSRAM (P3-7 ≤ 1.7 MB; thin margin). `test_host/p3_memory_test.cpp` |
| Power | 3.40 V cut-off (30 s below it, not on USB). Auto-off after 10 min idle into deep sleep; wakes on KEY1 (ext0) or IMU wake-on-motion on INT2 (ext1). Wake-on-motion: accelerometer in low-power mode 1 at 15 Hz, ±2 g, slope filter, threshold 4 × 31.25 mg = 125 mg. The threshold step is set explicitly in INACTIVITY_DUR (DS14623 Table 161) |
| Builds | `sticks3` (regression): 938.8 kB flash, 38.4 kB RAM. **`p3`: 766.9 kB of the 1.25 MB app partition, 34.5 kB RAM** (v0.5 build). Both compile; neither has run on hardware |

## 4. Mechanical design
### 4.1 Stack (from the shaft up)
| Layer | z (mm) |
|-------|--------|
| TPU liner on the V faces (1.0) | below 0 |
| case floor (1.4) | 0 – 1.4 |
| 502030 cell on foam (5.0) | 1.6 – 6.6 |
| IMU, charger, LDO, MOSFETs on the PCB underside | 6.6 – 7.9 |
| PCB (0.8) | 7.9 – 8.7 |
| ESP32 module (2.4) | 8.7 – 11.1 |
| display (1.6) | 11.3 – 12.9 |
| PMMA window (0.8, back-printed mask) | 12.9 – 13.7 |

### 4.2 Layout (top view)
![Layout](../sim/out/cad/layout.png)

* **Head end:** the module's antenna, with nothing within 3 mm in plan view (risk R-P2).
* **Middle:** display and battery.
* **Grip end:** USB-C on the PCB underside and KEY1 on top.
* **Side:** KEY2.

### 4.3 Case
* **Prototypes:** MJF PA12 or SLA, from `sim/out/cad/case_top.stl` and `case_bottom.stl`.
* **Production:** PC/ABS, injection-moulded, 1.4 mm walls.
* **Sealing:** a gasket at the split line plus sealed keys and USB-C give **IP54**.

### 4.4 Clamp
| Item | Value | Why |
|------|-------|-----|
| Shafts | **12.5–16.5 mm**: junior shafts up to oversize butt sections. Typical adult shafts below the grip are 0.58–0.62" (14.7–15.7 mm) at the butt and taper slightly [P3-2] | "Every club, driver to putter" |
| V-groove | 100° included angle, 30 mm long, 1.0 mm TPU (~90A) liner | Self-centres every diameter |
| Strap tension needed | **≥ 154 N at the lever end** (140 N + 10 %) for golfers up to ~100 mph. The first pass's 110 N assumed the same tension all round the shaft | §6 B, `clamp_mech.py` D |

**v0.6 finding: the v0.3 band + lever cannot be built.** Detailing it part by part (`sim/clamp_mech.py` A):
* **Spring:** 40 N/mm compressed 6 mm to 240 N stores 720 N·mm. The smallest music-wire spring that holds this within its allowable stress is Ø9.0 × 23 mm. The lever housing drawn for it is 3 × 5.5 × 14 mm.
* **Band holes:** 1.5 mm pitch in a 0.3 mm stainless band leaves 0.4 mm of metal between holes. The tear-out stress at 240 N is 1000 MPa, against a shear strength of 765 MPa.
* **Band bending:** a 0.3 mm stainless band on a 12.5 mm shaft is strained 2.3 %, against 0.5 % elastic. It would take a permanent set every time it is clamped.

The root cause is the ladder. The spring has to absorb whatever slack the adjustment leaves, w. A linear spring that keeps T ≥ T_min over w must store at least 2 × T_min × w of energy. With w = 3.25 mm (the v0.3 window), that is 715 N·mm.

**v0.6 first pass (2026-11-29):** a step-less buckle with coated webbing, a toothed cam, an eccentric lever and two Ø6.5 × 10.4 mm springs. It gave 110–235 N at every tolerance corner, assuming the same tension all round the shaft. Packaging options offered: a side module (~34 mm wide) or a hidden torsion bar (~31 mm). **The hidden torsion bar was chosen on 2026-11-30. Detailing it found the two problems below.**

**Friction on the shaft (`clamp_mech.py` D).** The lever pulls one end of the strap. While it closes, the strap slides round the shaft, so friction makes the tension fall off from the lever end toward the fixed end: T_fixed = T_lever × e^(−μ × wrap) [P3-21]. With a wrap of 110–153° and strap friction 0.3–0.5 [A], the fixed end carries 26–56 % of the lever end's tension. Three consequences:
* **The springs must sit at the lever end.** A spring at the fixed end sets the lowest tension, and the lever end then carries up to 3.8× as much.
* **More tension is needed: 140 N at the lever end**, 154 N with the 10 % margin, not 99 N. Friction now comes from the strap (μ × ∫T dθ) plus the V faces (0.4 × their normal force). The strap's pull keeps the shaft on both V faces in every case.
* **The strap acts stiffer: 190–761 N/mm at the lever end.** The strap stretches less where it carries less tension. Strap EA 6,000–18,000 N [A] is the first pass's 100–300 N/mm over a 60 mm loop.

**The hidden torsion bar cannot be built (`clamp_mech.py` E, test):**
1. **Lever-end overload:** with the bar at the far end from the lever (as proposed), the lever end would carry up to 899 N against the 250 N cap, and closing would take 73 N at the thumb.
2. **Bar ends:** a bent leg carries the bar's torque as bending, 2381 MPa at the bend against 1618 MPa allowed for Ø1.55 mm music wire [P3-18]. Square or splined ends on a 1.55 mm wire are not a stock process.
3. **Lever on the arm:** moving the lever and cam onto the arm fixes (1), but the bar must then store the energy the new tension window needs. Only two 15.5 mm halves fit beside a 13 mm arm hub in the 52 mm case, and they would reach 106 % of Sut.

A laminated strip pack (like the VW Beetle's torsion leaves) was also estimated by hand. Over 15.5 mm, the off-axis leaves are bent edgewise at the clamps, far past yield.

**Side buckle module, re-sized with D's numbers (`clamp_mech.py` B):**

| Part | Choice | Result |
|------|--------|--------|
| Strap | TPU-coated polyester webbing, 10 × 1.5 mm (BioThane-type) [A]. Fixed to a pin in the +Y foot corner. It enters the module at the module's lower inboard corner, level with the case side, 6 mm below the case. If it enters 1.5 mm lower and further out, the wrap falls to 100–143° and no spring fits | 16.6 MPa at the highest tension; safety factor 4.0 on a 1000 N break [A] |
| Adjustment | **Self-locking toothed cam: step-less.** The user pulls the tail snug and the cam holds it | Leaves only the locking slip (≤ 0.3 mm) and creep (≤ 0.2 mm) [A] for the springs to absorb |
| Lever | Eccentric 0.75 mm → 1.49 mm stroke, closed 10° past dead centre against a stop | Thumb force ≤ 21 N to close, 12.5 N to open |
| Springs | Two music-wire compression springs at the lever end, standing along the case side: 55 N/mm together, 160 N preload. Each: d 1.4 mm, OD 7.3 mm, 8.8 coils, free length 18.1 mm (15.2 mm installed, 13.1 mm at the highest load), solid 12.3 mm. 44 % Sut at the highest load, 57 % at solid (set removed) [S] | **Lever-end tension 154–249 N at every corner** of: strap stiffness, snug pull 5–30 N, slip, creep, ±10 % spring |
| Pins, cage | 2.5 mm pivot and 1.5 mm cam pins (17-4PH); PA-GF30 lever and cage | Pins 25 and 70 MPa shear; PA-GF bearing 33 MPa; cage ears 69 MPa |

High preload with a low rate keeps the tension almost independent of the strap's stiffness, but the springs are long. The module stands about 24 mm tall beside the case (case 13.7 mm + foot 7.5 mm), and the unit becomes **about 35 mm wide** (now 25). These outer sizes are estimates until the module is in the CAD.

**What the size depends on** (same search, `clamp_mech.py`):

| Strap data | Lever-end tension needed | Springs (two) | Thumb force |
|------------|--------------------------|---------------|-------------|
| As assumed now: liner friction 0.4, strap 0.3–0.5; EA 6,000–18,000 N | 154 N | Ø7.3 × 18.1 mm | 21 N |
| Strap EA measured to ±30 % | 154 N | Ø7.0 × 15.1 mm | 26.5 N |
| Grippier liner and strap coating, friction 0.6 (strap 0.5–0.7) verified | 114 N | Ø7.0 × 9.6 mm | 17 N |

Two cheap measurements would shrink the module: the liner's and the strap's friction on a painted shaft, and the strap's stretch under load (HW-P9, R-P14).

**The side module, detailed (2026-11-30): it does not close** (`clamp_mech.py` F, `study_product.py` B, 2 tests). The sizing above assumed the cam grips the strap right where it enters the module. Laying the module out showed two problems.

| Item | Layout (section across the shaft, frame of `product_cad.py`) |
|------|------|
| Pod | Beside the case's −Y wall: y −22.35 to −12.5, z −9.0 to 13.7 (flush with the case top), 46.6 mm long. PC/ABS, 1.2 mm walls |
| Strap path | From the shaft, the strap arrives 34–47° off the springs' vertical axis. A free roller (POM, Ø4 on a Ø1.5 mm pin, centre at y −15.1, z −1.0) turns it vertical, up the pod's middle (y −17.85). The roller cannot sit higher: on a 12.5 mm shaft the strap would hit the foot's bottom corner (now 0.45 mm clear) |
| Cam | Grips the strap 6.8 mm above the roller: room for the roller, a 0.3 mm gap and the carrier's 3 mm of travel |
| Springs, cage, lever | Springs stand on both sides of the strap on a stainless cage hung from an eccentric shaft at the top. The carrier with the cam rides on the springs. A bail lever sits outside the pod's ends |

1. **No spring set fits the real strap path.** Three things changed. The roller's pin friction (3.2 %) narrows the window. The wrap drops to 106–143°. And about 15 mm more strap carries the full tension, so the strap is softer at the cam: 129–468 N/mm instead of 190–761. The cam now needs **165 N**, against a 242 N cap. Neither two nor four springs fit the pod (OD ≤ 7.5 mm, free length ≤ 20 mm, thumb ≤ 30 N). Before the layout, four Ø6.0 × 19.8 mm springs had looked possible.
2. **The module's own mass raises the load it must hold.** The parts list (`SIDE_PARTS`, estimates from the part sizes) comes to 9.2 g without springs: pod 3.9, cage 2.0, lever 1.5, strap 1.5, carrier and cam 1.0, pins and roller 0.6, less the v0.3 band and lever block. The springs add at least 3.9 g (the first sizing's two). All of this sits about 21 mm from the shaft axis:
   * **Mass:** the unit goes from 22.8 g to **35.9 g**, against the 30 g limit (P3-4).
   * **Load:** its inertia about the shaft goes ×1.95. The impact roll torque grows with it, so the average male golfer's driver needs **315 N** of normal force, not 191 N.
   * **Tension:** that means **272 N at the cam**, against the 242 N cap.

   Bigger springs would add more mass, which needs bigger springs again. An estimate with the same parts list found it settles only if the liner and strap friction is about 1.0, 2.5× today's assumption. It then settles at ~34 g, still over the limit.

The search for the buckle now applies the 30 N thumb limit before it picks the shortest springs. Before, it checked the limit only after the pick, so a short spring with a heavy lever could hide a workable one. B's result is unchanged. The first pass now finds a lighter lever, 19 N, for the same Ø6.5 × 10.5 mm springs.

**Packaging (R-P13): neither option works with today's assumptions.** The hidden torsion bar cannot be built. The side module is too heavy, and too far from the shaft, to hold its own load. Any clamp for this unit has to be light and close to the shaft axis, because the impact roll torque grows with the unit's inertia about the shaft. And it needs measured friction: today's 0.4 is conservative, and the tension needed scales with it. The CAD still shows the v0.3 band.

### 4.5 Snap fits (case top → bottom)
| Item | Value |
|------|-------|
| Hooks | 4 cantilevers on the case top, inside the long walls at x = ±19 mm (clear of the battery). Beam 5.5 × 0.9 × 4.0 mm, undercut 0.3 mm, 30° lead-in, 60° retaining face |
| Catches | Blind recesses in the bottom shell's inner wall; the wall stays 1.0 mm thick and closed (IP54). The PCB has 0.6 × 4.6 mm notches where the hook roots pass its edge |
| Strain | 1.33 % vs 1.5 % allowed for repeated assembly (Bayblend PC/ABS 2.5 % single, × 0.6) [B] |
| Forces | Assembly 16.6 N in total. Retention 183 N vs 130 N needed (gasket 10 N + a 1.5 m drop 120 N) [A]. Releasable with a thin blade at the split line |
| Checked in CAD | Assembled hooks touch nothing but the top shell; while snapping in, the deflected beams clear every internal part (`sim/out/cad/snap_fit.png`) |

## 5. Requirements (Part 3)
| ID | Pri | Requirement | Verify | v0.3 status |
|----|-----|-------------|--------|-------------|
| P3-1 | M | Fits every club from junior to oversize (shafts 12.5–16.5 mm), clamped directly below any grip, putters included. No hard plastic touches the shaft | `product_cad.py`; HW-P2 | ✔ sim |
| P3-2 | M | No axial or roll slip with 2× margin at peak load, impact included, for golfers up to ~100 mph. Friction assumed 0.4 | `study_product.py` A, B; `clamp_mech.py` D, B; HW-P1 | ✘ open: no clamp concept closes yet. The side module, laid out, needs 272 N at the cam against a 242 N cap once its own mass is counted (§4.4) |
| P3-3 | M | First mount resonance ≥ 500 Hz; roll deflection ≤ 0.5° at peak load | §6 C; HW-P7 | ✔ sim |
| P3-4 | M | Unit ≤ 30 g; swing-weight change ≤ 3 points; change in inertia about the hands ≤ 1 % | §6 D; HW-P4 | ✔ sim with the v0.3 band in the CAD (22.8 g); ✘ with the side module laid out (35.9 g, §4.4) |
| P3-5 | M | Battery ≥ 4 h typical and ≥ 2.5 h at full brightness; standby ≥ 3 months; charge ≤ 2 h by USB-C | §6 E, E10, E12; HW-P5 | ✔ estimate (5.6 h / 2.7 h; standby ~235 days) |
| P3-6 | M | Part 1 accuracy requirements met with the product IMU and geometry for golfers up to ~120 mph | §6 F | ✔ except face for scratch/tour (marginal) |
| P3-7 | M | Analysis fits the module memory with margin (≤ 1.7 MB of 2 MB PSRAM) | §6 G, §3.5 (measured) | ✔ 1.64 MB measured (thin) |
| P3-8 | M | Same screen and UI as Part 2 (240 × 135 ST7789, `ui.cpp`) | Inspection | ✔ |
| P3-9 | M | BLE reaches a phone 5 m away with the unit on a steel or graphite shaft | HW-P3 | open |
| P3-10 | S | IP54; use at 0–40 °C; survives 1.5 m drops onto concrete | HW-P6 | open |
| P3-11 | M | Compliance for sale: pre-certified radio module plus FCC Part 15B / CE RED product tests; certified cell (IEC 62133-2, UN 38.3); RoHS/REACH | Test lab | open |
| P3-12 | S | Sold as a practice device. Using it to analyse the swing during a competition round breaches Rule 4.3a [P3-7]; say so in the manual | Manual | — |
| P3-13 | M | Electrical design passes the design-rule check E1–E13 and KiCad's ERC, and KiCad's netlist matches the design | `hw/check.py`, `hw/kicad_export.py` | ✔ (one written waiver, E3 / R-P11) |

## 6. Virtual test results (v0.3, with the chosen parts)
Tools:
- `sim/product_cad.py`: parametric solids, fit checks, mass properties, STL, drawings.
- `sim/study_product.py`: loads, clamp, stiffness, balance, power, accuracy, memory.
- `hw/check.py`: electronics.

The loads come from the Part 1 swing simulator at the unit's centre of mass, including its modelled impact shock (an assumption, R-P1). Each case is the worst of 4 roll angles and 6 swings.

**A. Loads on the unit**

| Golfer / club | Speed | Peak specific force | Impact shock | Axial | Roll torque | Normal force needed |
|---------------|-------|---------------------|--------------|-------|-------------|---------------------|
| Beginner, driver | 69 mph | 104 g | 36 g | 6.7 N | 400 N·mm | 138 N |
| Female 15 hcp, driver | 81 mph | 118 g | 42 g | 8.6 N | 455 N·mm | 157 N |
| Average male, driver | 97 mph | 142 g | 51 g | 10.9 N | 549 N·mm | 190 N |
| Scratch, driver | 111 mph | 166 g | 58 g | 13.6 N | 633 N·mm | 219 N |
| Tour, driver | 121 mph | 180 g | 63 g | 15.3 N | 673 N·mm | 234 N |
| Long drive, driver | 147 mph | 226 g | 77 g | 21.3 N | 838 N·mm | 292 N |
| Average male, 7-iron / wedge | 76 / 70 mph | 111 / 97 g | 40 / 37 g | 9.7 / 8.8 N | 425 / 372 N·mm | 148 / 129 N |
| Putt | — | 9 g | 2 g | 0.5 N | 33 N·mm | 11 N |

The worst moment is always **impact**. The shock tries to twist the unit around the thin
shaft, so the roll torque, not the axial pull, sets the clamp force.

**B. Clamp: normal force available vs needed** (needed: 2 × peak / friction 0.4 → **381 N** for golfers ≤ ~100 mph, 587 N for all). This table assumes the same tension all round the shaft. With friction on the shaft (§4.4, `clamp_mech.py` D) the v0.6 strap needs **140 N at the lever end** (wrap 110–153°), against 94 N in the uniform model. With the side module laid out and its own mass added, the same golfer needs 315 N of normal force and 272 N at the cam, against a 242 N cap: it does not close (§4.4)

| Concept | Band tension | Normal force on the shaft | ≤ 100 mph | All |
|---------|--------------|---------------------------|-----------|-----|
| Silicone strap (bike-mount style) | 15–40 N | 58–207 N | ✘ | ✘ |
| TPU ladder strap + cam | 60–150 N | 231–778 N | ✘ | ✘ |
| v0.1 steel band + M3 thumbscrew | 100–300 N | 384–1555 N | ✔ | ✘ |
| v0.2 ladder band + lever, 35 N/mm spring | 97–210 N | 373–1089 N | ✘ with the real battery (§8) | ✘ |
| **v0.3 ladder band + lever, 40 N/mm spring** | **110–240 N** | **423–1244 N** | **✔** | one hole tighter |

**C. Mount stiffness on the TPU liners**

| Shaft | Axial mode | Roll mode | Rocking mode | Roll deflection at peak impact load |
|-------|------------|-----------|--------------|-------------------------------------|
| 12.5 mm | 1847 Hz | 691 Hz | 1322 Hz | 0.27° |
| 14.5 mm | 2081 Hz | 850 Hz | 1425 Hz | 0.15° |
| 16.5 mm | 2309 Hz | 1012 Hz | 1514 Hz | 0.10° |

**D. Club balance** (22.7 g, centre of mass 0.30 m from the butt; 1 swing-weight point ≈ 2 g at the head [P3-3])

| Club | Swing weight | Inertia about the hands |
|------|--------------|-------------------------|
| Driver | −0.9 points | +0.40 % |
| 7-iron | −1.2 points | +0.47 % |
| Wedge | −1.3 points | +0.47 % |
| Putter | −1.4 points | +0.44 % |

One magazine test of a similar clip-on measured −3 points [P3-4]. Check on a scale (HW-P4).

**E. Power** (250 mAh × 0.85 usable)
* **Typical (38.1 mA): 5.6 h.** Backlight at 40 % of 12.5 mA = 5 mA; panel logic 8 mA.
* **Worst (77.3 mA): 2.7 h.** Backlight at 100 % = 19.6 mA, panel logic 10 mA, and a busy CPU.
* **Standby:** 37.6 µA → ~235 days.
* The IMU's 0.9 mA (gyro + both accelerometers) is from its datasheet (typical, at VDD 1.8 V).
* The panel and backlight currents are from the display's datasheet (v0.5: backlight 15 mA typical / 20 mA max, not 30 mA; panel logic 8 mA typical, not 1.5 mA). The ESP32 and IMU currents are datasheet-class estimates [A].

**F. Accuracy with the product IMU** (12 swings per case; p95 vs Part 1 limits)

| IMU rate / unit roll | Result |
|----------------------|--------|
| **1.92 kHz**, 60° or 90° | All requirements pass for every golfer and club, putting included. **Speed passes up to long drive.** Exception: face angle for scratch and tour drivers, 2.05–2.24° against 2.0° (marginal) |
| 3.84 kHz, 90° | Everything passes |
| 3.84 kHz, 60° | Scratch face marginal |

Re-run with the v0.3 geometry (IMU 18.3 mm from the shaft axis): same results.

**G. Memory** (2 MB PSRAM)

| Rate | Float analysis | Double analysis |
|------|----------------|-----------------|
| 1.92 kHz | 1.29 MB ✔ | 2.2 MB ✘ |
| 3.84 kHz | 2.6 MB ✘ | 4.5 MB ✘ |

**Decision (unchanged):** 1.92 kHz with float analysis on the 2 MB module.

## 7. Fit check (CAD)
For shafts of 12.5, 14.5 and 16.5 mm:
* no internal parts overlap;
* every part sits inside the case with clearance;
* the shaft sits ≥ 1.0 mm from hard plastic;
* nothing in the antenna keep-out;
* the band wraps 103–152°;
* the ladder covers the 9.1 mm take-up.

Still to be detailed:
- the lever's hinge and over-centre geometry;
- snap fits, gasket groove and screw bosses;
- the band's hook-in feature;
- the FPC routing from the display to the PCB.

## 8. Evaluation rounds
| Round | Finding | Change |
|-------|---------|--------|
| v0.1 | A rigid hinged arm cannot span 12.5–16.5 mm compactly | Band clamp |
| v0.1 | Battery and display inside the antenna keep-out; PCB corners hit the case radii | Parts moved or resized |
| v0.1 → v0.2 | Impact roll torque needs ≈ 370 N of normal force; rubber straps fail by 2–6× | Tensioned stainless band |
| v0.1 → v0.2 | The thumbscrew band needs 9.1 mm of take-up; the screw has 5 mm | Ladder band + over-centre lever + spring |
| v0.1 → v0.2 | At 3.84 kHz the analysis needs 2.6 MB; the module has 2 MB | 1.92 kHz + float analysis |
| v0.2 → v0.3 | Electronics check E4: the charger STAT output (5.25 V) would drive a 3.6 V GPIO | D2 + R10 |
| v0.2 → v0.3 | Electronics check E5: the display backlight is 30 mA, more than a GPIO's 20 mA | High-side Q2 + R11 |
| v0.2 → v0.3 | Real parts: the 250 mAh cell is 5.0 mm thick (stack +1 mm). The backlight is 30 mA, not the 20 mA assumed | Unit 13.7 mm tall; battery life re-checked: 5.5 h / 2.6 h, still meets P3-5 |
| v0.2 → v0.3 | The taller stack moves the centre of mass 0.6 mm further from the shaft. Impact torque +3 %, so the clamp needs 380 N, but the v0.2 spring gave 373 N. It had been sized with no margin | 40 N/mm spring designed for 110 N (+10 %). The study now reads the clamp's force from the CAD model, so the two cannot drift apart |
| v0.3 → v0.4 | Measured memory is 1.64 MB, not the estimated 1.29 MB: the analyzer arrays plus two window copies. With the StickS3's 6 s motions the windows would not fit | Capture keeps motions ≤ 4 s on the product board (a full swing takes < 2.5 s); a host test guards window ≤ analyzer ≤ ring |
| v0.3 → v0.4 | FIFO burst reads wrapping back to the tag register is not confirmed for this part | One FIFO row per SPI transaction for now (~14 % of a core at 5,760 rows/s); switch to bursts once confirmed on hardware |
| v0.3 → v0.4 | All bit fields, the high-g batching bit and the FIFO tags confirmed verbatim from ST's driver header | `lsm6dsv320x_regs.h`; driver written against it, configuration read back at start-up |
| v0.4 → v0.5 | KiCad 10 could not open the generated schematic: property positions lacked the angle its parser requires | The exporter writes the angle everywhere. KiCad's ERC, its netlist export and the module pad table now run on every export |
| v0.4 → v0.5 | KiCad's ERC: four power-output pins joined (USB-C VBUS pads; battery + charger output), and the module footprint name does not exist | Connector pads and the cell made passive, with a PWR_FLAG on VBUS. The footprint is `RF_Module:ESP32-S2-MINI-1`, the same land pattern KiCad's own S3 symbol uses. **ERC 0 violations** |
| v0.4 → v0.5 | U1 used GPIO names as pin numbers, so the module's 24 GND pads would have had one connection | All 65 pads from Espressif's pin table, cross-checked with KiCad's symbol. GND pads stacked; 19 unused IOs flagged no-connect |
| v0.4 → v0.5 | **The display's datasheet** (read for the first time): the FPC pin order assumed in v0.3 was wrong at all 8 pins (actual: 1 LEDA, 2 GND, 3 RESET, 4 RS, 5 SDA, 6 SCL, 7 VDD, 8 CS). The backlight is one LED at 15 mA typical / 20 mA max, not 30 mA, so R11 = 10 Ω would have driven it at up to 46 mA | Pinout corrected; R11 = 24 Ω (≤ 19.5 mA worst case); new check E13. Power re-run: 5.6 h / 2.7 h |
| v0.4 → v0.5 | **The IMU's datasheet** (DS14623 Rev 1, read for the first time). Pins, supplies and SPI (10 MHz max) match the design. **Two firmware bugs in wake-on-motion:** (1) one threshold step is 7.8125 mg by default, set in INACTIVITY_DUR, not full-scale/64, so "4" was 31 mg instead of 125 mg and the unit would wake from small bumps; (2) the accelerometer ran in high-performance mode, about 200 µA, which gives ~40 days of standby and fails P3-5 | Low-power mode 1 at 15 Hz, with the threshold step set explicitly (4 × 31.25 mg). Standby: 37.6 µA → ~235 days. `p3` build re-checked |
| v0.5 → v0.6 | **Detailing the clamp:** the v0.3 spring needs 720 N·mm (Ø9 × 23 mm vs a 3 × 5.5 mm housing). The band's 1.5 mm-pitch holes tear out at 240 N, and the 0.3 mm stainless band bends permanently on small shafts. The cause is the ladder's coarse steps: spring energy ≥ 2 × T_min × w | Step-less buckle: coated webbing, toothed cam, eccentric lever, two Ø6.5 × 10.4 mm springs; 110–235 N at every tolerance corner (`clamp_mech.py`, 3 tests). Packaging to choose (R-P13) |
| v0.5 → v0.6 | Snap fits: a 5.0 mm beam strains 1.61 %, over the 1.5 % allowed for repeated assembly | 5.5 mm beam: 1.33 %, retention 183 N ≥ 130 N; hooks and their snapping-in sweep checked for clashes in CAD |
| v0.5 → v0.6 | **Detailing the hidden torsion bar (chosen 2026-11-30).** (1) Friction on the shaft: while the lever closes, the strap slides round it, so the far end carries only e^(−μ × wrap) of the lever end's tension (26–56 %). With the spring at the far end, the lever end would see up to 894 N. (2) A bent end on a Ø1.55 mm bar is bent at 2368 MPa vs 1618 MPa allowed. (3) With friction modelled, the clamp needs 140 N at the lever end, not 99 N, and the strap acts 190–761 N/mm stiff there. A bar that fits the case would then reach 106 % of Sut | Torsion bar dropped (`clamp_mech.py` D and E, 3 new tests). Side module re-sized: springs at the lever end, 2 × Ø7.3 × 18.1 mm, 55 N/mm, 160 N preload, 154–249 N at every corner, thumb ≤ 21 N; unit ~35 mm wide. Measured strap and liner data would shrink it (§4.4) |
| v0.5 → v0.6 | **Detailing the side module.** The strap arrives 34–47° off the springs' axis, so a roller must turn it, and the cam grips it 6.8 mm further on. Roller friction, less wrap (106–143°) and a softer strap at the cam mean 165 N is needed there, and no 2- or 4-spring set fits. The module's parts weigh ~13 g at ~21 mm from the shaft axis: unit 35.9 g, inertia about the shaft ×1.95, clamp load 315 N instead of 191 N, 272 N at the cam vs a 242 N cap | Side module dropped (`clamp_mech.py` F, `study_product.py` B, 2 tests). Search fixed to apply the thumb limit first. **Clamp concept open (R-P13): the user's decision** |

## 9. Risks and open items
| # | Risk / unknown | Effect | Plan |
|---|----------------|--------|------|
| R-P1 | The impact shock at the grip is modelled, not measured; it sets the clamp force | Twist at impact, face-angle drift | HW-P1; one hole tighter gives +60 N |
| R-P2 | PCB antenna 17 mm from a conductive shaft | BLE range | HW-P3; fallback MINI-1U + flex antenna |
| R-P3 | ~~LSM6DSV320X pinout, supplies, currents, SPI limit, wake-up scale~~ **Closed in v0.5** from DS14623 Rev 1. Still open: (a) the low-power current at 15 Hz is interpolated, since the datasheet lists only 1.875 Hz and 60 Hz; (b) a newer Rev 3 (Oct 2025) exists on st.com and was not readable here | Standby estimate | Measure standby current (HW-P5); diff against Rev 3 when st.com responds |
| R-P4 | ~~Display FPC pin order~~ **Closed in v0.5** from the datasheet. The assumed order was wrong | — | — |
| R-P5 | TPU friction (0.4 assumed), liner wear, shaft finish. Since v0.6 friction also sets the clamp's size: a verified 0.6 would cut the tension needed from 154 to 114 N and the springs from 18 to 10 mm (§4.4) | Hold, marks, size | HW-P1/P2/P9; replaceable liner |
| R-P6 | Lower hand or choked-down grip touching the unit | Comfort | Clamp 2–3 cm lower; check with golfers |
| R-P7 | Battery below 3.35 V under 500 mA peaks lets 3V3 dip under 3.0 V | Brown-out resets | Firmware cut-off at 3.40 V (implemented) |
| R-P8 | Display RAM offset (52, 40) and inversion assumed from other 1.14" ST7789 modules | Image shifted or inverted | Adjust `board_p3.cpp` on the first board |
| R-P9 | ~~Module pins as GPIO names~~ **Closed in v0.5**: all 65 pads mapped, checked against KiCad's symbol | — | — |
| R-P10 | Memory margin is thin (1.64 of 1.7 MB budgeted) | Allocation failure if more PSRAM users appear | Trim the kept address time from 1.5 to 1.0 s (frees ~120 kB) if needed |
| R-P11 | The display's VDD is rated 3.3 V max for operation, and the 3V3 rail can reach 3.37 V (+2 %). The absolute maximum is 4.6 V (written waiver in E3) | Panel lifetime or behaviour at the top of the tolerance | Measure 3V3 on the first boards. If needed, pick a tighter-tolerance LDO |
| R-P13 | **Clamp packaging** (§4.4): neither option works with today's assumptions. The hidden torsion bar chosen on 2026-11-30 cannot be built. The side module, laid out the same day, has no spring set that fits the strap's real path. Its own ~13 g, ~21 mm from the shaft axis, would make the unit 35.9 g and raise the clamp load ~65 % | **Part 3 has no workable clamp yet** | User decision: measure friction first (HW-P9); look for a lighter clamp close to the shaft; or revisit P3-2's 2× impact margin or P3-4's 30 g |
| R-P14 | The v0.6 buckle rests on assumed strap data: EA 6,000–18,000 N, break 1000 N, cam slip ≤ 0.3 mm, creep ≤ 0.2 mm, friction on the shaft 0.3–0.5. These now set the springs' size (§4.4) | Tension window, size | Buy two coated webbings and a liner sample; pull and friction tests; cam slip and creep tests (HW-P9) |
| R-P12 | The panel needs a **top-contact** 8-pin 0.5 mm ZIF connector. The footprint chosen (Hirose FH12-8S-0.5SH) has not been checked for contact side or pin-1 direction | Display mirrored or not connecting | Check the connector datasheet against the FPC drawing (datasheet §3) at layout |

## 10. Hardware tests (Part 3)
| Test | Pass |
|------|------|
| HW-P1 slip | 200 driver impacts at the tighter hole: roll change ≤ 0.5° (by re-running the mount calibration), no axial movement |
| HW-P2 fit | 20 clubs (junior iron to counterbalance putter): fits, no marks after 200 swings |
| HW-P3 radio | BLE RSSI and range on steel and graphite shafts, phone at 5 m |
| HW-P4 balance | Swing weight before/after on a lorythmic scale |
| HW-P5 power | Current in each mode; runtime at typical and full brightness; standby current |
| HW-P6 environment | IP54 spray and dust; 1.5 m drops, 6 faces |
| HW-P7 stiffness | Tap test on the shaft: first mode of the unit ≥ 500 Hz |
| HW-P8 power path | Plug/unplug USB while swinging: no reset; charge stops at 4.20 V; STAT reads correctly |
| HW-P9 strap and cam | Strap force-elongation (EA, break); strap and liner friction on a painted steel and a graphite shaft (incline or pull test); lever-end vs fixed-end tension on a clamped shaft (capstan check); cam slip before locking; tension loss over 2 h clamped; lever-end tension 154–249 N measured with a load cell over 20 clamp cycles |
| HW-P10 snap fits | 20 open/close cycles without whitening; pull-off force ≥ 130 N |

## 11. Next steps
1. **Clamp: choose the way forward (R-P13).** Neither the torsion bar nor the side module works with today's assumptions (§4.4). Options: measure the liner and strap friction and the strap's stretch first (HW-P9); look for a lighter clamp close to the shaft; or revisit the 2× impact margin (P3-2) or the 30 g limit (P3-4). Snap fits are done (§4.5).
2. In KiCad 10 (installed 2026-11-29):
   - choose the top-contact FPC connector (R-P12);
   - lay out the PCB: 4 layers, 0.8 mm, 48 × 21 mm, antenna at the board edge.

   Done in v0.5: ERC run, U1 mapped to its pads, every footprint found in KiCad's libraries, and both datasheets read. After any change to `hw/design.py`, re-run `hw/check.py` and `hw/kicad_export.py`; the latter also runs KiCad's ERC and netlist check.
3. First boards: flash the `p3` build, then check in order:
   - `WHO_AM_I` and the read-back;
   - the FIFO tag counts;
   - display orientation and offset;
   - the backlight;
   - battery reading and cut-off;
   - wake on KEY1 and on motion.

   Then run HW-P1…P8.
4. Print the case, make the band and lever by hand, and run HW-P1/P2/P4 first.

## 12. Sources (Part 3)
| ID | Source |
|----|--------|
| P3-1 | SkyPro swing analyser: clips to the shaft just below the grip; 23.5 g, 1.8" × 0.7" — https://shopindoorgolf.com/products/skypro-golf-swing-analyzer ; https://womenandgolf.com/equipment/skypro-swing-analyser |
| P3-2 | Grip core = shaft butt diameter, 0.580"/0.600" (graphite often 0.620") — https://www.grips4less.com/blogs/grips4less-blog/9548589-whats-the-difference-between-580-and-600-grip-sizes ; steel iron shafts 0.600" butt, 0.370" tip — https://www.truetemper.com/multi-step-lite-steel-iron-shaft.html |
| P3-3 | Swing weight: lorythmic scale with a 14" fulcrum — https://golf.okrasa.eu/language/en/golf-clubs/swingweight-en/ ; ≈ 2 g at the head per point — https://golfmonthly.com/gear/what-is-swing-weight-in-golf |
| P3-4 | Clip-on analyser below the grip changed swing weight D2 → C9 — https://www.amateurgolf.com/golf-equipment-reviews/game-improvement/swing-analyzers-think-weight-before-you-attach-to-your-club-10402 |
| P3-5 | Espressif, ESP32-S3-MINI-1 / MINI-1U datasheet — https://www.espressif.com/sites/default/files/documentation/esp32-s3-mini-1_mini-1u_datasheet_en.pdf |
| P3-6 | ST LSM6DSV320X product page — https://www.st.com/en/mems-and-sensors/lsm6dsv320x.html ; package from distributor data — https://www.digikey.com/en/product-highlight/s/stmicroelectronics/lsm6dsv320x-6-axis-imu |
| P3-7 | Rules of Golf, Rule 4.3 — https://www.randa.org/sw/rog/the-rules-of-golf/rule-4 ; explainer — https://mygolfspy.com/news-opinion/golf-tech-rules-explained-what-you-can-and-cant-use-mid-round/ |
| P3-8 | Zephyr devicetree binding for the LSM6DSV320X (ranges, ODRs, sensitivities, FIFO row) — https://docs.zephyrproject.org/latest/build/dts/api/bindings/sensor/st%2Clsm6dsv320x-spi.html |
| P3-9 | ST register driver `lsm6dsv320x_reg.h` (vendored in Zephyr hal_st) — https://raw.githubusercontent.com/zephyrproject-rtos/hal_st/master/sensor/stmemsc/lsm6dsv320x_STdC/driver/lsm6dsv320x_reg.h |
| P3-10 | EastRising **ER-TFT1.14-2 datasheet**, Rev 1.0 (Feb 2022). Used here: §2.1 (FPC 8-pin 0.5 mm, top-contact ZIF); §2.2 (outline); §4.1 (pins); §4.2–4.3 (supply, currents); §4.4 (backlight). Read from Mikroe's copy — https://download.mikroe.com/documents/datasheets/ER-TFT1.14-2_datasheet.pdf ; product page — https://www.buydisplay.com/1-14-inch-tft-lcd-display-ips-panel-screen-135x240-for-smart-watch . (v0.3 had wrongly listed "backlight 30 mA" from secondary sources.) |
| P3-11 | Richtek RT9080 (2 µA Iq, 600 mA) — https://www.richtek.com/m/Products/Linear%20Regulator/Single%20Output%20Linear%20Regulator/RT9080?sc_lang=en ; JLCPCB listing (dropout 360 mV at 600 mA) — https://jlcpcb.com/partdetail/RichtekTech-RT908033GJ5/C841192 |
| P3-12 | Microchip MCP73831 datasheet — https://cdn.sparkfun.com/assets/2/c/c/5/a/MCP73831.pdf |
| P3-13 | Microchip AN1149 (load sharing) — https://www.microchip.com/en-us/application-notes/an1149 ; worked example with the MCP73831 — https://blog.zakkemble.net/a-lithium-battery-charger-with-load-sharing/ |
| P3-14 | 502030 cells: Jauch LP502030JH+PCM 250 mAh — https://www.digikey.bg/en/products/detail/jauch-quartz/LP502030JH-PCM-2-WIRES-50MM/13540124 ; Akyga 5.0 × 20 × 30 mm with PCM — https://www.akyga.com/products/894-lithium-polymer-battery-3-7v-250mah-pcm-connector-socket-2-54-jst-2-pins-l-150mm.html |
| P3-15 | HRO TYPE-C-31-M-12 — https://lcsc.com/product-detail/C165948.html |
| P3-16 | KiCad 10.0.8 libraries (installed): `RF_Module:ESP32-S3-MINI-1` symbol (65 pads, footprint `RF_Module:ESP32-S2-MINI-1`) and `Sensor_Motion:LSM6DSM` (LGA-14L pin order) — https://www.kicad.org/download/windows/ |
| P3-18 | Spring design: Shigley's *Mechanical Engineering Design*, ch. 10. Used here: Wahl factor; rate; solid length with squared-and-ground ends; 15 % clash allowance; buckling; music wire Sut = 2211/d^0.145 MPa, G = 79.3 GPa; allowable 45 % Sut, 60 % after set removal; stress factor at a wire bend Ki = (4C² − C − 1)/(4C(C − 1)), C = 2r/d, with a bending allowable of 78 % Sut (torsion springs). Cross-checked against ASTM A228 (1950–2200 MPa at 2.0 mm) — https://cdn.standards.iteh.ai/samples/96199/a4bab791d99946ecbc1334ff30d89f58/ASTM-A228-A228M-16.pdf |
| P3-19 | Bayer/Covestro *Snap-Fit Joints for Plastics*: Bayblend PC/ABS permissible strain 2.5 % (single), 60 % of that for repeated assembly; cantilever and mating-force formulas — copy at https://fab.cba.mit.edu/classes/S62.12/people/vernelle.noel/Plastic_Snap_fit_design.pdf |
| P3-20 | Why not an industrial cord-reinforced PU belt as the strap: Gates Synchro-Power aramid flat belts need ≥ 35–60 mm pulleys — https://www.gates.com/content/dam/documents-library/sell-sheet/flat-belt-brochure.pdf |
| P3-17 | ST **LSM6DSV320X datasheet DS14623 Rev 1** (March 2025). Used here: Table 2 (pins); Table 4 (supplies, currents); Table 6 (SPI timing); Table 9 (absolute maximums); Tables 53–54 (CTRL1 modes and ODRs); §6.2 (low-power modes); Table 161 (INACTIVITY_DUR, wake-up threshold weight); Table 177 (WAKE_UP_THS); Table 186 (MD2_CFG). DigiKey's copy — https://mm.digikey.com/Volume0/opasdata/d220001/medias/docus/6722/LSM6DSV320XTR.pdf ; current revision (Rev 3) — https://www.st.com/resource/en/datasheet/lsm6dsv320x.pdf |
| P3-21 | Belt or band sliding on a cylinder, T1/T2 = e^(μφ) (Euler–Eytelwein; the band-brake relation in Shigley's *Mechanical Engineering Design*, ch. 16). Used for the strap's tension along the wrap (§4.4) |

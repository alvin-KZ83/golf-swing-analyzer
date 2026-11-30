# Electronics design-rule check (v0.4)

13 checks, 0 failed

| Check | Result | Detail |
|-------|--------|--------|
| E1 | PASS | 34 nets, every used pin connected |
| E2 | PASS | one driver per net (VBAT: charger + cell, by design) |
| E3 | PASS | all supply inputs inside their ratings (1 waiver: J2.7 VDD 3.23-3.37 V vs rating 2.5-3.3 V - WAIVED: 3V3 rail up to 3.37 V (RT9080 +2 %) vs the panel's 3.3 V operating max (+2 %); abs max is 4.6 V [DS]; ST7789 panels commonly run from 3.3 V rails [A]. Measure on the first board) |
| E4 | PASS | no pin above its absolute maximum |
| E5 | PASS | every load has a source that can drive it |
| E6 | PASS | every IC supply net decoupled: 3V3: C2 10uF+C3 100nF+C4 100nF+C5 100nF+C9 1uF+C11 1uF, VBUS: C6 4.7uF, VBAT: C7 4.7uF, VSYS: C8 1uF |
| E7 | PASS | no strapping pins for signals; USB on 19/20; VBAT on ADC1; wake on RTC GPIOs |
| E8 | PASS | CC1 ['R2'], CC2 ['R3'] |
| E9 | PASS | pull-up ['R1'], capacitor ['C1'] |
| E10 | PASS | charge 213 mA = 0.85 C; from USB with the system running 253 mA (port 500 mA); full charge ~1.5 h |
| E11 | PASS | USB+battery: VSYS 4.65 V from USB, Q1 Vgs +0.35 V -> off, battery isolated; battery only: Q1 Vgs -3.0 V -> on; 3V3 stays >= 3.0 V at 500 mA peaks down to VBAT 3.35 V (firmware cut-off 3.40 V); USB only: VSYS 4.65 V via D1 -> unit runs, charger output floats |
| E12 | PASS | 37.6 uA (battery divider 2.1 uA) -> 235 days; LiPo self-discharge (~5 %/month) dominates |
| E13 | PASS | R11 24R: 12.4 mA typ, 5.4-19.5 mA over rail and Vf spread (LED 15 mA typ, 20 mA max); linear Vf model, real minimum is higher because Vf falls with current |

Standby budget (uA): ESP32-S3 deep sleep (RTC GPIO wake) 8.0, LDO RT9080 quiescent 2.0, IMU wake-on-motion, accel LPM1 15 Hz (interpolated, DS14623 Table 4) [DS/A] 7.5, display panel in sleep (ER-TFT1.14-2 Sleep_In, typ) [DS] 15.0, charger VBAT pin with VDD absent 2.0, Schottky D1 reverse leakage at 4.2 V 1.0

"""Part 3 electronics as data: parts, pins and nets of the clip unit (docs/05_product_design.md §3).

`check.py` runs the design-rule checks on this, writes the BOM and netlist, and draws
the schematic sheets. Change the circuit here.

Pin kinds:
  pwr_in   supply input           pwr_out  regulated / source output
  gnd      ground                 in, out, io  logic (3.3 V domain unless stated)
  od       open-drain output      analog   ADC input
  pas      passive (R, C, D, switch, connector contact)    nc  not connected
Each pin may carry: vmax (absolute maximum, V); voh (output-high level: a number or the
name of the net the output swings to); imax (output current limit, A); iload (current the
pin draws from its net, A).

[DS] = from the part's datasheet or distributor data (docs/05 §12); [V] = verify against
the datasheet before layout (pinouts not yet read); [A] = assumption.
"""
from __future__ import annotations

REV = "v0.4"   # v0.2 pin map; v0.3 full netlist; v0.4 display pinout + LED from its datasheet, R11 24 R

# ------------------------------------------------------------------ helpers
def P(name, kind, net, **kw):
    return dict(name=name, kind=kind, net=net, **kw)


GPIO = dict(vmax=3.6, imax=0.020, voh="3V3")   # ESP32-S3 GPIO: abs max VDD+0.3, 20 mA recommended [A]

PARTS = {
    # ---------------------------------------------------------------- MCU
    "U1": dict(value="ESP32-S3-MINI-1-N4R2", mpn="ESP32-S3-MINI-1-N4R2", maker="Espressif",
               pkg="module 15.4x20.5x2.4", sheet="MCU", src="DS",
               pins=[P("3V3", "pwr_in", "3V3", iload=0.50, vmin=3.0, vmax=3.6),
                     P("GND", "gnd", "GND"),
                     P("EN", "in", "EN", vmax=3.6),
                     P("GPIO0", "io", "BOOT", **GPIO),            # strapping: test pad only
                     P("GPIO1", "io", "KEY1", **GPIO),
                     P("GPIO2", "io", "KEY2", **GPIO),
                     P("GPIO4", "analog", "VBAT_ADC", vmax=3.6),   # ADC1_CH3
                     P("GPIO5", "io", "CHG_STAT", **GPIO),
                     P("GPIO6", "io", "VBUS_DET", **GPIO),
                     P("GPIO8", "io", "LCD_CS", **GPIO),
                     P("GPIO9", "io", "LCD_DC", **GPIO),
                     P("GPIO10", "io", "IMU_CS", **GPIO),
                     P("GPIO11", "io", "IMU_MOSI", **GPIO),
                     P("GPIO12", "io", "IMU_SCK", **GPIO),
                     P("GPIO13", "io", "IMU_MISO", **GPIO),
                     P("GPIO14", "io", "IMU_INT1", **GPIO),
                     P("GPIO15", "io", "LCD_RST", **GPIO),
                     P("GPIO16", "io", "LCD_BL_PWM", **GPIO),  # gate of Q2 (v0.2 drove the 30 mA backlight directly)
                     P("GPIO17", "io", "LCD_SCK", **GPIO),
                     P("GPIO18", "io", "LCD_MOSI", **GPIO),
                     P("GPIO19", "io", "USB_DN", **GPIO),
                     P("GPIO20", "io", "USB_DP", **GPIO),
                     P("GPIO21", "io", "IMU_INT2", **GPIO)]),
    # ---------------------------------------------------------------- IMU
    # DS14623 Rev 1 (March 2025) [DS]: pins Table 2 (mode 1: SDx/SCx to VDDIO or GND; OCS_aux/SDO_aux to
    # VDDIO or unconnected; 100 nF on VDD and VDDIO); VDD 1.71-3.6 V, VDDIO 1.08-3.6 V, gyro + low-g HP
    # 0.67 mA, high-g +0.225 mA (Table 4, typ at VDD 1.8 V); abs max 4.8 V, control pins VDDIO + 0.3 V (Table 9)
    "U2": dict(value="LSM6DSV320X", mpn="LSM6DSV320XTR", maker="ST", pkg="LGA-14L 2.5x3x0.83", sheet="MCU", src="DS",
               pins=[P("1 SDO/SA0", "out", "IMU_MISO", voh="3V3", vmax=3.6),
                     P("2 SDx", "pas", "GND"), P("3 SCx", "pas", "GND"),
                     P("4 INT1", "out", "IMU_INT1", voh="3V3", vmax=3.6),
                     P("5 VDDIO", "pwr_in", "3V3", iload=0.0001, vmin=1.08, vop_max=3.6, vmax=4.8),
                     P("6 GND", "gnd", "GND"), P("7 GND", "gnd", "GND"),
                     P("8 VDD", "pwr_in", "3V3", iload=0.0015, vmin=1.71, vop_max=3.6, vmax=4.8),
                     P("9 INT2", "out", "IMU_INT2", voh="3V3", vmax=3.6),
                     P("10 OCS_Aux", "nc", None), P("11 SDO_Aux", "nc", None),
                     P("12 CS", "in", "IMU_CS", vmax=3.6),
                     P("13 SCL/SPC", "in", "IMU_SCK", vmax=3.6),
                     P("14 SDA/SDI", "in", "IMU_MOSI", vmax=3.6)]),
    # ---------------------------------------------------------------- power
    "J1": dict(value="USB-C receptacle 16P", mpn="TYPE-C-31-M-12", maker="HRO", lcsc="C165948",
               pkg="SMD 8.94x7.35", sheet="Power", src="DS",
               pins=[P("A4B9 VBUS", "pwr_out", "VBUS", voh=5.25),
                     P("A1B12 GND", "gnd", "GND"), P("SHELL", "gnd", "GND"),
                     P("A5 CC1", "pas", "CC1"), P("B5 CC2", "pas", "CC2"),
                     P("A6B6 D+", "pas", "USB_DP_C"), P("A7B7 D-", "pas", "USB_DN_C"),
                     P("A8 SBU1", "nc", None), P("B8 SBU2", "nc", None)]),
    "U5": dict(value="USB ESD", mpn="USBLC6-2SC6", maker="ST", pkg="SOT-23-6", sheet="Power", src="A",
               pins=[P("1 IO1", "pas", "USB_DN_C"), P("6 IO1", "pas", "USB_DN"),
                     P("3 IO2", "pas", "USB_DP_C"), P("4 IO2", "pas", "USB_DP"),
                     P("5 VBUS", "pwr_in", "VBUS", vmax=6.0), P("2 GND", "gnd", "GND")]),
    "U4": dict(value="Li-ion charger 4.20 V", mpn="MCP73831T-2ACI/OT", maker="Microchip", pkg="SOT-23-5",
               sheet="Power", src="DS",
               pins=[P("4 VDD", "pwr_in", "VBUS", iload=0.22, vmin=3.75, vmax=6.0),
                     P("2 VSS", "gnd", "GND"),
                     P("3 VBAT", "pwr_out", "VBAT", voh=4.20),
                     P("5 PROG", "pas", "PROG"),
                     # STAT: low = charging, high (to VDD!) = done, Hi-Z = shutdown
                     P("1 STAT", "out", "CHG_STAT_RAW", voh="VBUS", vmax=6.0)]),
    # v0.3: STAT swings to VBUS (5 V) when charging ends -> never straight into a GPIO.
    # D2 + R10: STAT low (charging) pulls CHG_STAT low; high or Hi-Z -> R10 pulls it to 3.3 V
    "D2": dict(value="Schottky, small signal", mpn="BAT54", maker="Nexperia", pkg="SOT-23", sheet="Power", src="A",
               pins=[P("A", "pas", "CHG_STAT"), P("K", "pas", "CHG_STAT_RAW")]),
    "BT1": dict(value="LiPo 3.7 V 250 mAh, with PCM", mpn="LP502030JH+PCM", maker="Jauch", pkg="5x20x30 mm",
                sheet="Power", src="DS",
                pins=[P("+", "pwr_out", "VBAT", voh=4.20), P("-", "gnd", "GND")]),
    # load sharing (Microchip AN1149): USB present -> Q1 off, load fed from VBUS via D1;
    # USB absent -> gate pulled low, Q1 on, battery feeds the load
    "Q1": dict(value="P-MOSFET, load switch", mpn="DMG2305UX", maker="Diodes", pkg="SOT-23", sheet="Power", src="A",
               pins=[P("G", "pas", "VBUS"), P("S", "pas", "VSYS"), P("D", "pas", "VBAT")]),
    "D1": dict(value="Schottky 1 A, low leakage", mpn="PMEG2010AEH", maker="Nexperia", pkg="SOD-123F",
               sheet="Power", src="A",
               pins=[P("A", "pas", "VBUS"), P("K", "pas", "VSYS")]),
    "U3": dict(value="LDO 3.3 V 600 mA, Iq 2 uA", mpn="RT9080-33GJ5", maker="Richtek", lcsc="C841192",
               pkg="TSOT-23-5", sheet="Power", src="DS",
               pins=[P("1 VIN", "pwr_in", "VSYS", vmin=1.2, vmax=5.5, iload=0.0),
                     P("2 GND", "gnd", "GND"), P("3 EN", "in", "VSYS", vmax=5.5),
                     P("4 NC", "nc", None), P("5 VOUT", "pwr_out", "3V3", voh=3.37, imax=0.6)]),
    # ---------------------------------------------------------------- display
    # ER-TFT1.14-2 datasheet Rev 1.0, Feb 2022 [DS]: ST7789V, 4-wire SPI, 8-pin 0.5 mm top-contact ZIF FPC
    # (§2.1, §2.3). Pins §4.1 - there is no LED cathode pin, the LED returns to GND inside the panel.
    # VDD 2.5/2.8/3.3 V, IDD 8 typ / 10 max mA, sleep 15/30 uA (§4.3); abs max 4.6 V, inputs <= VDD + 0.3 V
    # (§4.2); backlight one LED, Vf 2.9/3.0/3.1 V at 15 mA, 15 mA typ / 20 mA max (§4.4).
    # v0.4: pin order corrected (v0.3 had GND, VCC, SCL, SDA, RES, DC, CS, BLK - unverified and wrong).
    "J2": dict(value="1.14in IPS 135x240 (ER-TFT1.14-2) FPC 8P", mpn="ER-TFT1.14-2 + FPC 8P 0.5 mm top contact",
               maker="EastRising", pkg="FPC 8P 0.5 mm", sheet="Display & keys", src="DS",
               led=dict(vf=(2.9, 3.0, 3.1), i_typ=0.015, i_max=0.020),
               pins=[P("1 LEDA", "pas", "LCD_BL", iload=0.015),
                     P("2 GND", "gnd", "GND"),
                     P("3 RESET", "in", "LCD_RST", vmax=3.6),
                     P("4 RS", "in", "LCD_DC", vmax=3.6),
                     P("5 SDA", "in", "LCD_MOSI", vmax=3.6),
                     P("6 SCL", "in", "LCD_SCK", vmax=3.6),
                     P("7 VDD", "pwr_in", "3V3", iload=0.010, vmin=2.5, vop_max=3.3, vmax=4.6),
                     P("8 CS", "in", "LCD_CS", vmax=3.6)]),
    # v0.3: high-side backlight switch (same part as Q1); the GPIO only drives the gate.
    # v0.4: LEDA is the LED anode (cathode to GND inside the panel) -> R11 sets the LED current (check E13)
    "Q2": dict(value="P-MOSFET, backlight switch", mpn="DMG2305UX", maker="Diodes", pkg="SOT-23",
               sheet="Display & keys", src="A",
               pins=[P("S", "pas", "3V3"), P("G", "pas", "LCD_BL_PWM"),
                     P("D", "pwr_out", "LCD_BL_SW", voh="3V3", imax=1.0)]),
    "SW1": dict(value="KEY1 (front), tact SMD", mpn="tact switch 4x3 mm SMD", maker="any", pkg="SMD 4x3",
                sheet="Display & keys", src="A", pins=[P("1", "pas", "KEY1"), P("2", "pas", "GND")]),
    "SW2": dict(value="KEY2 (side), tact SMD side-push", mpn="tact switch side-push SMD", maker="any",
                pkg="SMD side", sheet="Display & keys", src="A", pins=[P("1", "pas", "KEY2"), P("2", "pas", "GND")]),
    "TP1": dict(value="test pad BOOT", mpn="-", maker="-", pkg="pad 1 mm", sheet="MCU", src="-",
                pins=[P("1", "pas", "BOOT")]),
    "TP2": dict(value="test pad GND", mpn="-", maker="-", pkg="pad 1 mm", sheet="MCU", src="-",
                pins=[P("1", "pas", "GND")]),
}

# passives: ref -> (value, net a, net b, note); C = capacitor, R = resistor
PASSIVES = {
    # MCU
    "R1": ("10k", "3V3", "EN", "EN pull-up"), "C1": ("1uF", "EN", "GND", "EN delay (Espressif HW guide)"),
    "C2": ("10uF", "3V3", "GND", "module bulk"), "C3": ("100nF", "3V3", "GND", "module decoupling"),
    # IMU
    "C4": ("100nF", "3V3", "GND", "IMU VDD"), "C5": ("100nF", "3V3", "GND", "IMU VDDIO"),
    # USB / charger / power path
    "R2": ("5.1k", "CC1", "GND", "USB-C sink (Rd)"), "R3": ("5.1k", "CC2", "GND", "USB-C sink (Rd)"),
    "C6": ("4.7uF", "VBUS", "GND", "charger input"), "C7": ("4.7uF", "VBAT", "GND", "charger output"),
    "R4": ("4.7k", "PROG", "GND", "charge current = 1000 V / R (kOhm) mA -> 213 mA"),
    "R5": ("100k", "VBUS", "GND", "Q1 gate pull-down (AN1149)"),
    "C8": ("1uF", "VSYS", "GND", "LDO input"), "C9": ("1uF", "3V3", "GND", "LDO output"),
    "R6": ("1M", "VBAT", "VBAT_ADC", "battery divider top"), "R7": ("1M", "VBAT_ADC", "GND", "battery divider bottom"),
    "C10": ("100nF", "VBAT_ADC", "GND", "ADC hold"),
    "R8": ("100k", "VBUS", "VBUS_DET", "USB sense top"), "R9": ("100k", "VBUS_DET", "GND", "USB sense bottom"),
    "R10": ("10k", "3V3", "CHG_STAT", "charge-status pull-up (with D2)"),
    # display
    "C11": ("1uF", "3V3", "GND", "display VCC"),
    "R11": ("24R", "LCD_BL_SW", "LCD_BL", "backlight LED current: 12.5 mA typ, <= 19.6 mA worst (LED max 20 mA, E13)"),
    "R12": ("100k", "3V3", "LCD_BL_PWM", "backlight off by default (PWM low = on)"),
}

# Known, reasoned deviations: check.py reports them with the reason instead of failing
WAIVERS = {
    ("J2", "7 VDD"): "3V3 rail up to 3.37 V (RT9080 +2 %) vs the panel's 3.3 V operating max (+2 %); abs max is "
                     "4.6 V [DS]; ST7789 panels commonly run from 3.3 V rails [A]. Measure on the first board",
}

POWER_NETS = {  # nominal range (V): min, max  [USB 2.0: 4.75-5.25 V]
    "VBUS": (0.0, 5.25), "VSYS": (3.0, 5.0), "VBAT": (3.0, 4.2), "3V3": (3.23, 3.37), "GND": (0.0, 0.0),
}
DIVIDERS = {  # net: (top net, bottom net, R top, R bottom)
    "VBAT_ADC": ("VBAT", "GND", 1e6, 1e6), "VBUS_DET": ("VBUS", "GND", 100e3, 100e3),
}
PULLUPS = {"KEY1": "internal", "KEY2": "internal", "BOOT": "internal"}   # ESP32 internal pull-ups

# ESP32-S3 pin rules [DS: ESP32-S3 datasheet / hardware design guidelines]
STRAPPING = {0, 3, 45, 46}
USB_PINS = {19, 20}
ADC1 = set(range(1, 11))          # GPIO1..10 (ADC2 is shared with the radio)
RTC_GPIO = set(range(0, 22))      # deep-sleep wake sources (ext0/ext1)
WAKE_NETS = {"IMU_INT2", "KEY1"}  # must be RTC GPIOs

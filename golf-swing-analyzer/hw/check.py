"""Design-rule checks for the clip unit's electronics (design.py), plus BOM, netlist and
schematic sheets.

    python check.py          # checks -> out/check_report.md, out/bom.csv, out/netlist.csv, out/sch_*.png

Checks (an "electrical rule check" for what a schematic tool would not catch on its own):
  E1 connectivity       every used pin on a net with >= 2 pins; NC pins unconnected
  E2 drivers            at most one output / source per net (VBAT: charger + cell by design)
  E3 supply ranges      every power input sees a voltage inside its rating
  E4 voltage limits     no pin sees more than its absolute maximum (worst-case net voltage)
  E5 drive current      outputs can supply what the net draws
  E6 decoupling         every IC supply net has a capacitor to GND
  E7 ESP32-S3 pin rules no strapping pins for signals, USB pins for USB, battery ADC on ADC1,
                        wake sources on RTC GPIOs
  E8 USB-C sink         5.1 k Rd on CC1 and CC2
  E9 reset              EN has an RC (pull-up + capacitor)
  E10 charger           charge current <= 1C of the cell and fits a 500 mA USB port with the system load
  E11 power path        DC states (USB + battery, battery only, USB only): load fed, no back-feed,
                        LDO in range, lowest battery voltage that keeps 3V3 >= 3.0 V at peak load
  E12 standby budget    deep-sleep current and shelf time
"""
from __future__ import annotations

import csv
import sys
from collections import defaultdict
from pathlib import Path

import design as D

OUT = Path(__file__).resolve().parent / "out"

# ---------------------------------------------------------------- assumptions for E10-E12 [A]
BAT_MAH = 250
SYS_PEAK_A = 0.50          # ESP32-S3 RF calibration burst + display + IMU
SYS_TYP_A = 0.040
D1_VF = 0.35               # Schottky at ~0.1-0.5 A
Q1_RDS = 0.10              # ohm, P-MOSFET at Vgs = -3 V
Q1_VTH = -1.0              # V (worst case)
LDO_RDO = 0.36 / 0.6       # dropout resistance from 360 mV at 600 mA [DS: JLC listing]
STANDBY_UA = {             # deep sleep, display off, IMU wake-on-motion
    "ESP32-S3 deep sleep (RTC GPIO wake)": 8.0,
    "LDO RT9080 quiescent": 2.0,
    "IMU wake-on-motion, accel LPM1 15 Hz (interpolated, DS14623 Table 4) [DS/A]": 7.5,
    "display panel in sleep (ER-TFT1.14-2 Sleep_In, typ) [DS]": 15.0,
    "charger VBAT pin with VDD absent": 2.0,
    "Schottky D1 reverse leakage at 4.2 V": 1.0,
}


def parts_all():
    parts = dict(D.PARTS)
    for ref, (val, a, b, note) in D.PASSIVES.items():
        parts[ref] = dict(value=val, mpn=f"{'C' if ref[0] == 'C' else 'R'} 0402 {val}", maker="any",
                          pkg="0402" if not val.endswith("uF") or val in ("1uF",) else "0603",
                          sheet=_sheet_for(a, b), src="-", note=note,
                          pins=[D.P("1", "pas", a), D.P("2", "pas", b)])
    return parts


def _sheet_for(a, b):
    nets = {a, b}
    if nets & {"VBUS", "VBAT", "VSYS", "CC1", "CC2", "PROG", "VBAT_ADC", "VBUS_DET", "CHG_STAT"}:
        return "Power"
    if nets & {"EN"}:
        return "MCU"
    if any(n.startswith("LCD") for n in nets):
        return "Display & keys"
    return "MCU" if "3V3" in nets and "LCD" not in "".join(nets) else "Display & keys"


def build_nets(parts):
    nets = defaultdict(list)
    for ref, p in parts.items():
        for pin in p["pins"]:
            if pin["net"]:
                nets[pin["net"]].append((ref, pin))
    return nets


def net_vmax(net, nets, cache=None):
    cache = {} if cache is None else cache
    if net in cache:
        return cache[net]
    cache[net] = 3.37                      # provisional (breaks cycles)
    if net in D.POWER_NETS:
        v = D.POWER_NETS[net][1]
    elif net in D.DIVIDERS:
        top, bot, rt, rb = D.DIVIDERS[net]
        v = net_vmax(top, nets, cache) * rb / (rt + rb)
    else:
        v = 0.0
        for ref, pin in nets[net]:
            if pin["kind"] in ("out", "io", "pwr_out") and "voh" in pin:
                voh = pin["voh"]
                v = max(v, net_vmax(voh, nets, cache) if isinstance(voh, str) else voh)
        if v == 0.0:
            v = D.POWER_NETS["3V3"][1]     # undriven logic net: internal pull-up to 3V3
    cache[net] = v
    return v


def run_checks():
    parts = parts_all()
    nets = build_nets(parts)
    res = []

    def rep(code, ok, msg):
        res.append((code, ok, msg))

    # E1
    bad = []
    for ref, p in parts.items():
        for pin in p["pins"]:
            if pin["kind"] == "nc" and pin["net"]:
                bad.append(f"{ref}.{pin['name']} is NC but on {pin['net']}")
            if pin["kind"] != "nc" and not pin["net"]:
                bad.append(f"{ref}.{pin['name']} unconnected")
    for n, lst in nets.items():
        if len(lst) < 2:
            bad.append(f"net {n} has only {lst[0][0]}.{lst[0][1]['name']}")
    rep("E1", not bad, "; ".join(bad) or f"{len(nets)} nets, every used pin connected")

    # E2
    bad = []
    for n, lst in nets.items():
        drv = [f"{r}.{p['name']}" for r, p in lst if p["kind"] in ("out", "pwr_out")]
        if len(drv) > 1 and n != "VBAT":
            bad.append(f"{n}: {', '.join(drv)}")
    rep("E2", not bad, "; ".join(bad) or "one driver per net (VBAT: charger + cell, by design)")

    # E3 (operating range: vop_max if given, else vmax)
    bad, waived = [], []
    for ref, p in parts.items():
        for pin in p["pins"]:
            if pin["kind"] == "pwr_in":
                lo, hi = D.POWER_NETS.get(pin["net"], (None, None))
                if lo is None:
                    bad.append(f"{ref}.{pin['name']} on non-supply net {pin['net']}")
                    continue
                if pin["net"] == "VBUS":
                    lo = 4.75                       # only meaningful with USB attached
                vop = pin.get("vop_max", pin.get("vmax", 99))
                if hi > vop or lo < pin.get("vmin", -99):
                    msg = f"{ref}.{pin['name']} {lo}-{hi} V vs rating {pin.get('vmin')}-{vop} V"
                    w = getattr(D, "WAIVERS", {}).get((ref, pin["name"]))
                    (waived if w else bad).append(msg + (f" - WAIVED: {w}" if w else ""))
    rep("E3", not bad, "; ".join(bad) or "all supply inputs inside their ratings"
        + (f" (1 waiver: {'; '.join(waived)})" if len(waived) == 1 else
           f" ({len(waived)} waivers: {'; '.join(waived)})" if waived else ""))

    # E4
    bad = []
    cache = {}
    for n, lst in nets.items():
        v = net_vmax(n, nets, cache)
        for ref, pin in lst:
            if "vmax" in pin and v > pin["vmax"] + 1e-9:
                bad.append(f"{ref}.{pin['name']} sees {v:.2f} V on {n} (max {pin['vmax']} V)")
    rep("E4", not bad, "; ".join(bad) or "no pin above its absolute maximum")

    # E5
    bad = []
    for n, lst in nets.items():
        if n in D.POWER_NETS:
            continue
        load = sum(pin.get("iload", 0.0) for _, pin in lst)
        drivers = [(r, pin) for r, pin in lst if pin["kind"] in ("out", "io", "pwr_out") and "imax" in pin]
        if load > 0 and drivers and all(load > pin["imax"] for _, pin in drivers):
            r, pin = drivers[0]
            bad.append(f"{n}: load {load * 1000:.0f} mA > {r}.{pin['name']} {pin['imax'] * 1000:.0f} mA")
        if load > 0 and not drivers and not any(p["kind"] in ("pwr_out",) for _, p in lst):
            # a series resistor from a sourced net counts (e.g. backlight switch -> R11 -> LED)
            via = [b if a == n else a for r, (v, a, b, _) in D.PASSIVES.items()
                   if r.startswith("R") and n in (a, b)]
            fed = any(o in D.POWER_NETS or any(p["kind"] == "pwr_out" for _, p in nets[o]) for o in via)
            if not fed:
                bad.append(f"{n}: load {load * 1000:.0f} mA has no source")
    rep("E5", not bad, "; ".join(bad) or "every load has a source that can drive it")

    # E6
    caps = defaultdict(list)
    for ref, (val, a, b, note) in D.PASSIVES.items():
        if ref.startswith("C") and "GND" in (a, b):
            caps[a if b == "GND" else b].append(f"{ref} {val}")
    bad = []
    for ref, p in parts.items():
        if ref.startswith("U") or ref == "J2":
            for pin in p["pins"]:
                if pin["kind"] == "pwr_in" and not caps.get(pin["net"]):
                    bad.append(f"{ref}.{pin['name']} on {pin['net']}")
    rep("E6", not bad, "; ".join(bad) or "every IC supply net decoupled: "
        + ", ".join(f"{n}: {'+'.join(c)}" for n, c in caps.items() if n in ("3V3", "VSYS", "VBUS", "VBAT")))

    # E7
    bad = []
    for pin in D.PARTS["U1"]["pins"]:
        if not pin["name"].startswith("GPIO"):
            continue
        g = int(pin["name"][4:])
        n = pin["net"]
        if g in D.STRAPPING and n != "BOOT":
            bad.append(f"GPIO{g} is a strapping pin, used for {n}")
        if g in D.USB_PINS and not n.startswith("USB_"):
            bad.append(f"GPIO{g} is USB, used for {n}")
        if pin["kind"] == "analog" and g not in D.ADC1:
            bad.append(f"{n} on GPIO{g} is not ADC1")
        if n in D.WAKE_NETS and g not in D.RTC_GPIO:
            bad.append(f"{n} on GPIO{g} cannot wake from deep sleep")
    rep("E7", not bad, "; ".join(bad) or "no strapping pins for signals; USB on 19/20; VBAT on ADC1; wake on RTC GPIOs")

    # E8
    rd = {n: [r for r, (v, a, b, _) in D.PASSIVES.items() if v == "5.1k" and {a, b} == {n, "GND"}]
          for n in ("CC1", "CC2")}
    rep("E8", all(rd.values()), f"CC1 {rd['CC1']}, CC2 {rd['CC2']}")

    # E9
    pu = [r for r, (v, a, b, _) in D.PASSIVES.items() if {a, b} == {"EN", "3V3"}]
    cap = [r for r, (v, a, b, _) in D.PASSIVES.items() if r.startswith("C") and {a, b} == {"EN", "GND"}]
    rep("E9", bool(pu and cap), f"pull-up {pu}, capacitor {cap}")

    # E10
    rprog = float(D.PASSIVES["R4"][0].rstrip("k"))
    ichg = 1000 / rprog / 1000                       # A  [DS: MCP73831, I = 1000 V / R_PROG]
    usb_total = ichg + SYS_TYP_A
    ok = ichg <= BAT_MAH / 1000 and usb_total <= 0.5
    rep("E10", ok, f"charge {ichg * 1000:.0f} mA = {ichg / (BAT_MAH / 1000):.2f} C; from USB with the system "
        f"running {usb_total * 1000:.0f} mA (port 500 mA); full charge ~{BAT_MAH / (ichg * 1000) * 1.3:.1f} h")

    # E11 power path
    lines, ok = [], True
    # A: USB 5.0 V, battery 3.7 V
    vsys = 5.0 - D1_VF
    vgs = 5.0 - vsys
    q1_off = vgs > Q1_VTH
    back = 3.7 > vsys
    ok &= q1_off and not back and vsys <= 5.5
    lines.append(f"USB+battery: VSYS {vsys:.2f} V from USB, Q1 Vgs {vgs:+.2f} V -> {'off' if q1_off else 'ON (!)'}, "
                 f"battery {'back-fed (!)' if back else 'isolated'}")
    # B: battery only, 3.0-4.2 V
    vgs = 0.0 - 3.0
    q1_on = vgs < Q1_VTH
    vmin_bat = 3.0 + SYS_PEAK_A * (Q1_RDS + LDO_RDO)
    ok &= q1_on
    lines.append(f"battery only: Q1 Vgs {vgs:+.1f} V -> {'on' if q1_on else 'OFF (!)'}; 3V3 stays >= 3.0 V at "
                 f"{SYS_PEAK_A * 1000:.0f} mA peaks down to VBAT {vmin_bat:.2f} V (firmware cut-off 3.40 V)")
    # C: USB only (cell protection open)
    lines.append(f"USB only: VSYS {5.0 - D1_VF:.2f} V via D1 -> unit runs, charger output floats")
    rep("E11", ok, "; ".join(lines))

    # E12
    div = D.POWER_NETS["VBAT"][1] / 2e6 * 1e6
    tot = sum(STANDBY_UA.values()) + div
    days = BAT_MAH * 0.85 / (tot / 1000) / 24
    rep("E12", days >= 90, f"{tot:.1f} uA (battery divider {div:.1f} uA) -> {days:.0f} days; LiPo self-discharge "
        f"(~5 %/month) dominates")

    # E13 backlight LED current through R11 (3V3 -> Q2 -> R11 -> LEDA, cathode to GND in the panel)
    led = D.PARTS["J2"]["led"]
    if "R11" not in D.PASSIVES:
        rep("E13", False, "no series resistor R11: the backlight LED current is not limited")
        return parts, nets, res
    r = ohms(D.PASSIVES["R11"][0]) + Q1_RDS            # Q2 is the same MOSFET as Q1
    lo, hi = D.POWER_NETS["3V3"]
    i_max = (hi - led["vf"][0]) / r
    i_typ = ((lo + hi) / 2 - led["vf"][1]) / r
    i_min = max(0.0, (lo - led["vf"][2]) / r)
    rep("E13", i_max <= led["i_max"] and i_typ >= 0.5 * led["i_typ"],
        f"R11 {D.PASSIVES['R11'][0]}: {i_typ * 1000:.1f} mA typ, {i_min * 1000:.1f}-{i_max * 1000:.1f} mA over rail and "
        f"Vf spread (LED {led['i_typ'] * 1000:.0f} mA typ, {led['i_max'] * 1000:.0f} mA max); linear Vf model, "
        f"real minimum is higher because Vf falls with current")
    return parts, nets, res


def ohms(v: str) -> float:
    """'24R' -> 24, '4.7k' -> 4700, '1M' -> 1e6"""
    mult = {"R": 1.0, "k": 1e3, "M": 1e6}[v[-1]]
    return float(v[:-1]) * mult


# ---------------------------------------------------------------- outputs
def write_outputs(parts, nets, res):
    OUT.mkdir(exist_ok=True)
    with (OUT / "bom.csv").open("w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["refs", "qty", "value", "mpn", "maker", "lcsc", "package", "source", "note"])
        groups = defaultdict(list)
        for ref, p in parts.items():
            groups[(p["value"], p["mpn"], p.get("maker", ""), p.get("lcsc", ""), p["pkg"], p.get("src", ""))].append(ref)
        for (val, mpn, mk, lc, pkg, src), refs in sorted(groups.items(), key=lambda kv: kv[1][0]):
            notes = "; ".join(sorted({parts[r].get("note", "") for r in refs} - {""}))
            w.writerow([" ".join(sorted(refs, key=lambda r: (r[0], int("".join(c for c in r if c.isdigit()) or 0)))),
                        len(refs), val, mpn, mk, lc, pkg, src, notes])
    with (OUT / "netlist.csv").open("w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["net", "pins"])
        for n in sorted(nets):
            w.writerow([n, " ".join(f"{r}.{p['name'].split()[0]}" for r, p in nets[n])])
    nfail = sum(1 for _, ok, _ in res if not ok)
    md = [f"# Electronics design-rule check ({D.REV})", "", f"{len(res)} checks, {nfail} failed", "",
          "| Check | Result | Detail |", "|-------|--------|--------|"]
    md += [f"| {c} | {'PASS' if ok else '**FAIL**'} | {m} |" for c, ok, m in res]
    md += ["", "Standby budget (uA): " + ", ".join(f"{k} {v}" for k, v in STANDBY_UA.items())]
    (OUT / "check_report.md").write_text("\n".join(md) + "\n", encoding="utf-8")


def draw(parts, nets):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    def col(n):
        return "#c0392b" if n in D.POWER_NETS and n != "GND" else ("#222222" if n == "GND" else "#1f5fa8")

    sheets = defaultdict(list)
    for ref, p in parts.items():
        sheets[p["sheet"]].append(ref)
    for sheet, refs in sheets.items():
        ics = [r for r in refs if r[0] in "UJBQDS" or r.startswith("TP")]
        pas = [r for r in refs if r not in ics]
        fig, ax = plt.subplots(figsize=(16, 10))
        ax.set_xlim(0, 160); ax.set_ylim(0, 100); ax.axis("off")
        ax.set_title(f"GolfSense clip unit {D.REV} - sheet: {sheet}   (net-label schematic; same net name = connected)",
                     fontsize=12, loc="left")
        x, y, colw = 4, 94, 52
        for ref in sorted(ics, key=lambda r: -len(parts[r]["pins"])):
            p = parts[ref]
            pins = p["pins"]
            half = (len(pins) + 1) // 2
            left, right = pins[:half], pins[half:]
            h = max(len(left), len(right), 1) * 2.4 + 3
            if y - h < 4:
                x += colw; y = 94
            bx, bw = x + 12, 18
            ax.add_patch(plt.Rectangle((bx, y - h), bw, h, fill=False, lw=1.3))
            ax.text(bx + bw / 2, y + 0.8, f"{ref}  {p['value']}", ha="center", fontsize=7.5, weight="bold")
            ax.text(bx + bw / 2, y - h - 1.6, p["mpn"], ha="center", fontsize=6.5, color="#555")
            for i, pin in enumerate(left):
                py = y - 2.5 - i * 2.4
                ax.plot([bx - 3, bx], [py, py], color="#333", lw=0.8)
                ax.text(bx + 0.5, py, pin["name"], va="center", fontsize=6.2)
                ax.text(bx - 3.4, py, pin["net"] or "NC", va="center", ha="right", fontsize=6.6,
                        color=col(pin["net"]) if pin["net"] else "#999")
            for i, pin in enumerate(right):
                py = y - 2.5 - i * 2.4
                ax.plot([bx + bw, bx + bw + 3], [py, py], color="#333", lw=0.8)
                ax.text(bx + bw - 0.5, py, pin["name"], va="center", ha="right", fontsize=6.2)
                ax.text(bx + bw + 3.4, py, pin["net"] or "NC", va="center", fontsize=6.6,
                        color=col(pin["net"]) if pin["net"] else "#999")
            y -= h + 6
        # passives as a compact list of two-terminal parts
        px, py = 112 if x < 100 else x + colw, 94
        ax.text(px, py + 1.5, "Passives", fontsize=9, weight="bold")
        for ref in sorted(pas, key=lambda r: (r[0], int(r[1:]))):
            val, a, b, note = D.PASSIVES[ref]
            py -= 2.6
            ax.text(px, py, f"{ref:<4} {val:<6}", fontsize=7, family="monospace")
            ax.text(px + 13, py, a, fontsize=7, color=col(a))
            ax.text(px + 21, py, "-", fontsize=7)
            ax.text(px + 22.5, py, b, fontsize=7, color=col(b))
            ax.text(px + 31, py, note[:34], fontsize=6, color="#666")
        fig.savefig(OUT / f"sch_{sheet.split()[0].lower()}.png", dpi=130, bbox_inches="tight")
        plt.close(fig)


def main():
    parts, nets, res = run_checks()
    for c, ok, m in res:
        print(f"{c:<4} {'PASS' if ok else 'FAIL'}  {m}")
    write_outputs(parts, nets, res)
    draw(parts, nets)
    nfail = sum(1 for _, ok, _ in res if not ok)
    print(f"{len(res)} checks, {nfail} failed -> {OUT}")
    return nfail


if __name__ == "__main__":
    sys.exit(1 if main() else 0)

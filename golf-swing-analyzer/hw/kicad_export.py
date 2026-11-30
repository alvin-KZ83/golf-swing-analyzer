"""Export the clip unit's electronics (design.py) to a KiCad schematic and check it.

    python kicad_export.py      # -> hw/kicad/golfsense.kicad_sch + .kicad_pro, then the check

The schematic is one A2 sheet in three areas (Power, MCU, Display & keys). Every part is a
block symbol, and every pin ends in a net label (same name = connected), as in the PNG
sheets. Unused pins carry no-connect flags; PWR_FLAGs mark GND, VSYS and VBUS so KiCad's ERC
knows they are driven. Footprints are KiCad-library suggestions (FOOTPRINTS below).
If kicad-cli is installed, KiCad's own ERC and netlist export are run and compared too.

Pin numbers:
  * SOT parts, passives, switches, battery, MOSFETs and diodes use their pad numbers.
  * The USB-C receptacle is split into its 16-pin pads (A1...B12, S1) to match KiCad's
    HRO TYPE-C-31-M-12 footprint.
  * The IMU (LGA-14) and the display FPC use the pin numbers in design.py: the display's from
    its datasheet; the IMU's match KiCad's LSM6DSM symbol but are still to verify (docs/05 R-P3).
  * The ESP32-S3 module uses its pad numbers (ESP32_PAD_GPIO): all 65 pads, the GND pads stacked
    behind one pin, unused IOs flagged no-connect. Footprint RF_Module:ESP32-S2-MINI-1 (same
    land pattern; the one KiCad's own ESP32-S3-MINI-1 symbol uses).

The check re-reads the written file and rebuilds connectivity from label and pin positions,
then compares it net by net with design.py.
"""
from __future__ import annotations

import copy
import json
import re
import sys
import uuid
from collections import defaultdict
from pathlib import Path

from kiutils.items.common import Effects, Fill, Font, Justify, Position, Property, Stroke
from kiutils.items.schitems import (HierarchicalSheetInstance, LocalLabel, NoConnect, SchematicSymbol,
                                    SymbolProjectInstance, SymbolProjectPath, Text)
from kiutils.items.syitems import SyRect
from kiutils.schematic import Schematic
from kiutils.symbol import Symbol, SymbolLib, SymbolPin

import design as D

OUT = Path(__file__).resolve().parent / "kicad"
PROJECT = "golfsense"
G = 2.54                       # pin pitch
LIB = "golfsense"

FOOTPRINTS = {
    # S2-MINI-1 and S3-MINI-1 share the 65-pad land pattern; KiCad's own RF_Module:ESP32-S3-MINI-1
    # symbol uses this footprint (KiCad 10 has no separately named S3 footprint)
    "U1": "RF_Module:ESP32-S2-MINI-1",
    "U2": "Package_LGA:LGA-14_3x2.5mm_P0.5mm_LayoutBorder3x4y",
    "U3": "Package_TO_SOT_SMD:TSOT-23-5",
    "U4": "Package_TO_SOT_SMD:SOT-23-5",
    "U5": "Package_TO_SOT_SMD:SOT-23-6",
    "Q1": "Package_TO_SOT_SMD:SOT-23", "Q2": "Package_TO_SOT_SMD:SOT-23",
    "D1": "Diode_SMD:D_SOD-123F", "D2": "Package_TO_SOT_SMD:SOT-23",
    "J1": "Connector_USB:USB_C_Receptacle_HRO_TYPE-C-31-M-12",
    "J2": "Connector_FFC-FPC:Hirose_FH12-8S-0.5SH_1x08-1MP_P0.50mm_Horizontal",
    "BT1": "Connector_JST:JST_SH_SM02B-SRSS-TB_1x02-1MP_P1.00mm_Horizontal",
    "SW1": "Button_Switch_SMD:SW_SPST_TL3342", "SW2": "Button_Switch_SMD:SW_SPST_EVQP7C",
    "TP1": "TestPoint:TestPoint_Pad_D1.0mm", "TP2": "TestPoint:TestPoint_Pad_D1.0mm",
}
# pad numbers for parts whose design.py pin names do not start with the pad number
PADS = {
    "Q1": {"G": "1", "S": "2", "D": "3"}, "Q2": {"G": "1", "S": "2", "D": "3"},
    "D1": {"K": "1", "A": "2"},                       # KiCad diode footprints: pad 1 = cathode
    "D2": {"A": "1", "K": "3"},                       # BAT54 (SOT-23): 1 anode, 3 cathode
    "BT1": {"+": "1", "-": "2"},
}
# ESP32-S3-MINI-1 module pads -> GPIO (Espressif ESP32-S3-MINI-1/1U datasheet, pin definitions;
# cross-checked against KiCad's RF_Module:ESP32-S3-MINI-1 symbol by sim/tests/test_kicad.py).
# Pads 23/24 are GPIO19/20 = USB D-/D+, 39/40 are GPIO43/44 = U0TXD/U0RXD. On the N4R2 (in-package
# PSRAM) GPIO26 is the PSRAM chip select: unused here.
ESP32_PAD_GPIO = {**{4 + n: f"GPIO{n}" for n in range(19)}, 23: "GPIO19", 24: "GPIO20", 25: "GPIO21",
                  26: "GPIO26", 27: "GPIO47", 28: "GPIO33", 29: "GPIO34", 30: "GPIO48",
                  **{31 + i: f"GPIO{35 + i}" for i in range(8)}, 39: "GPIO43", 40: "GPIO44",
                  41: "GPIO45", 44: "GPIO46", 3: "3V3", 45: "EN",
                  **{pad: "GND" for pad in (1, 2, 42, 43, *range(46, 66))}}
USB_C_SPLIT = {  # design pin -> HRO TYPE-C-31-M-12 pads
    "A4B9 VBUS": ["A4", "A9", "B4", "B9"], "A1B12 GND": ["A1", "A12", "B1", "B12"], "SHELL": ["S1"],
    "A5 CC1": ["A5"], "B5 CC2": ["B5"], "A6B6 D+": ["A6", "B6"], "A7B7 D-": ["A7", "B7"],
    "A8 SBU1": ["A8"], "B8 SBU2": ["B8"],
}
ETYPE = {"pwr_in": "power_in", "pwr_out": "power_out", "gnd": "power_in", "in": "input", "out": "output",
         "io": "bidirectional", "od": "open_collector", "analog": "input", "pas": "passive", "nc": "no_connect"}
# KiCad convention: connector pads and battery terminals are passive; the net gets a PWR_FLAG instead.
# (design.py keeps them as sources for its own power checks.) KiCad ERC v0.4 found 4 power-output clashes.
KICAD_ETYPE = {("J1", "A4B9 VBUS"): "passive", ("BT1", "+"): "passive"}
PWR_FLAG_NETS = ("GND", "VSYS", "VBUS")
AREAS = {"Power": (25.4, 50.8), "MCU": (215.9, 50.8), "Display & keys": (406.4, 50.8)}


def uid() -> str:
    return str(uuid.uuid4())


def eff(size=1.27, hide=False, justify=None) -> Effects:
    e = Effects(font=Font(width=size, height=size), hide=hide)
    if justify:
        e.justify = Justify(horizontally=justify)
    return e


def symbol_pins(ref: str, part: dict) -> list[dict]:
    """design pins -> symbol pins: dicts with number, name, etype, net, design (design pin name)."""
    out = []
    if ref == "U1":
        # every module pad: GND pads stacked behind one pin (first power_in, the rest passive, as in
        # KiCad's own symbol); pads not used by design.py are left unconnected (no-connect flags)
        by_name = {p["name"]: p for p in part["pins"]}
        for pad, gpio in sorted(ESP32_PAD_GPIO.items()):
            p = by_name.get(gpio)
            first = min(k for k, v in ESP32_PAD_GPIO.items() if v == gpio) == pad
            if p is None:
                out.append(dict(number=str(pad), name=gpio, etype="bidirectional", net=None, design=None))
            else:
                out.append(dict(number=str(pad), name=gpio, etype=ETYPE[p["kind"]] if first else "passive",
                                net=p["net"], design=p["name"], stack=not first))
        missing = set(by_name) - set(ESP32_PAD_GPIO.values())
        assert not missing, f"design.py U1 pins with no module pad: {missing}"
        return out
    for p in part["pins"]:
        if ref == "J1":
            for pad in USB_C_SPLIT[p["name"]]:
                out.append(dict(number=pad, name=p["name"].split()[-1],
                                etype=KICAD_ETYPE.get((ref, p["name"]), ETYPE[p["kind"]]), net=p["net"],
                                design=p["name"]))
            continue
        m = re.match(r"^(\d+)\s+(.*)$", p["name"])
        if ref in PADS:
            number, name = PADS[ref][p["name"]], p["name"]
        elif m:
            number, name = m.group(1), m.group(2)
        else:
            number, name = p["name"], p["name"]
        out.append(dict(number=number, name=name, etype=KICAD_ETYPE.get((ref, p["name"]), ETYPE[p["kind"]]),
                        net=p["net"], design=p["name"]))
    return out


def make_lib_symbol(name: str, pins: list[dict], two_pin_vertical=False) -> tuple[Symbol, dict]:
    """Block symbol; returns the symbol and pin connection points in symbol coordinates (y up)."""
    pts = {}
    sym_pins = []
    if two_pin_vertical:
        body = SyRect(start=Position(-1.27, 2.54), end=Position(1.27, -2.54),
                      stroke=Stroke(width=0.254), fill=Fill(type="background"))
        for p, (y, ang) in zip(pins, ((5.08, 270), (-5.08, 90))):
            sym_pins.append(SymbolPin(electricalType=p["etype"], position=Position(0, y, ang), length=2.54,
                                      name=p["name"], number=p["number"], nameEffects=eff(1.0),
                                      numberEffects=eff(1.0)))
            pts[p["number"]] = (0.0, y)
    else:
        rowpins = [p for p in pins if not p.get("stack")]   # stacked pins share their first pin's row
        half = (len(rowpins) + 1) // 2
        left, right = rowpins[:half], rowpins[half:]
        rows = max(len(left), len(right), 1)
        longest = max(len(p["name"]) for p in pins)
        w2 = max(2, -(-longest * 1.3 // G)) * G          # half width, on the 2.54 grid
        top = (rows - 1) / 2 * G
        top = round(top / 1.27) * 1.27
        body = SyRect(start=Position(-w2, top + G), end=Position(w2, top - rows * G),
                      stroke=Stroke(width=0.254), fill=Fill(type="background"))
        where = {}
        for side, lst in ((-1, left), (1, right)):
            for i, p in enumerate(lst):
                where[p["number"]] = (side * (w2 + G), top - i * G, 0 if side < 0 else 180)
        for p in pins:
            if p.get("stack"):
                p0 = next(q for q in rowpins if q["name"] == p["name"])
                x, y, ang = where[p0["number"]]
            else:
                x, y, ang = where[p["number"]]
            sym_pins.append(SymbolPin(electricalType=p["etype"], position=Position(x, y, ang),
                                      length=G, name=p["name"], number=p["number"],
                                      nameEffects=eff(1.0), numberEffects=eff(1.0)))
            pts[p["number"]] = (x, y)
    sym = Symbol(libraryNickname=LIB, entryName=name, inBom=True, onBoard=True,
                 properties=[Property(key="Reference", value="U", id=0, effects=eff()),
                             Property(key="Value", value=name, id=1, effects=eff()),
                             Property(key="Footprint", value="", id=2, effects=eff(hide=True)),
                             Property(key="Datasheet", value="", id=3, effects=eff(hide=True))])
    sym.units = [Symbol(entryName=name, unitId=0, styleId=1, graphicItems=[body]),
                 Symbol(entryName=name, unitId=1, styleId=1, pins=sym_pins)]
    return sym, pts


def pwr_flag_symbol() -> Symbol:
    s = Symbol(libraryNickname=LIB, entryName="PWR_FLAG", isPower=True, inBom=False, onBoard=True,
               properties=[Property(key="Reference", value="#FLG", id=0, effects=eff(hide=True)),
                           Property(key="Value", value="PWR_FLAG", id=1, effects=eff())])
    s.units = [Symbol(entryName="PWR_FLAG", unitId=0, styleId=1,
                      graphicItems=[SyRect(start=Position(-1.27, 1.27), end=Position(1.27, 3.81),
                                           stroke=Stroke(width=0.254), fill=Fill(type="none"))]),
               Symbol(entryName="PWR_FLAG", unitId=1, styleId=1,
                      pins=[SymbolPin(electricalType="power_out", position=Position(0, 0, 90), length=0,
                                      name="pwr", number="1", hide=True)])]
    return s


def build():
    sch = Schematic.create_new()
    sch.version = 20230121        # KiCad 7 format (kiutils' syntax); KiCad 8 opens and upgrades it
    sch.generator = "golfsense_kicad_export"
    sch.paper.paperSize = "A2"
    root = uid()
    sch.uuid = root
    sch.sheetInstances = [HierarchicalSheetInstance(instancePath="/", page="1")]
    placed = []          # (ref, part, pins, pts, X, Y)
    lib = {}

    parts = dict(D.PARTS)
    passives = {ref: dict(value=v, mpn=f"{v}", pins=[D.P("1", "pas", a), D.P("2", "pas", b)],
                          sheet=_area_of(a, b), note=note) for ref, (v, a, b, note) in D.PASSIVES.items()}
    cursor = {k: [x, y] for k, (x, y) in AREAS.items()}
    colw = 95.0
    for ref in sorted(parts, key=lambda r: -len(parts[r]["pins"])):
        p = parts[ref]
        pins = symbol_pins(ref, p)
        name = f"{ref}"
        sym, pts = make_lib_symbol(name, pins)
        lib[name] = sym
        area = p["sheet"]
        x0, y0 = AREAS[area]
        h = (max((len(pins) + 1) // 2, 1) + 3) * G
        cx, cy = cursor[area]
        if cy + h > 400:
            cx += colw
            cy = y0
        X = round((cx + 30) / 2.54) * 2.54
        Y = round((cy + h / 2) / 2.54) * 2.54
        placed.append((ref, p, pins, pts, X, Y))
        cursor[area] = [cx, cy + h + 10]
    for r in ("R", "C"):
        sym, _ = make_lib_symbol(r, [dict(number="1", name="~", etype="passive"),
                                     dict(number="2", name="~", etype="passive")], two_pin_vertical=True)
        sym.properties[0].value = r
        lib[r] = sym
    # passives in rows under their area
    pcount = defaultdict(int)
    for ref in sorted(passives, key=lambda r: (r[0], int(r[1:]))):
        p = passives[ref]
        area = p["sheet"]
        x0, _ = AREAS[area]
        i = pcount[area]
        pcount[area] += 1
        X = round((x0 + 10 + (i % 9) * 20.32) / 2.54) * 2.54
        Y = round((330 + (i // 9) * 30.48) / 2.54) * 2.54
        pins = [dict(number="1", name="~", etype="passive", net=p["pins"][0]["net"], design="1"),
                dict(number="2", name="~", etype="passive", net=p["pins"][1]["net"], design="2")]
        placed.append((ref, p, pins, {"1": (0.0, 5.08), "2": (0.0, -5.08)}, X, Y))
    sch.libSymbols = list(lib.values()) + [pwr_flag_symbol()]

    labels, nocon = [], []
    for ref, p, pins, pts, X, Y in placed:
        is_pas = ref in passives
        name = ("R" if ref.startswith("R") else "C") if is_pas else ref
        props = [Property(key="Reference", value=ref, id=0, position=Position(X, Y - (6.35 if is_pas else 0) -
                                                                                (0 if is_pas else (len(pins) + 1) // 2 * G / 2 + 5.08)),
                          effects=eff()),
                 Property(key="Value", value=p["value"], id=1, position=Position(X + (2.54 if is_pas else 0),
                                                                                  Y + (0 if is_pas else (len(pins) + 1) // 2 * G / 2 + 5.08)),
                          effects=eff(1.0, justify="left" if is_pas else None)),
                 Property(key="Footprint", value=FOOTPRINTS.get(ref, _passive_fp(p["value"]) if is_pas else ""), id=2,
                          position=Position(X, Y), effects=eff(hide=True)),
                 Property(key="Datasheet", value="", id=3, position=Position(X, Y), effects=eff(hide=True)),
                 Property(key="MPN", value=p.get("mpn", ""), id=4, position=Position(X, Y), effects=eff(hide=True))]
        if p.get("lcsc"):
            props.append(Property(key="LCSC", value=p["lcsc"], id=5, position=Position(X, Y), effects=eff(hide=True)))
        ss = SchematicSymbol(libraryNickname=LIB, entryName=name, position=Position(X, Y, 0), unit=1,
                             inBom=not ref.startswith("TP"), onBoard=True, uuid=uid(), properties=props,
                             pins={pn["number"]: uid() for pn in pins})
        ss.instances = [SymbolProjectInstance(name=PROJECT, paths=[SymbolProjectPath(sheetInstancePath=f"/{root}",
                                                                                       reference=ref, unit=1)])]
        sch.schematicSymbols.append(ss)
        done = set()
        for pn in pins:
            px, py = pts[pn["number"]]
            cx, cy = round(X + px, 2), round(Y - py, 2)
            if (cx, cy) in done:          # stacked pins: one label for the stack
                continue
            done.add((cx, cy))
            if pn["net"] is None:
                nocon.append(NoConnect(position=Position(cx, cy), uuid=uid()))
                continue
            if is_pas:
                ang, just = (90, "left") if py > 0 else (270, "right")
            else:
                ang, just = (180, "right") if px < 0 else (0, "left")
            labels.append(LocalLabel(text=pn["net"], position=Position(cx, cy, ang), effects=eff(justify=just),
                                     uuid=uid()))
    # PWR_FLAGs on nets driven only by passive pins (GND, VSYS, VBUS)
    for i, net in enumerate(PWR_FLAG_NETS):
        X, Y = 25.4 + i * 15.24, 25.4
        ss = SchematicSymbol(libraryNickname=LIB, entryName="PWR_FLAG", position=Position(X, Y, 0), unit=1,
                             inBom=False, onBoard=True, uuid=uid(),
                             properties=[Property(key="Reference", value=f"#FLG0{i + 1}", id=0,
                                                  position=Position(X, Y - 5), effects=eff(hide=True)),
                                         Property(key="Value", value="PWR_FLAG", id=1, position=Position(X, Y - 5.5),
                                                  effects=eff())],
                             pins={"1": uid()})
        ss.instances = [SymbolProjectInstance(name=PROJECT, paths=[SymbolProjectPath(sheetInstancePath=f"/{root}",
                                                                                       reference=f"#FLG0{i + 1}", unit=1)])]
        sch.schematicSymbols.append(ss)
        labels.append(LocalLabel(text=net, position=Position(X, Y, 270), effects=eff(justify="right"), uuid=uid()))
    sch.labels = labels
    sch.noConnects = nocon
    for area, (x, y) in AREAS.items():
        sch.texts.append(Text(text=area, position=Position(x, y - 12.7), effects=eff(3.0), uuid=uid()))
    sch.texts.append(Text(text=f"GolfSense clip unit {D.REV}: generated from hw/design.py by hw/kicad_export.py. "
                               "U1 pin numbers are ESP32-S3-MINI-1 pads (GND pads stacked). "
                               "J2 pinout from the ER-TFT1.14-2 datasheet; U2 pinout to verify (docs/05 R-P3).",
                          position=Position(25.4, 410), effects=eff(1.5), uuid=uid()))
    # KiCad's parser requires the angle in (at x y angle) for properties and texts; kiutils omits it when None
    for ss in sch.schematicSymbols:
        for pr in ss.properties:
            if pr.position.angle is None:
                pr.position.angle = 0
    for t in sch.texts:
        if t.position.angle is None:
            t.position.angle = 0
    return sch


def _area_of(a, b):
    nets = {a, b}
    if nets & {"VBUS", "VBAT", "VSYS", "CC1", "CC2", "PROG", "VBAT_ADC", "VBUS_DET", "CHG_STAT"}:
        return "Power"
    if any(n.startswith("LCD") for n in nets):
        return "Display & keys"
    return "MCU"


def _passive_fp(value):
    big = value in ("10uF", "4.7uF")
    if value.endswith("F"):
        return "Capacitor_SMD:C_0603_1608Metric" if big else "Capacitor_SMD:C_0402_1005Metric"
    return "Resistor_SMD:R_0402_1005Metric"


# ---------------------------------------------------------------- check
def check(path: Path) -> list[str]:
    sch = Schematic.from_file(str(path))
    lib = {s.entryName: s for s in sch.libSymbols}
    pin_xy = {}       # (ref, number) -> (x, y)
    for ss in sch.schematicSymbols:
        ref = next(p.value for p in ss.properties if p.key == "Reference")
        sym = lib[ss.entryName]
        for unit in sym.units:
            for pin in unit.pins:
                x = ss.position.X + pin.position.X
                y = ss.position.Y - pin.position.Y
                pin_xy[(ref, pin.number)] = (round(x, 2), round(y, 2))
    at = defaultdict(set)
    for lab in sch.labels:
        at[(round(lab.position.X, 2), round(lab.position.Y, 2))].add(lab.text)
    nc_pts = {(round(n.position.X, 2), round(n.position.Y, 2)) for n in sch.noConnects}
    nets = defaultdict(set)
    problems = []
    for key, xy in pin_xy.items():
        names = at.get(xy, set())
        if len(names) > 1:
            problems.append(f"{key} has two labels {names}")
        if names:
            nets[next(iter(names))].add(key)
        elif xy not in nc_pts and not key[0].startswith("#FLG"):
            problems.append(f"{key} has no label and no no-connect")
    exp = expected_nets()       # from design.py
    got ={n: {k for k in s if not k[0].startswith("#FLG")} for n, s in nets.items()}
    for n in sorted(set(exp) | set(got)):
        if exp.get(n, set()) != got.get(n, set()):
            problems.append(f"net {n}: missing {sorted(exp.get(n, set()) - got.get(n, set()))}, "
                            f"extra {sorted(got.get(n, set()) - exp.get(n, set()))}")
    for net in PWR_FLAG_NETS:
        if not any(k[0].startswith("#FLG") for k in nets.get(net, set())):
            problems.append(f"PWR_FLAG missing on {net}")
    print(f"re-read {path.name}: {len(sch.schematicSymbols)} symbols, {len(sch.labels)} labels, "
          f"{len(sch.noConnects)} no-connects, {len(got)} nets")
    return problems


def find_kicad_cli() -> Path | None:
    import glob
    import os
    import shutil
    cands = [os.environ.get("KICAD_CLI"), shutil.which("kicad-cli")]
    for root in (os.environ.get("LOCALAPPDATA", "") + r"\Programs\KiCad", r"C:\Program Files\KiCad"):
        cands += sorted(glob.glob(root + r"\*\bin\kicad-cli.exe"), reverse=True)
    return next((Path(c) for c in cands if c and Path(c).exists()), None)


def expected_nets() -> dict[str, set]:
    exp = defaultdict(set)
    for ref, p in D.PARTS.items():
        for sp in symbol_pins(ref, p):
            if sp["net"]:
                exp[sp["net"]].add((ref, sp["number"]))
    for ref, (v, a, b, _) in D.PASSIVES.items():
        exp[a].add((ref, "1"))
        exp[b].add((ref, "2"))
    return exp


def kicad_checks(path: Path, cli: Path) -> list[str]:
    """KiCad's own tools: ERC (all severities), its netlist vs design.py, and the ESP32 pad table vs
    KiCad's RF_Module:ESP32-S3-MINI-1 library symbol."""
    import subprocess
    import tempfile
    problems = []
    with tempfile.TemporaryDirectory() as td:
        erc, net = Path(td) / "erc.json", Path(td) / "golfsense.net"
        subprocess.run([str(cli), "sch", "erc", "--format", "json", "--severity-all", "-o", str(erc), str(path)],
                       check=True, capture_output=True)
        viol = [v for s in json.loads(erc.read_text())["sheets"] for v in s["violations"]]
        for v in viol:
            problems.append(f"KiCad ERC {v['severity']} {v['type']}: "
                            + " | ".join(i["description"] for i in v["items"]))
        subprocess.run([str(cli), "sch", "export", "netlist", "--format", "kicadsexpr", "-o", str(net), str(path)],
                       check=True, capture_output=True)
        text = net.read_text(encoding="utf-8")
    got = defaultdict(set)
    for m in re.finditer(r'\(net\s+\(code\s+"?\d+"?\)\s+\(name\s+"([^"]*)"\)(.*?)(?=\(net\s+\(code|\Z)', text, re.S):
        name = m.group(1)
        if name.startswith("unconnected-"):
            continue
        for r, pin in re.findall(r'\(node\s+\(ref\s+"([^"]+)"\)\s+\(pin\s+"([^"]+)"\)', m.group(2)):
            if not r.startswith("#FLG"):
                got[name.lstrip("/")].add((r, pin))
    exp = expected_nets()
    for n in sorted(set(exp) | set(got)):
        if exp.get(n, set()) != got.get(n, set()):
            problems.append(f"KiCad netlist {n}: missing {sorted(exp.get(n, set()) - got.get(n, set()))}, "
                            f"extra {sorted(got.get(n, set()) - exp.get(n, set()))}")
    # ESP32 pad table vs KiCad's library symbol
    lib = cli.parent.parent / "share" / "kicad" / "symbols" / "RF_Module.kicad_sym"
    t = lib.read_text(encoding="utf-8")
    i = t.index('(symbol "ESP32-S3-MINI-1"')
    j = t.index('(symbol "', t.index('(symbol "ESP32-S3-MINI-1_1_1"') + 10)
    alias = {"USB_D-": "GPIO19", "USB_D+": "GPIO20", "TXD0": "GPIO43", "RXD0": "GPIO44"}
    kpads = {int(num): alias.get(nm, re.sub(r"^IO(\d+)$", r"GPIO\1", nm))
             for nm, num in re.findall(r'\(pin \w+ \w+.*?\(name "([^"]*)".*?\(number "([^"]*)"', t[i:j], re.S)}
    if kpads != ESP32_PAD_GPIO:
        diff = {k: (ESP32_PAD_GPIO.get(k), kpads.get(k)) for k in set(kpads) | set(ESP32_PAD_GPIO)
                if ESP32_PAD_GPIO.get(k) != kpads.get(k)}
        problems.append(f"ESP32 pad table differs from KiCad's symbol (ours, KiCad's): {diff}")
    print(f"KiCad {cli.parent.parent.name}: ERC {len(viol)} violations; netlist {len(got)} nets; "
          f"ESP32 pads {'match' if kpads == ESP32_PAD_GPIO else 'DIFFER'} ({len(kpads)})")
    return problems


def preview(path: Path) -> list[str]:
    """Render the written schematic (from the file) to PNG and check that no two symbols,
    including their pin labels, overlap."""
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    sch = Schematic.from_file(str(path))
    lib = {s.entryName: s for s in sch.libSymbols}
    fig, ax = plt.subplots(figsize=(23.4, 16.5))   # A2
    ax.set_xlim(0, 594); ax.set_ylim(420, 0); ax.set_aspect("equal"); ax.axis("off")
    ax.add_patch(plt.Rectangle((5, 5), 584, 410, fill=False, lw=0.8, ec="#888"))
    labels_at = defaultdict(list)
    for lab in sch.labels:
        labels_at[(round(lab.position.X, 2), round(lab.position.Y, 2))].append(lab)
    boxes = []
    for ss in sch.schematicSymbols:
        ref = next(p.value for p in ss.properties if p.key == "Reference")
        val = next(p.value for p in ss.properties if p.key == "Value")
        sym = lib[ss.entryName]
        xs, ys = [], []
        for unit in sym.units:
            for g in unit.graphicItems:
                if isinstance(g, SyRect):
                    x0, y0 = ss.position.X + g.start.X, ss.position.Y - g.start.Y
                    x1, y1 = ss.position.X + g.end.X, ss.position.Y - g.end.Y
                    ax.add_patch(plt.Rectangle((min(x0, x1), min(y0, y1)), abs(x1 - x0), abs(y1 - y0),
                                               fill=True, fc="#fffbe6", ec="#8b1a1a", lw=0.8))
                    xs += [x0, x1]; ys += [y0, y1]
            for pin in unit.pins:
                px, py = ss.position.X + pin.position.X, ss.position.Y - pin.position.Y
                ang = pin.position.angle or 0
                dx = {0: 1, 180: -1}.get(ang, 0) * pin.length
                dy = {90: -1, 270: 1}.get(ang, 0) * pin.length
                ax.plot([px, px + dx], [py, py + dy], color="#8b1a1a", lw=0.6)
                if pin.name not in ("~", "pwr"):
                    ax.text(px + dx + (0.6 if dx > 0 else -0.6), py, pin.name, fontsize=3.2, va="center",
                            ha="left" if dx > 0 else "right", color="#555")
                xs.append(px); ys.append(py)
                for lab in labels_at.get((round(px, 2), round(py, 2)), []):
                    la = lab.position.angle or 0
                    tl = len(lab.text) * 1.0 + 1.0
                    ex = {0: tl, 180: -tl}.get(la, 0)
                    ey = {90: -tl, 270: tl}.get(la, 0)
                    ax.text(px + ex / max(tl, 1) * 0.5, py + ey / max(tl, 1) * 0.5, lab.text, fontsize=3.6,
                            color="#1f5fa8", ha="left" if ex > 0 else ("right" if ex < 0 else "center"),
                            va="center" if not ey else ("bottom" if ey < 0 else "top"),
                            rotation=90 if ey else 0)
                    xs.append(px + ex); ys.append(py + ey)
        if xs:
            boxes.append((ref, min(xs), min(ys), max(xs), max(ys)))
            ax.text((min(xs) + max(xs)) / 2, min(ys) - 1.5, f"{ref}" + ("" if ref.startswith("#") else f"  {val}"),
                    fontsize=4.2, ha="center", weight="bold")
    for n in sch.noConnects:
        ax.plot([n.position.X - 0.8, n.position.X + 0.8], [n.position.Y - 0.8, n.position.Y + 0.8], color="#1a6e1a", lw=0.7)
        ax.plot([n.position.X - 0.8, n.position.X + 0.8], [n.position.Y + 0.8, n.position.Y - 0.8], color="#1a6e1a", lw=0.7)
    for t in sch.texts:
        ax.text(t.position.X, t.position.Y, t.text, fontsize=7 if len(t.text) < 30 else 4.5, weight="bold" if len(t.text) < 30 else None)
    fig.savefig(OUT / f"{PROJECT}_preview.png", dpi=170, bbox_inches="tight")
    plt.close(fig)
    clashes = []
    for i, a in enumerate(boxes):
        for b in boxes[i + 1:]:
            if a[1] < b[3] and b[1] < a[3] and a[2] < b[4] and b[2] < a[4]:
                clashes.append(f"{a[0]} overlaps {b[0]}")
        if a[3] > 589 or a[4] > 415 or a[1] < 5 or a[2] < 5:
            clashes.append(f"{a[0]} outside the A2 frame")
    return clashes


def main():
    OUT.mkdir(exist_ok=True)
    sch = build()
    path = OUT / f"{PROJECT}.kicad_sch"
    sch.to_file(str(path))
    # the same symbols as a project library, registered in the project's sym-lib-table
    lib = SymbolLib(version=20220914, generator="golfsense_kicad_export")
    for s in sch.libSymbols:
        c = copy.deepcopy(s)
        c.libraryNickname = None
        lib.symbols.append(c)
    lib.to_file(str(OUT / f"{LIB}.kicad_sym"))
    (OUT / "sym-lib-table").write_text(
        "(sym_lib_table\n  (version 7)\n"
        f'  (lib (name "{LIB}")(type "KiCad")(uri "${{KIPRJMOD}}/{LIB}.kicad_sym")(options "")'
        '(descr "GolfSense block symbols generated by hw/kicad_export.py"))\n)\n')
    (OUT / f"{PROJECT}.kicad_pro").write_text(json.dumps(
        {"meta": {"filename": f"{PROJECT}.kicad_pro", "version": 1},
         "schematic": {"page_layout_descr_file": ""}, "sheets": [[sch.uuid, ""]]}, indent=2))
    with (OUT / "footprints.csv").open("w") as f:
        f.write("ref,footprint\n")
        for ref in list(D.PARTS) + list(D.PASSIVES):
            fp = FOOTPRINTS.get(ref) or _passive_fp(D.PASSIVES[ref][0])
            f.write(f"{ref},{fp}\n")
    problems = check(path)
    problems += preview(path)
    cli = find_kicad_cli()
    if cli:
        problems += kicad_checks(path, cli)
    else:
        print("kicad-cli not found: KiCad's ERC and netlist check skipped")
    for p in problems:
        print("  PROBLEM", p)
    print(f"schematic vs design.py: {'MATCH' if not problems else f'{len(problems)} problems'} -> {path}")
    return len(problems)


if __name__ == "__main__":
    sys.exit(1 if main() else 0)

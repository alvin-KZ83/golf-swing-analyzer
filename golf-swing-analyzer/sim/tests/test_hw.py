"""Part 3 electronics: the design-rule check (hw/check.py) must pass on the current netlist,
and must still catch the two v0.2 pin-map bugs it found (regression for the checker)."""
import copy
import importlib
import sys
from pathlib import Path

HW = Path(__file__).resolve().parents[2] / "hw"
sys.path.insert(0, str(HW))
design = importlib.import_module("design")
check = importlib.import_module("check")


def test_current_design_passes_all_checks():
    _, _, res = check.run_checks()
    failed = [(c, m) for c, ok, m in res if not ok]
    assert not failed, failed


def test_checker_catches_v02_bugs():
    saved_parts, saved_pass = copy.deepcopy(design.PARTS), dict(design.PASSIVES)
    try:
        u1 = design.PARTS["U1"]["pins"]
        for p in u1:
            if p["name"] == "GPIO16":
                p["net"] = "LCD_BL"                  # backlight straight from a GPIO
        for p in design.PARTS["U4"]["pins"]:
            if p["name"] == "1 STAT":
                p["net"] = "CHG_STAT"                # charger STAT straight into a GPIO
        del design.PARTS["Q2"], design.PARTS["D2"]
        for r in ("R10", "R11", "R12"):
            del design.PASSIVES[r]
        _, _, res = check.run_checks()
        fails = {c for c, ok, _ in res if not ok}
        # E4: STAT at 5 V into a GPIO. The GPIO-driven backlight: v0.2 assumed a 30 mA backlight (E5);
        # the datasheet LED is 15 mA typ, which a GPIO could source, but nothing limits it -> E13
        assert {"E4", "E13"} <= fails
    finally:
        design.PARTS.clear(); design.PARTS.update(saved_parts)
        design.PASSIVES.clear(); design.PASSIVES.update(saved_pass)


def test_checker_catches_v03_backlight_resistor():
    """v0.3 sized R11 = 10 R for an assumed 30 mA backlight; the datasheet LED is 20 mA max."""
    saved = dict(design.PASSIVES)
    try:
        design.PASSIVES["R11"] = ("10R",) + design.PASSIVES["R11"][1:]
        _, _, res = check.run_checks()
        assert "E13" in {c for c, ok, _ in res if not ok}
    finally:
        design.PASSIVES.clear(); design.PASSIVES.update(saved)

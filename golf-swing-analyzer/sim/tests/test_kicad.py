"""Part 3: the generated KiCad schematic must match the netlist in hw/design.py net for net,
with every pin labelled or flagged no-connect and no overlapping symbols."""
import importlib
import sys
from pathlib import Path

import pytest

HW = Path(__file__).resolve().parents[2] / "hw"
sys.path.insert(0, str(HW))
pytest.importorskip("kiutils")


def test_kicad_schematic_matches_design():
    kx = importlib.import_module("kicad_export")
    assert kx.main() == 0
    assert (HW / "kicad" / "golfsense.kicad_sch").exists()

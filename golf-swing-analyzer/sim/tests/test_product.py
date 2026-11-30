"""Part 3 regression checks on the parametric clip unit (docs/05_product_design.md §7)."""
import math

import pytest

product_cad = pytest.importorskip("product_cad")
P = product_cad.P


def test_fits_every_shaft_without_clashes():
    p = P()
    for c in product_cad.checks(p):
        assert not c["clash"], c["clash"]
        assert not c["gaps"], c["gaps"]
        assert c["shaft_to_hard_case_mm"] >= 0.9          # only the TPU liner touches the shaft
        assert c["screw_hits_shaft_mm3"] < 1e-3            # lever clear of shaft and band


def test_clamp_covers_the_range_with_enough_tension():
    """Kinematics of the v0.3 ladder only (hole range vs take-up). Whether its parts can be built is
    test_clamp_mech.py: they cannot, so this stays until the new buckle replaces it in the CAD."""
    p = P()
    cl = product_cad.clamp_check(p, product_cad.checks(p))
    assert cl["range_ok"] and cl["tension_ok"]
    assert cl["t_min"] >= p.t_min_needed


def test_antenna_keep_out_and_mass():
    p = P()
    assert not product_cad.antenna_check(p)["hits"]
    m = product_cad.mass_props(p, 14.5)
    assert m["mass_g"] <= 30.0                             # P3-4
    assert 10 < math.hypot(*m["imu_from_axis_mm"]) < 25

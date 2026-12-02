"""Tests of sim/sticks3_cradle.py, the printable StickS3 shaft cradle (docs/07_sticks3_cradle.md).

The stick geometry comes from M5Stack's drawing; these are checks of the model, not of a print.
"""
import math

import numpy as np
import pytest

import sticks3_cradle as sc


@pytest.fixture(scope="module")
def model():
    c = sc.C()
    s = sc.build(c)
    return c, s, sc.checks(c, s)


def test_stick_fits_and_every_opening_stays_open(model):
    c, s, ch = model
    assert ch["stick_overlap_mm3"] < 1e-3
    assert ch["blocked"] == {}            # KEY2, power key, USB-C (+ plug), HY2.0, screen, front key, lanyard
    assert ch["lip_to_screen_mm"] >= 1.5
    assert ch["snap_strain_pct"] <= 1.5


def test_every_shaft_sits_on_both_v_faces(model):
    c, s, ch = model
    assert [x["d"] for x in ch["shafts"]][0] == c.min_d and ch["shafts"][-1]["d"] == c.max_d
    for x in ch["shafts"]:
        assert x["clash_mm3"] < 1e-3 and x["contact_on_face"] and x["gap_to_apex"] > 0.5
        assert x["wrap_deg"] > 90


def test_meshes_are_printable(model):
    c, s, ch = model
    assert all(ch["mesh_watertight"].values())
    v = np.asarray(s["cradle"].to_mesh().vert_properties)[:, :3]
    _, cnt = np.unique(np.round(v, 4), axis=0, return_counts=True)
    assert (cnt > 1).sum() == 0          # no two sheets touching (slicers merge by position)


def test_mass_within_hr2(model):
    c, s, ch = model
    mp = sc.mass_props(c, s)
    assert mp["mass_g"] <= 35.0           # HR-2: device + mount
    assert 5.0 < mp["cradle_g"] < 12.0


def test_tie_capacity():
    c = sc.C()
    k1 = sc.tie_capacity(c, 100.0, math.radians(110))
    k2 = sc.tie_capacity(c, 100.0, math.radians(150))
    assert k2["uniform"] > k1["uniform"] > k1["capstan"] > 0
    assert sc.tie_capacity(c, 200.0, math.radians(110))["uniform"] == pytest.approx(2 * k1["uniform"])


def test_ties_hold_target_golfers():
    """Clamp demand from a few simulated swings (study_product.unit_loads) vs two ties."""
    c = sc.C()
    s = sc.build(c)
    L = sc.loads(c, sc.mass_props(c, s), n=2)
    ch = sc.checks(c, s)
    two_low = 2 * min(sc.tie_capacity(c, c.tie_tension, math.radians(x["wrap_deg"]))["capstan"]
                      for x in ch["shafts"])
    assert 300 < L["need_target"] < two_low

"""Part 3 clamp mechanism and snap fits (sim/clamp_mech.py, docs/05_product_design.md §4.4-4.5)."""
import json
from pathlib import Path

import pytest

cm = pytest.importorskip("clamp_mech")


def test_v03_clamp_is_not_buildable():
    """The v0.3 ladder band + lever + 40 N/mm spring: the checker must keep finding all three problems."""
    a = cm.check_v03()
    assert not a["spring_fits"]          # needs ~720 N mm of spring: about 9 x 23 mm, housing is 3 x 5.5 x 14
    assert not a["hole_ok"]              # 1.5 mm pitch holes in 0.3 mm stainless tear out at 240 N
    assert not a["band_elastic"]         # a 0.3 mm band on a 12.5 mm shaft bends permanently
    assert not a["feasible"]


def test_strap_friction_sets_the_tension_needed():
    """Capstan model: the strap slides round the shaft while the lever closes, so the tension falls off from
    the lever end. The clamp then needs more lever-end tension than the uniform-tension model said, and the
    buckle's defaults must be the numbers this section gives (first sizing: cam at the strap's entry)."""
    fr = cm.strap_friction(cm.Strap(roller_r=0.0))
    assert fr["t_need"] > 1.3 * fr["t_need_uniform"]
    assert fr["seated"]                  # the strap's pull keeps the shaft on both V faces
    assert fr["max_ratio"] > 3.0         # why the spring must sit at the lever end
    b = cm.Buckle()
    assert b.t_need == pytest.approx(fr["t_need_margin"], abs=1.0)
    assert b.k_strap[0] == pytest.approx(fr["k_strap"][0], abs=1.0)
    assert b.k_strap[1] == pytest.approx(fr["k_strap"][1], abs=1.0)


def test_friction_demand_matches_the_load_study():
    out = Path(cm.__file__).resolve().parent / "out" / "product" / "study_product.json"
    if not out.exists():
        pytest.skip("run study_product.py first")
    loads = json.loads(out.read_text())["loads"]
    target = max(r["N_req"] for r in loads if r["golfer"] in ("beginner", "female_15hcp", "male_avg", "putt"))
    assert cm.Strap().demand_N == pytest.approx(0.4 * target, abs=0.2)


def test_side_module_first_sizing_holds_the_tension_window_at_every_corner():
    """Before detailing (cam gripping the strap where it enters the pod): two springs were enough."""
    b = cm.Buckle()
    r = cm.design_buckle(b)
    assert r["ok"]
    assert r["t_min"] >= b.t_need and r["t_max"] <= b.t_cap
    sp = r["spring"]
    assert sp["od"] <= b.spring_od_max and sp["l0"] <= b.spring_l0_max
    assert sp["frac_solid"] <= 0.60      # music wire, set removed [Shigley]
    assert r["lever"]["max_close_N"] <= 30 and r["lever"]["locked"]


def test_hidden_torsion_bar_is_not_buildable():
    """R-P13 option 2: spring at the fixed end overloads the lever end; bent bar ends are overstressed; with
    the lever moved onto the arm the bar would have to store D's spring energy and cannot."""
    tb = cm.check_torsion_bar(cm.design_buckle(cm.Buckle(**cm.FIRST_PASS)), cm.design_buckle(cm.Buckle()),
                              cm.strap_friction(cm.Strap(roller_r=0.0)))
    assert not tb["far_end"]["ok"]
    assert not tb["bent_ends"]["ok"]
    assert not tb["lever_on_arm"]["ok"]
    assert not tb["feasible"]


def test_detailed_side_module_has_no_spring_set():
    """F: the strap reaches the pod 24-49 deg off the springs' axis, so a roller turns it and the cam grips it
    further on. Roller friction and the longer, softer strap leave no 2- or 4-spring set that fits the pod."""
    dm = cm.detailed_side_module()
    assert dm["foot_clear_mm"] >= 0.3                 # the strap clears the foot's corner on every shaft
    assert 0.02 < dm["roller_loss"] < 0.05
    assert dm["t_need_cam"] > cm.Buckle().t_need      # more than the first sizing's 154 N
    assert dm["designs"][2] is None and dm["designs"][4] is None
    assert not dm["feasible"]


def test_side_module_is_too_heavy_for_its_own_load():
    """F, with study_product.py B: the module's ~13 g sit ~21 mm from the shaft axis, so the impact roll
    torque, and with it the tension needed, outgrows the strap's cap; the unit also breaks P3-4 (30 g)."""
    out = Path(cm.__file__).resolve().parent / "out" / "product" / "study_product.json"
    if not out.exists():
        pytest.skip("run study_product.py first")
    sm = json.loads(out.read_text()).get("side_module")
    if sm is None:
        pytest.skip("re-run study_product.py")
    assert sm["mass_g"] > 30.0
    assert sm["N_req"] > 1.4 * sm["N_req_before"]
    assert sm["t_need_cam"] > sm["t_cap_cam"]


def test_snap_fits_strain_and_retention():
    c = cm.check_snap(cm.Snap())
    assert c["ok"]
    assert c["eps_pct"] <= c["eps_allow_pct"]
    assert c["retain_total_N"] >= c["retain_need_N"]

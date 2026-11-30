"""Part 3: clamp mechanism and case snap fits - sizing and checks (docs/05_product_design.md §4.4-4.5).

    python clamp_mech.py        # prints the checks, writes out/cad/clamp_mech.json

A  The v0.3 concept (0.3 mm stainless ladder band, over-centre lever, 40 N/mm spring over a 6 mm
   stroke) checked part by part: the spring it needs, the band's holes, the band's bending.
D  Strap friction on the shaft (capstan). The lever pulls one end of the strap; while closing, the
   strap slides round the shaft, so the tension falls off as exp(-mu * angle) from the lever end to
   the fixed end. Gives the lever-end tension the clamp needs and the strap's stiffness seen there.
B  The v0.6 buckle, sized with D's numbers: coated-webbing strap, self-locking toothed cam
   (step-less), eccentric lever, two preloaded compression springs in series with the strap, all at
   the lever end (side module). Tension over every tolerance corner, spring design, lever force and
   locking, part strength.
E  The hidden torsion bar (R-P13, chosen 2026-11-30) checked: why it cannot be built.
F  The side module detailed (2026-11-30): the strap's real path into the pod (a roller turns it up to the
   springs, the cam grips it further on) leaves no spring set that fits; and the module's own mass
   (parts list SIDE_PARTS, ~21 mm from the shaft axis) raises the clamp load (study_product.py B).
C  Snap fits between the case top and bottom.

Why B is step-less: the spring must absorb the slack the adjustment leaves, w. For a linear
spring, the smallest spring energy that keeps T >= T_min over w is 2 * T_min * w. A ladder with
pitch p has w >= p (v0.3: w = 3.25 mm -> 715 N mm); a cam lock leaves only its locking slip and
creep (~0.5 mm).
Why the springs sit at the lever end (D, E): a spring at the fixed end sets the lowest tension;
the lever end then carries exp(mu * wrap) times as much, up to 3.8 x here.

Sources
  [S] Shigley's Mechanical Engineering Design: helical compression springs (Wahl factor,
      rate, solid length with squared-and-ground ends, clash allowance 15 %, buckling
      L0 < 2.63 D / alpha); music wire Sut = 2211 / d^0.145 MPa (d in mm), G = 79.3 GPa;
      allowable static torsion 45 % Sut, 60 % after set removal. Cross-check: ASTM A228
      lists 1950-2200 MPa at 2.0 mm; the formula gives 2000 MPa.
  [B] Bayer/Covestro "Snap-fit joints for plastics": Bayblend PC/ABS permissible strain 2.5 %
      (single assembly), 60 % of that for repeated assembly; y = 0.67 eps l^2 / h;
      P = b h^2 / 6 * Es eps / l; W = P (mu + tan a) / (1 - mu tan a).
  [M] ASTM A666 301 full-hard stainless: Sut >= 1275 MPa, Sy >= 965 MPa.
  [C] Euler-Eytelwein (capstan) relation for a band sliding on a cylinder: T_tight / T_slack =
      exp(mu * wrap angle). Shigley's band brakes use the same relation.
  [K] Shigley: stress-concentration factor at a wire bend, Ki = (4C^2 - C - 1) / (4C(C - 1)),
      C = 2 r_bend / d; bending allowable for music wire 0.78 Sut (torsion springs).
  [A] assumptions, marked where used; HW tests close them.
"""
from __future__ import annotations

import json
import math
from dataclasses import asdict, dataclass
from pathlib import Path

OUT = Path(__file__).resolve().parent / "out" / "cad"

G_MW = 79300.0                                # MPa, music wire [S]
E_SS = 193000.0                               # MPa, stainless 301
WIRES = (0.6, 0.7, 0.8, 0.9, 1.0, 1.1, 1.2, 1.3, 1.4, 1.5, 1.6, 1.8, 2.0, 2.2, 2.5)  # mm, stock sizes


def sut_mw(d: float) -> float:
    return 2211.0 / d ** 0.145                # MPa [S]


def wahl(c: float) -> float:
    return (4 * c - 1) / (4 * c - 4) + 0.615 / c


def design_spring(f_max: float, k: float, x_max: float, od_max: float = 99.0, l0_max: float = 99.0,
                  set_removed: bool = True) -> dict | None:
    """Smallest music-wire compression spring (squared and ground ends) of rate k (N/mm) that reaches
    f_max (N) at deflection x_max (mm) from free, with a 15 % clash allowance and the solid stress within
    the allowable [S]. Smallest = least envelope volume OD^2 * L0. None if nothing fits."""
    best = None
    frac = 0.60 if set_removed else 0.45
    for d in WIRES:
        for c10 in range(40, 121, 2):
            c = c10 / 10
            D = c * d
            na = G_MW * d ** 4 / (8 * D ** 3 * k)
            if na < 3.0:
                continue
            nt = na + 2
            ls = d * nt
            l0 = ls + 1.15 * x_max
            f_solid = k * (l0 - ls)
            tau_s = wahl(c) * 8 * f_solid * D / (math.pi * d ** 3)
            if tau_s > frac * sut_mw(d):
                continue
            od = D + d
            if od > od_max or l0 > l0_max or l0 > 2.63 * D / 0.5:
                continue
            vol = od * od * l0
            if best is None or vol < best["vol"]:
                best = dict(d=d, D=round(D, 2), od=round(od, 2), id=round(D - d, 2), c=c, na=round(na, 2),
                            nt=round(nt, 2), ls=round(ls, 2), l0=round(l0, 2), k=k, f_max=f_max,
                            tau_max=round(wahl(c) * 8 * f_max * D / (math.pi * d ** 3)),
                            tau_solid=round(tau_s), sut=round(sut_mw(d)), frac_solid=round(tau_s / sut_mw(d), 3),
                            set_removed=set_removed, vol=vol, energy=0.5 * f_max * x_max)
    return best


# ---------------------------------------------------------------- A: the v0.3 concept
def check_v03() -> dict:
    """v0.3 (docs/05 v0.4 §4.4): 0.3 mm 301 band + 0.5 mm TPU, 6 holes at 1.5 mm pitch, lever stroke
    6 mm, 40 N/mm spring -> 110-240 N. Lever housing in the CAD: 14 x 3 x 5.5 mm."""
    k, stroke, t_max = 40.0, 6.0, 240.0
    spring = design_spring(t_max, k, t_max / k)
    housing = (14.0, 3.0, 5.5)
    fits = spring is not None and spring["od"] <= min(housing[1], housing[2]) and spring["l0"] <= housing[0]
    # band hole: a 1.0 mm hook wire in a 1.1 mm hole; tear-out along two planes to the next hole [M]
    t, pitch, hole = 0.3, 1.5, 1.1
    e = pitch - hole
    tau_tear = t_max / (2 * e * t)
    tear_ok = tau_tear <= 0.6 * 1275
    bearing = t_max / (1.0 * t)
    # band wrapped on the smallest shaft: outer-fibre strain t / (d + t) vs elastic limit Sy / E
    strain = t / (12.5 + t)
    strain_el = 965.0 / E_SS
    return dict(spring_needed=spring, spring_energy_Nmm=0.5 * t_max * stroke, housing_mm=housing,
                spring_fits=fits, hole_tearout_MPa=round(tau_tear), hole_tearout_allow_MPa=round(0.6 * 1275),
                hole_ok=tear_ok, hole_bearing_MPa=round(bearing), band_strain_pct=round(100 * strain, 2),
                band_elastic_limit_pct=round(100 * strain_el, 2), band_elastic=strain <= strain_el,
                feasible=fits and tear_ok and strain <= strain_el)


# ---------------------------------------------------------------- B: the v0.6 buckle
@dataclass
class Buckle:
    """Defaults: the side module, sized with section D's numbers for a cam gripping the strap where it enters
    the pod (Strap(roller_r=0); a test keeps them in step). F shows this does not survive detailing.
    Before D (v0.6 first pass): t_need 110, k_strap (100, 300), springs OD <= 6.5, L0 <= 12."""
    t_need: float = 154.0          # N at the lever end: D's 140 N (capstan model) + 10 %
    t_cap: float = 250.0           # N, maximum: strap safety >= 4, shaft and hand force
    # strap: TPU-coated polyester webbing, 10 x 1.5 mm (BioThane-type) [A]
    strap_w: float = 10.0
    strap_t: float = 1.5
    strap_break: float = 1000.0    # N [A] (supplier data needed)
    k_strap: tuple = (190.0, 761.0)   # N/mm seen at the lever end (D: EA 6000-18000 N over 24-32 mm) [A]
    t_snug: tuple = (5.0, 30.0)    # N, hand pull on the tail before closing the lever [A]
    s_lock: tuple = (0.0, 0.3)     # mm, strap slip before the toothed cam bites [A]
    creep: tuple = (0.0, 0.2)      # mm, liner + strap creep over a 2 h session [A]
    spring_tol: float = 0.10       # rate and preload tolerance
    # lever: eccentric, closed 10 deg past dead centre against a stop
    phi_close_deg: float = 190.0
    grip_mm: float = 13.0          # thumb load point from the pivot
    thumb_max: float = 30.0        # N, closing force limit (P3 ergonomics) [A]
    r_pivot: float = 1.25          # pivot pin O, 2.5 mm
    r_ecc_extra: float = 1.5       # eccentric journal radius = e + this (it must contain O)
    mu_pin: float = 0.15           # steel pin in PA-GF bushing [A]
    # cam lock: self-locking if the pressure angle < atan(mu); toothed cam on TPU coating
    mu_cam: float = 0.5            # [A]
    cam_pressure_deg: float = 15.0
    # packaging limits: pod beside the case, the springs standing along its side (case 13.7 mm + foot
    # 7.5 mm high); first pass (springs under the case on the strap's line): OD 6.5, L0 12
    n_springs: int = 2
    spring_od_max: float = 7.5
    spring_l0_max: float = 20.0


def tension(b: Buckle, e: float, k_s: float, p0: float, x_net: float, k_st: float, t_s: float) -> float:
    """Strap tension after a net take-up x_net (mm): strap (k_st) in series with the preloaded spring
    pack (preload p0, rate k_s). The pack stays solid until the tension exceeds p0."""
    dx1 = max(0.0, (p0 - t_s) / k_st)
    if x_net <= dx1:
        return t_s + k_st * max(0.0, x_net)
    k_eff = 1 / (1 / k_st + 1 / k_s)
    return max(p0, t_s) + (x_net - dx1) * k_eff


def corners(b: Buckle, e: float, k_s: float, p0: float) -> tuple[float, float]:
    stroke = e * (1 - math.cos(math.radians(b.phi_close_deg)))
    tl = b.spring_tol
    t_min = tension(b, e, k_s * (1 - tl), p0 * (1 - tl), stroke - b.s_lock[1] - b.creep[1], b.k_strap[0], b.t_snug[0])
    t_max = tension(b, e, k_s * (1 + tl), p0 * (1 + tl), stroke, b.k_strap[1], b.t_snug[1])
    return t_min, t_max


def lever_force(b: Buckle, e: float, k_s: float, p0: float) -> dict:
    """Thumb force while closing, worst corner (stiff strap, hard snug, no slip): torque = T e sin(phi)
    + pin friction on the pivot and on the eccentric journal."""
    tl = b.spring_tol
    worst, at = 0.0, 0.0
    r_j = e + b.r_ecc_extra
    for i in range(0, int(b.phi_close_deg) + 1):
        phi = math.radians(i)
        x = e * (1 - math.cos(phi))
        t = tension(b, e, k_s * (1 + tl), p0 * (1 + tl), x, b.k_strap[1], b.t_snug[1])
        m = t * e * math.sin(phi) + b.mu_pin * t * (b.r_pivot + r_j)
        f = m / b.grip_mm
        if f > worst:
            worst, at = f, i
    t_close = corners(b, e, k_s, p0)[1]
    # past dead centre the strap holds the lever shut; to open, the thumb must lift it back over
    m_open = t_close * e * math.sin(math.radians(b.phi_close_deg - 180)) + b.mu_pin * t_close * (b.r_pivot + r_j)
    return dict(max_close_N=round(worst, 1), at_deg=at, open_N=round(m_open / b.grip_mm, 1),
                journal_r=r_j, locked=b.phi_close_deg > 180)


def design_buckle(b: Buckle) -> dict:
    """Search eccentricity, spring-pack rate and preload: T_min >= t_need and T_max <= t_cap at every
    corner, a lever that locks and closes with <= thumb_max, then the springs that fit the pod; pick the
    shortest springs (to 0.5 mm), then the lightest thumb. (Until 2026-11-30 the thumb limit was only
    checked after the pick, so a short spring with a heavy lever could hide a lighter workable one.)"""
    best = None
    for e100 in range(40, 251, 5):
        e = e100 / 100
        for k_s in range(20, 205, 5):
            for p0 in range(0, 261, 5):
                t_min, t_max = corners(b, e, float(k_s), float(p0))
                if t_min < b.t_need or t_max > b.t_cap:
                    continue
                lf = lever_force(b, e, float(k_s), float(p0))
                if lf["max_close_N"] > b.thumb_max or not lf["locked"]:
                    continue
                f_spring = t_max / b.n_springs                         # springs in parallel
                x_spring = t_max / (k_s * (1 - b.spring_tol))          # deflection from free at t_max
                sp = design_spring(f_spring, k_s / b.n_springs, x_spring, b.spring_od_max, b.spring_l0_max)
                if sp is None:
                    continue
                key = (round(2 * sp["l0"]) / 2, lf["max_close_N"])
                if best is None or key < best["key"]:
                    best = dict(key=key, e=e, k_s=float(k_s), p0=float(p0), t_min=t_min, t_max=t_max,
                                spring=sp, lever=lf, x_spring_max=x_spring,
                                stroke=e * (1 - math.cos(math.radians(b.phi_close_deg))))
    if best is None:
        return dict(ok=False)
    best.pop("key")
    # strength checks at t_max
    t = best["t_max"]
    strap_stress = t / (b.strap_w * b.strap_t)
    checks = dict(
        strap_MPa=round(strap_stress, 1), strap_safety=round(b.strap_break / t, 2),
        pivot_pin_shear_MPa=round(t / (2 * math.pi * b.r_pivot ** 2), 1),           # double shear, 2.5 mm
        cam_pin_shear_MPa=round(t / (2 * math.pi * 0.75 ** 2), 1),                   # double shear, 1.5 mm
        cheek_bearing_MPa=round(t / (2 * 1.5 * 2 * b.r_pivot), 1),                   # 2 cheeks 1.5 mm, PA-GF
        # cage ear: cantilever 3.75 mm from the cage wall to the (outer) spring axis, 6.5 x 2.5 mm section
        ear_bending_MPa=round((t / 2) * 3.75 / (6.5 * 2.5 ** 2 / 6), 1),
        cam_self_locking=math.tan(math.radians(b.cam_pressure_deg)) < b.mu_cam,
    )
    allow = dict(strap_safety=4.0, pivot_pin_shear_MPa=300.0, cam_pin_shear_MPa=300.0,
                 cheek_bearing_MPa=60.0, ear_bending_MPa=80.0)      # 17-4PH pins; PA-GF30 conditioned [A]
    ok = (checks["strap_safety"] >= allow["strap_safety"]
          and checks["pivot_pin_shear_MPa"] <= allow["pivot_pin_shear_MPa"]
          and checks["cam_pin_shear_MPa"] <= allow["cam_pin_shear_MPa"]
          and checks["cheek_bearing_MPa"] <= allow["cheek_bearing_MPa"]
          and checks["ear_bending_MPa"] <= allow["ear_bending_MPa"]
          and checks["cam_self_locking"] and best["lever"]["max_close_N"] <= b.thumb_max and best["lever"]["locked"])
    best.update(strength=checks, allow=allow, ok=ok,
                energy_bound_Nmm=2 * b.t_need * (b.s_lock[1] + b.creep[1]))
    return best


# ---------------------------------------------------------------- D: strap friction (capstan)
@dataclass
class Strap:
    """Strap path in the clamp section (YZ plane, mm, frame of product_cad.py: origin at the middle of
    the case's bottom face, Z up). The strap's centre-line leaves a fixed pin on the +Y side, wraps
    under the shaft and enters the lever-end mechanism on the -Y side. The shaft sits in the lined V."""
    anchor: tuple = (9.3, -6.8)       # +Y fixed pin, inside the foot's bottom corner
    lever: tuple = (-12.5, -6.0)      # roller_r = 0 (first sizing of D): the cam grips the strap right here,
    #                                   at the pod's lower inboard corner level with the case side
    # Detailed (2026-11-30): the strap arrives 24-42 deg off the vertical springs, so a free roller turns it
    # vertical and the cam grips it cam_leg further on. Roller: POM sleeve, OD 4, on a 1.5 mm steel pin,
    # centred so the strap's vertical leg runs up the pod's middle (y = -17.85, layout in doc 05 §4.4).
    roller: tuple = (-15.1, -1.0)     # roller centre. Higher gives more wrap, but above z = 0 the strap hits
    #                                   the foot's bottom corner (-10.5, -7.5) on a 12.5 mm shaft; at -1.0 it clears by 0.45 mm
    roller_r: float = 2.0
    pin_r: float = 0.75
    mu_pin: float = 0.15              # POM sleeve on a steel pin, greased [A]
    cam_leg: float = 6.8              # roller exit -> cam grip: roller 2.0 + 0.3 gap + 3.0 carrier travel + 1.5
    t: float = 1.5                    # strap thickness
    pin_wrap: float = 4.0             # strap length round the anchor pin
    ea: tuple = (6000.0, 18000.0)     # N, strap EA incl. coating compression [A] (= the first pass's
    #                                   100-300 N/mm over a 60 mm loop)
    mu_strap: tuple = (0.3, 0.4, 0.5)  # strap coating on a painted / clear-coated shaft [A]
    mu_liner: float = 0.4             # V-face TPU liner (study_product.py MU) [A]
    v_half_deg: float = 50.0
    pad_t: float = 1.0
    shafts: tuple = (12.5, 14.5, 16.5)
    demand_N: float = 76.3            # friction the clamp must supply: study_product.py A, worst target
    #                                   golfer (male_avg driver), N_req 190.7 N x MU 0.4
    safety: float = 2.0               # study_product.py SAFETY
    margin: float = 1.10              # on the tension needed (as in the first pass)


def _tangent(p: tuple, c: tuple, r: float, side: int) -> tuple:
    """Tangent from point p to the circle (c, r). side -1: the tangent from a point on the -Y side that
    touches the lower-left of the circle; +1: from the +Y side, lower-right. Returns the touch point,
    the unit vector from p to it and the touch angle."""
    vx, vy = p[0] - c[0], p[1] - c[1]
    dist = math.hypot(vx, vy)
    a = math.atan2(vy, vx) - side * math.acos(r / dist)
    tx, ty = c[0] + r * math.cos(a), c[1] + r * math.sin(a)
    ln = math.hypot(tx - p[0], ty - p[1])
    return (tx, ty), ((tx - p[0]) / ln, (ty - p[1]) / ln), a


def strap_path(s: Strap, d: float) -> dict:
    """Strap centre-line in the clamp section for shaft d: wrap on the shaft, the free straight lengths, and
    with a roller (roller_r > 0) the roller's wrap, its friction loss and the strap inside the pod."""
    v = math.radians(s.v_half_deg)
    c = (0.0, -(d / 2 + s.pad_t) / math.sin(v))
    r = d / 2 + s.t / 2                               # strap centre-line radius on the shaft
    ta, ua, aa = _tangent(s.anchor, c, r, +1)
    if s.roller_r <= 0:
        tl, ul, al = _tangent(s.lever, c, r, -1)
        l_lever, extra = math.hypot(tl[0] - s.lever[0], tl[1] - s.lever[1]), {}
    else:
        # external tangent shaft -> roller: the strap runs clockwise round both (seen from +X); n is the
        # common normal pointing from both centres to the touch points (lower left)
        rho = s.roller_r + s.t / 2
        vx, vy = s.roller[0] - c[0], s.roller[1] - c[1]
        al = math.atan2(vy, vx) + math.acos((r - rho) / math.hypot(vx, vy))
        n = (math.cos(al), math.sin(al))
        tl = (c[0] + r * n[0], c[1] + r * n[1])
        t2 = (s.roller[0] + rho * n[0], s.roller[1] + rho * n[1])
        free = math.hypot(tl[0] - t2[0], tl[1] - t2[1])
        ul = ((tl[0] - t2[0]) / free, (tl[1] - t2[1]) / free)
        delta = al - math.pi                          # roller wrap: from the strap's heading to vertical
        l_lever = free + rho * delta + s.cam_leg
        extra = dict(roller_wrap=delta, roller_touch=t2, roller_exit=(s.roller[0] - rho, s.roller[1]),
                     l_free=free, roller_loss=s.mu_pin * 2 * math.sin(delta / 2) * s.pin_r / rho)
    a1 = al if al < 0 else al - 2 * math.pi
    return dict(d=d, wrap=aa - a1, r=r, ul=ul, ua=ua, shaft_touch=tl, anchor_touch=ta, center=c,
                l_lever=l_lever, l_anchor=math.hypot(ta[0] - s.anchor[0], ta[1] - s.anchor[1]) + s.pin_wrap,
                **extra)


def holding(s: Strap, p: dict, mu: float) -> dict:
    """Per newton of lever-end tension, after the lever has pulled the strap round the shaft [C]:
    the anchor-end tension, the V-face reactions and the friction the clamp can supply
    (strap: mu * integral of T dtheta = 1 - exp(-mu wrap); V faces: mu_liner * their normal force)."""
    v = math.radians(s.v_half_deg)
    th = p["wrap"]
    ta = math.exp(-mu * th)
    fy = -(p["ul"][0] + p["ua"][0] * ta)              # force of the strap on the shaft (pulls toward its ends)
    fz = -(p["ul"][1] + p["ua"][1] * ta)
    n_pads = fz / math.sin(v)
    diff = -fy / math.cos(v)                          # left minus right face
    cap = (1 - ta) + s.mu_liner * n_pads
    cap_uniform = s.mu_liner * (th + 2 * math.sin(th / 2) / math.sin(v))     # first-pass model
    l_eq = p["l_lever"] + p["r"] * th * (1 - ta) / (mu * th) + p["l_anchor"] * ta
    return dict(mu=mu, anchor_ratio=ta, n_left=(n_pads + diff) / 2, n_right=(n_pads - diff) / 2,
                cap=cap, cap_uniform=cap_uniform, l_eq=l_eq)


def strap_friction(s: Strap) -> dict:
    """Lever-end tension needed (worst shaft and strap friction) and the strap stiffness at the lever end:
    the strap stretches by T_lever * l_eq / EA, l_eq weighting each part by its share of the tension."""
    rows = []
    for d in s.shafts:
        p = strap_path(s, d)
        for mu in s.mu_strap:
            h = holding(s, p, mu)
            rows.append(dict(d=d, wrap_deg=math.degrees(p["wrap"]), **h))
    need = s.safety * s.demand_N
    t_need = need / min(r["cap"] for r in rows)
    l_eq = [r["l_eq"] for r in rows]
    loss = max(strap_path(s, d).get("roller_loss", 0.0) for d in s.shafts)
    return dict(rows=rows, t_need=t_need, t_need_margin=t_need * s.margin,
                roller_loss=loss, t_need_cam=t_need * s.margin / (1 - loss), cap_factor=1 / (1 + loss),
                t_need_uniform=need / min(r["cap_uniform"] for r in rows),
                k_strap=(s.ea[0] / max(l_eq), s.ea[1] / min(l_eq)),
                seated=min(min(r["n_left"], r["n_right"]) for r in rows) > 0,
                max_ratio=max(1 / r["anchor_ratio"] for r in rows),
                wrap_deg=(min(r["wrap_deg"] for r in rows), max(r["wrap_deg"] for r in rows)))


# ---------------------------------------------------------------- E: the hidden torsion bar (R-P13)
def check_torsion_bar(first: dict, side: dict, fr: dict, arm: float = 6.0, d_bar: float = 1.55,
                      half_len: float = 24.0, bend_r: float = 3.1, half_len_on_arm: float = 15.5) -> dict:
    """The option described in v0.6 (first pass): music-wire bar d_bar x 2 half_len along the case's -Y
    bottom edge, a 6 mm arm at mid-length holding the strap's -Y end, the cam and lever on +Y.
    first: the first-pass buckle (k_s 105, p0 35, T 110-235); side: the side module sized with D.
    1. Spring at the far end from the lever: with friction the lever end carries exp(mu wrap) x the
       spring's tension [C].
    2. Bar ends: bent legs carry the bar's torque as bending, sigma = Ki 32 T / (pi d^3) = 2 Ki tau [K].
    3. Lever and cam moved onto the arm (spring at the pull end, as D requires), with the spring D
       needs: two halves of half_len_on_arm (52 mm case - 13 mm arm hub - 2 x 3 mm anchors - walls)."""
    t_lever = first["t_max"] * fr["max_ratio"]
    thumb = first["lever"]["max_close_N"] * fr["max_ratio"]
    t_half = first["t_max"] * arm / 2
    tau = 16 * t_half / (math.pi * d_bar ** 3)
    c = 2 * bend_r / d_bar
    ki = (4 * c * c - c - 1) / (4 * c * (c - 1))
    sigma_leg = ki * 32 * t_half / (math.pi * d_bar ** 3)
    k_half = side["k_s"] * arm ** 2 / 2
    d2 = (32 * k_half * half_len_on_arm / (math.pi * G_MW)) ** 0.25
    tau2 = 16 * (side["t_max"] * arm / 2) / (math.pi * d2 ** 3)
    ok1, ok2, ok3 = t_lever <= 250.0, sigma_leg <= 0.78 * sut_mw(d_bar), tau2 <= 0.5 * sut_mw(d2)
    return dict(
        far_end=dict(lever_end_max_N=round(t_lever), cap_N=250.0, thumb_N=round(thumb, 1), ok=ok1),
        bent_ends=dict(tau_bar_MPa=round(tau), ki=round(ki, 2), sigma_leg_MPa=round(sigma_leg),
                       allow_MPa=round(0.78 * sut_mw(d_bar)), ok=ok2),
        lever_on_arm=dict(half_len_mm=half_len_on_arm, d_mm=round(d2, 2), tau_MPa=round(tau2),
                          allow_MPa=round(0.5 * sut_mw(d2)), frac_sut=round(tau2 / sut_mw(d2), 2),
                          twist_deg=round(math.degrees(side["t_max"] / (side["k_s"] * arm)), 1), ok=ok3),
        feasible=(ok1 and ok2) or ok3)


# ---------------------------------------------------------------- F: the side module detailed
# Layout (doc 05 §4.4, section across the shaft): pod beside the case's -Y wall, y -22.35..-12.5, z -9.0..13.7,
# x +-23.3; the strap's vertical leg and the spring axes at y = -17.85. Four springs stand two on each side of
# the strap (x +-10.5, +-17.0) on a stainless cage hung from an eccentric shaft at the top; the carrier with
# the toothed cam rides on the springs; a bail lever outside the pod's ends. Masses are estimates from the
# part sizes (g; centre and box size in mm, frame of product_cad.py). The v0.3 band and lever block in the
# CAD are taken out.
SIDE_PARTS = (
    ("pod shell, PC/ABS 1.2 mm walls", 3.9, (0.0, -17.4, 2.3), (46.6, 9.9, 22.7)),
    ("cage, 301 stainless 0.8 mm", 2.0, (0.0, -17.9, 2.5), (42.0, 6.5, 20.0)),
    ("carrier (PA-GF) + toothed cam (steel)", 1.0, (0.0, -16.5, 4.0), (13.0, 7.0, 12.0)),
    ("bail lever: PA-GF arms, Al crossbar, steel eccentrics", 1.5, (0.0, -21.0, 2.0), (51.0, 8.0, 14.0)),
    ("pins + roller", 0.6, (0.0, -15.0, 0.0), (48.0, 4.0, 10.0)),
    ("strap 10 x 1.5 mm, ~90 mm with the tail", 1.5, (0.0, -5.0, -12.0), (10.0, 26.0, 14.0)),
    ("less the v0.3 band", -0.94, (0.0, 0.0, -13.0), (10.0, 20.0, 12.0)),
    ("less the v0.3 lever block", -0.36, (0.0, 11.6, -6.0), (18.0, 2.2, 4.5)),
)
SIDE_SPRINGS_AT = (0.0, -17.85, 2.5)          # centre of the spring set (mm)


def spring_mass_g(sp: dict, n: int) -> float:
    """Music wire (7.85 g/cm^3): wire length pi * D * total coils."""
    return n * math.pi * sp["d"] ** 2 / 4 * math.pi * sp["D"] * sp["nt"] * 7.85e-3


def foot_clearance(s: Strap, d: float, corner: tuple = (-10.5, -7.5)) -> float:
    """Gap (mm) between the strap's face and the foot's bottom -Y corner, along the straight leg to the roller."""
    p = strap_path(s, d)
    a, b = p.get("roller_touch", s.lever), p["shaft_touch"]
    ux, uy = b[0] - a[0], b[1] - a[1]
    return abs((corner[0] - a[0]) * uy - (corner[1] - a[1]) * ux) / math.hypot(ux, uy) - s.t / 2


def detailed_side_module(st: Strap | None = None, counts=(2, 4)) -> dict:
    """Size the side module on the detailed strap path (roller, cam leg): tension needed at the cam, cap
    reduced by the roller's friction, strap stiffness including the strap inside the pod."""
    st = st or Strap()
    fr = strap_friction(st)
    out = dict(t_need_cam=fr["t_need_cam"], t_cap_cam=250.0 * fr["cap_factor"], k_strap=fr["k_strap"],
               roller_loss=fr["roller_loss"], wrap_deg=fr["wrap_deg"], designs={},
               foot_clear_mm=min(foot_clearance(st, d) for d in st.shafts))
    for n in counts:
        b = Buckle(t_need=fr["t_need_cam"], t_cap=250.0 * fr["cap_factor"], k_strap=fr["k_strap"], n_springs=n)
        r = design_buckle(b)
        out["designs"][n] = r if r.get("ok") else None
    out["feasible"] = any(out["designs"].values())
    out["parts_g"] = sum(m for _, m, _, _ in SIDE_PARTS)
    return out


# ---------------------------------------------------------------- C: snap fits
@dataclass
class Snap:
    """Cantilever hooks on the case top, catching ledges inside the case bottom (no through-holes:
    IP54). Four hooks on the long walls at x = +-19 (clear of the battery; the PCB is notched)."""
    n: int = 4
    l: float = 5.5           # beam length (mm); 5.0 strains 1.61 % > 1.5 %
    h: float = 0.9           # beam thickness at the root (constant)
    b: float = 4.0           # beam width
    undercut: float = 0.30   # hook depth
    lead_deg: float = 30.0
    retain_deg: float = 60.0  # releasable with a thin blade through the split line
    es: float = 2100.0       # MPa, PC/ABS secant modulus at ~1.5 % [A]
    mu: float = 0.5          # PC/ABS on PC/ABS [B]
    eps_single: float = 0.025  # [B]
    gasket_N: float = 10.0   # foam gasket at the split: 1 x 140 mm at 0.07 MPa [A]
    drop_N: float = 120.0    # case top + window + display ~6 g at 20 000 m/s^2 (1.5 m onto concrete) [A]


def check_snap(s: Snap) -> dict:
    eps_rep = 0.6 * s.eps_single
    y_allow = 0.67 * eps_rep * s.l ** 2 / s.h                     # [B] rectangular, constant section
    eps = s.undercut * s.h / (0.67 * s.l ** 2)
    p = s.b * s.h ** 2 / 6 * s.es * eps / s.l
    f = lambda a: (s.mu + math.tan(math.radians(a))) / (1 - s.mu * math.tan(math.radians(a)))
    w_mate = p * f(s.lead_deg)
    w_ret = p * f(s.retain_deg)
    total_ret = s.n * w_ret
    need = s.gasket_N + s.drop_N
    return dict(eps_pct=round(100 * eps, 2), eps_allow_pct=round(100 * eps_rep, 2), y_allow=round(y_allow, 3),
                deflect_N=round(p, 2), mate_each_N=round(w_mate, 1), mate_total_N=round(s.n * w_mate, 1),
                retain_each_N=round(w_ret, 1), retain_total_N=round(total_ret, 1), retain_need_N=need,
                ok=eps <= eps_rep and total_ret >= need and s.n * w_mate <= 60.0)


FIRST_PASS = dict(t_need=110.0, k_strap=(100.0, 300.0), spring_od_max=6.5, spring_l0_max=12.0)


def main():
    a = check_v03()
    st = Strap(roller_r=0.0)                  # first sizing: the cam grips the strap where it enters the pod
    fr = strap_friction(st)
    b = Buckle()
    r = design_buckle(b)
    r1 = design_buckle(Buckle(**FIRST_PASS))
    tb = check_torsion_bar(r1, r, fr)
    sd = Strap()
    dm = detailed_side_module(sd)
    s = Snap()
    c = check_snap(s)
    sp = a["spring_needed"]
    print("A  v0.3 clamp (ladder band + lever + 40 N/mm spring):", "feasible" if a["feasible"] else "NOT feasible")
    print(f"   spring for 240 N at 6 mm ({a['spring_energy_Nmm']:.0f} N mm): "
          + (f"d {sp['d']} mm, OD {sp['od']} mm, free length {sp['l0']} mm" if sp else "none")
          + f" vs the {a['housing_mm'][1]} x {a['housing_mm'][2]} x {a['housing_mm'][0]} mm housing -> "
          + ("fits" if a["spring_fits"] else "does not fit"))
    print(f"   band holes at 1.5 mm pitch in 0.3 mm stainless: tear-out {a['hole_tearout_MPa']} MPa vs "
          f"{a['hole_tearout_allow_MPa']} MPa shear strength -> {'OK' if a['hole_ok'] else 'tears'}")
    print(f"   band on a 12.5 mm shaft: {a['band_strain_pct']} % strain vs {a['band_elastic_limit_pct']} % elastic "
          f"-> {'elastic' if a['band_elastic'] else 'bends permanently every time'}")
    print(f"D  strap friction, cam at the strap's entry (lever end at {st.lever}, fixed pin at {st.anchor}; wrap {fr['wrap_deg'][0]:.0f}-"
          f"{fr['wrap_deg'][1]:.0f} deg)")
    print(f"   friction needed {st.safety * st.demand_N:.0f} N -> lever-end tension needed {fr['t_need']:.0f} N "
          f"(+{100 * (st.margin - 1):.0f} %: {fr['t_need_margin']:.0f} N); uniform-tension model {fr['t_need_uniform']:.0f} N")
    print(f"   lever end / fixed end up to {fr['max_ratio']:.2f}; shaft seated on both V faces: {fr['seated']}; "
          f"strap stiffness at the lever end {fr['k_strap'][0]:.0f}-{fr['k_strap'][1]:.0f} N/mm")
    print("B  v0.6 buckle, side module (webbing + toothed cam + eccentric lever + 2 springs):",
          "OK" if r.get("ok") else "FAILED")
    if r.get("e"):
        sp = r["spring"]
        print(f"   eccentric {r['e']:.2f} mm -> stroke {r['stroke']:.2f} mm; spring pack {r['k_s']:.0f} N/mm, "
              f"preload {r['p0']:.0f} N")
        print(f"   tension over all corners: {r['t_min']:.0f}-{r['t_max']:.0f} N (need >= {b.t_need:.0f}, cap {b.t_cap:.0f})")
        print(f"   each spring: music wire d {sp['d']} mm, OD {sp['od']} mm, {sp['nt']} coils, free {sp['l0']} mm, "
              f"solid {sp['ls']} mm; {sp['tau_max']} MPa at {sp['f_max']:.0f} N ({100 * sp['tau_max'] / sp['sut']:.0f} % Sut), "
              f"{100 * sp['frac_solid']:.0f} % at solid (set removed)")
        lv = r["lever"]
        print(f"   thumb force to close <= {lv['max_close_N']} N (at {lv['at_deg']} deg); to open {lv['open_N']} N; "
              f"locked {lv['locked']}")
        print("   strength:", ", ".join(f"{k} {v}" for k, v in r["strength"].items()))
    print("E  hidden torsion bar (first pass: d 1.55 x 48 mm, 6 mm arm, spring at the fixed end):",
          "feasible" if tb["feasible"] else "NOT feasible")
    f1, f2, f3 = tb["far_end"], tb["bent_ends"], tb["lever_on_arm"]
    print(f"   1. spring at the far end: lever end up to {f1['lever_end_max_N']} N (cap {f1['cap_N']:.0f}), "
          f"thumb {f1['thumb_N']} N -> {'OK' if f1['ok'] else 'overloaded'}")
    print(f"   2. bent ends: bar {f2['tau_bar_MPa']} MPa torsion -> legs {f2['sigma_leg_MPa']} MPa bending (Ki {f2['ki']}) "
          f"vs {f2['allow_MPa']} MPa -> {'OK' if f2['ok'] else 'overstressed'}")
    print(f"   3. lever on the arm with D's spring: bar d {f3['d_mm']} mm, 2 x {f3['half_len_mm']} mm -> {f3['tau_MPa']} MPa "
          f"({100 * f3['frac_sut']:.0f} % Sut, allowed 50 %), twist {f3['twist_deg']} deg -> "
          f"{'OK' if f3['ok'] else 'overstressed'}")
    print("F  side module detailed (a roller turns the strap up to the springs; the cam grips 6.8 mm further on):",
          "feasible" if dm["feasible"] else "NOT feasible")
    print(f"   roller at {sd.roller}: wrap {dm['wrap_deg'][0]:.0f}-{dm['wrap_deg'][1]:.0f} deg, roller friction "
          f"{100 * dm['roller_loss']:.1f} % -> tension needed at the cam {dm['t_need_cam']:.0f} N, cap {dm['t_cap_cam']:.0f} N; "
          f"strap {dm['k_strap'][0]:.0f}-{dm['k_strap'][1]:.0f} N/mm at the cam")
    for n, d in dm["designs"].items():
        print(f"   {n} springs (OD <= {b.spring_od_max}, L0 <= {b.spring_l0_max}, thumb <= {b.thumb_max:.0f} N): "
              + ("none fits" if d is None else f"e {d['e']}, OD {d['spring']['od']} x {d['spring']['l0']} mm"))
    print(f"   module parts without springs (estimate): {dm['parts_g']:+.1f} g on the unit; their effect on the "
          f"clamp load: study_product.py B")
    print(f"C  snap fits ({s.n} hooks {s.l} x {s.b} x {s.h} mm, undercut {s.undercut} mm):",
          "OK" if c["ok"] else "FAILED")
    print(f"   strain {c['eps_pct']} % (allowed {c['eps_allow_pct']} % for repeated assembly); assembly "
          f"{c['mate_total_N']} N; retention {c['retain_total_N']} N vs {c['retain_need_N']} N needed")
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "clamp_mech.json").write_text(json.dumps(dict(v03=a, strap_params=asdict(st), strap_friction=fr,
                                                         buckle_params=asdict(b), buckle=r, buckle_first_pass=r1,
                                                         torsion_bar=tb, side_detailed_strap=asdict(sd),
                                                         side_detailed=dm, side_parts=SIDE_PARTS,
                                                         snap_params=asdict(s), snap=c),
                                                    indent=1, default=str))
    return a, r, c


if __name__ == "__main__":
    main()

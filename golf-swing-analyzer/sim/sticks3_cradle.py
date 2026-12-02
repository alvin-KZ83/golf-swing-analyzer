"""Parts 1-2: printable shaft cradle for the M5Stack StickS3 (docs/07_sticks3_cradle.md).

The StickS3 snaps into a tray; the tray sits on the shaft in a lined V-groove and is held by
two zip ties (or hose clamps) round the shaft at its two ends, so the stick comes out without
unclamping. Stick dimensions come from M5Stack's model-size drawing (docs/sources.md S15).

  * builds the cradle and the stick as solids (manifold3d) and checks the fit: the stick clears
    the cradle, every key, port, the screen and the lanyard slot stay open, every shaft from
    MIN_D to MAX_D sits on both V faces, the snap walls stay within their strain limit;
  * computes mass, centre of mass and inertia (cradle + stick + liner + ties) and, with the
    clamp model of study_product.py (simulated swings), the normal force the ties must give;
  * writes printable STLs (cradle, and a short fit-test slice of its cross-section), drawings
    and out/cad/sticks3_cradle.json.

    python sticks3_cradle.py            # checks + loads (~10 s) + STL + drawings
    python sticks3_cradle.py --no-loads # geometry only

Frame (mm), same as the StickS3's IMU (M5Stack's axis diagram): X along the shaft, + toward the
grip (the stick's USB end); Y across, + toward the stick's KEY2 side; Z out of the screen, away
from the shaft. Origin: centre of the stick's back face.
"""
from __future__ import annotations

import argparse
import json
import math
from dataclasses import asdict, dataclass

import numpy as np
from manifold3d import Manifold

from product_cad import OUT, box, cs, render, to_trimesh

G = 9.80665


# ------------------------------------------------------------------ parameters
@dataclass
class C:
    # StickS3 (K150) body, model-size drawing [S15]: 48 x 24 x 14 mm body, front key 1 mm proud
    L: float = 48.0
    W: float = 24.0
    T: float = 14.0
    corner_r: float = 3.0
    key1_h: float = 1.0
    stick_g: float = 20.0           # [S1]
    imu_z: float = 7.0              # BMI270 height above the back face: not published [A]
    # fit (FDM, PETG) [A]: print the fit-test slice first and adjust
    clr_y: float = 0.20             # each side
    clr_x: float = 0.15             # each end
    clr_z: float = 0.15             # front face to the lip underside
    wall: float = 1.5
    floor: float = 1.6
    end_wall: float = 2.0           # head end: takes the swing's pull toward the head
    post: float = 1.5               # USB-end corner posts
    post_inner_y: float = 6.8       # posts start here, clear of the HY2.0 and USB-C ports
    lip_over: float = 1.0           # lip overlap onto the front face
    lip_land: float = 0.3           # vertical land under the 45 deg lead-in
    lip_end_gap: float = 6.0        # no lip this close to the end walls (corners cannot flex)
    win_margin: float = 0.7         # clearance round keys and openings
    # saddle: lined V-groove; 45 deg prints without support (V down, Z up)
    v_half_deg: float = 45.0
    liner: float = 1.0              # rubber or TPU strip on the V faces
    min_d: float = 12.5
    max_d: float = 16.5
    v_half_width: float = 8.0       # V faces reach |y| = 8 at the foot bottom
    leg: float = 2.0                # thickness of the V legs (normal to the face)
    rib_len: float = 6.0            # the saddle is three ribs (both ends, middle); the floor bridges
    floor_win_half: float = 8.0     # floor windows between the ribs, |y| <= this (stick sits on rails)
    # zip ties round the shaft over end extensions
    tie_w: float = 4.8              # 4.8 mm nylon ties
    chan_w: float = 5.6
    chan_rim: float = 1.2
    rim_h: float = 1.0
    ext_half_w: float = 9.5         # tie extensions: vertical sides, so the tie hugs the shaft
    tie_tension: float = 100.0      # N at the tie head: pliers or a tie gun; 4.8 mm ties are rated ~216 N [A]
    mu_rubber: float = 0.6          # natural-rubber liner (inner tube) on paint, for the sensitivity line [A]
    mu_tie: float = 0.25            # nylon on paint / PETG while tightening (capstan) [A]
    # mount
    roll_deg: float = 60.0          # design roll about the shaft (doc 01 §3.4)
    density: float = 1.27           # PETG, g/cm3 (solid: walls this thin print solid)
    liner_density: float = 1.2
    tie_g: float = 1.2              # one 4.8 mm tie, trimmed [A]
    # loads (study_product.py model)
    mu: float = 0.4                 # liner on the shaft (study_product.MU) [A]
    safety: float = 2.0


# Stick features from the drawing [S15], stick frame: x from the stick centre (+ toward the USB
# end), y across (+ = KEY2 side), z from the back face. "side" features span z on a long side.
FEATURES = {
    "key2": dict(side=+1, x=(-4.9, 5.3), z=(2.9, 11.3)),       # side key (G12)
    "power": dict(side=-1, x=(12.9, 18.1), z=(3.2, 11.4)),     # power key (PMIC)
    "top_side_r": dict(side=+1, x=(-19.7, -15.3), z=(3.8, 9.3)),  # unlabelled; relief only
    "top_side_l": dict(side=-1, x=(-19.7, -15.3), z=(3.8, 9.3)),
    "lanyard_side": dict(side=+1, x=(18.0, 24.0), z=(4.5, 8.3)),  # looks like a lanyard slot [A]
}
END_FEATURES = {  # on the USB end face (x = +24): y range, z range
    "usb_c": dict(y=(-4.7, 4.6), z=(8.2, 11.6)),
    "hy2": dict(y=(-6.4, 6.2), z=(2.1, 7.4)),
    "lanyard_end": dict(y=(8.5, 12.0), z=(4.5, 8.3)),
}
FRONT = {  # front face (z = 14): x range, y range
    "screen": dict(x=(-20.0, 6.2), y=(-8.2, 8.2)),
    "key1": dict(x=(12.1, 14.8), y=(-6.1, 5.8)),
}
USB_PLUG = dict(y=(-6.3, 6.3), z=(6.9, 12.9), x=(24.0, 40.0))   # typical plug overmold 12.6 x 6 [A]


# ------------------------------------------------------------------ geometry helpers
def dims(c: C) -> dict:
    a = math.radians(c.v_half_deg)
    d = dict(
        x_in=c.L / 2 + c.clr_x,                  # pocket half-length
        y_in=c.W / 2 + c.clr_y,                  # pocket half-width
        z_lip=c.T + c.clr_z,                     # lip underside
    )
    d["y_out"] = d["y_in"] + c.wall
    d["x_head"] = -d["x_in"] - c.end_wall        # head-end outer face
    d["x_tail"] = d["x_in"] + c.post             # USB-end outer face
    d["z_top"] = d["z_lip"] + c.lip_land + (d["y_in"] - (c.W / 2 - c.lip_over))  # 45 deg lead-in
    d["z_apex"] = -c.floor
    d["z_foot"] = d["z_apex"] - c.v_half_width / math.tan(a)
    d["ext"] = c.chan_w + c.chan_rim
    d["x_min"] = d["x_head"] - d["ext"]
    d["x_max"] = d["x_tail"] + d["ext"]
    return d


def shaft_axis_z(c: C, dshaft: float) -> float:
    """Shaft axis height when it sits on both lined V faces."""
    a = math.radians(c.v_half_deg)
    return dims(c)["z_apex"] - (dshaft / 2 + c.liner) / math.sin(a)


def xslab(prof, x0: float, x1: float) -> Manifold:
    """Extrude a YZ profile from x0 to x1."""
    return cs(prof).extrude(x1 - x0).rotate((90, 0, 90)).translate((x0, 0, 0))


def v_legs_profile(c: C, top_half_w: float, z_top: float):
    """YZ outline of the saddle: a plate (|y| <= top_half_w, z_apex..z_top) on two V legs.
    Every downward-facing surface is at 45 deg or steeper, so it prints V-down without support:
    a 45 deg chamfer runs from the plate's bottom corner down to the leg's outer face."""
    d = dims(c)
    a = math.radians(c.v_half_deg)
    ta = math.tan(a)
    za, zf = d["z_apex"], d["z_foot"]
    vw = c.v_half_width
    yb = vw + c.leg / math.cos(a)               # outer bottom corner of the leg
    # leg outer face y = yb - (z - zf) tan(a); chamfer y = top_half_w - (zc - z), starting 0.05 mm
    # inside the plate so that its edge crosses the floor's bottom face instead of lying on it
    zc = za + 0.05
    z_p = (yb + zf * ta - top_half_w + zc) / (1 + ta)
    y_p = top_half_w - (zc - z_p)
    right = [(0.0, za), (vw, zf), (yb, zf), (y_p, z_p), (top_half_w, zc), (top_half_w, z_top), (0.0, z_top)]
    left = [(-y, z) for y, z in reversed(right[1:-1])]
    return right + left


def ribs(c: C, d: dict) -> list:
    """x ranges of the three saddle ribs: under the head wall, the middle, under the USB end."""
    return [(d["x_head"], d["x_head"] + c.rib_len), (-c.rib_len / 2, c.rib_len / 2),
            (d["x_tail"] - c.rib_len, d["x_tail"])]


def v_notch(c: C, d: dict, lift: float = 0.0):
    """The V-groove as a YZ triangle (apex at z_apex + lift), extended below the foot."""
    a = math.radians(c.v_half_deg)
    za = d["z_apex"] + lift
    zb = d["z_foot"] - 5.0
    yb = (za - zb) * math.tan(a)
    return [(0.0, za), (yb, zb), (-yb, zb)]


def build(c: C) -> dict:
    d = dims(c)
    xi, yi, yo = d["x_in"], d["y_in"], d["y_out"]
    zl, zt = d["z_lip"], d["z_top"]
    m = c.win_margin
    # tray: floor + side walls (to the lip top) + head wall + USB-end corner posts. Parts overlap
    # by ov instead of touching: touching solids stay separate sheets in the mesh (bad STL)
    ov = 0.3
    floor = box(d["x_head"], -yo, -c.floor, d["x_tail"] - d["x_head"], 2 * yo, c.floor)
    walls = Manifold()
    for s in (-1, 1):
        y0 = yi if s > 0 else -yo
        walls += box(d["x_head"], y0, -ov, d["x_tail"] - d["x_head"], c.wall, zl + 2 * ov)
        # lip with a 45 deg lead-in: underside at z_lip, overlap lip_over onto the front face
        yl = c.W / 2 - c.lip_over
        # outer face 0.02 inside the wall's: an edge lying exactly on a face makes a bad mesh
        prof = [(yl, zl), (yo - 0.02, zl), (yo - 0.02, zt), (yi, zt), (yl, zl + c.lip_land)]
        prof = [(s * y, z) for y, z in prof]
        walls += xslab(prof, -xi + c.lip_end_gap, xi - c.lip_end_gap)
    head = box(d["x_head"], -yo, -ov, c.end_wall, 2 * yo, zl + ov)
    posts = Manifold()
    for s in (-1, 1):
        y0 = c.post_inner_y if s > 0 else -yo
        posts += box(xi, y0, -ov, c.post, yo - c.post_inner_y, zl + ov)
    tray = floor + walls + head + posts
    # windows, open to the top, round every side feature (+ the margin)
    cuts = Manifold()
    for name, f in FEATURES.items():
        x0, x1 = f["x"][0] - m, f["x"][1] + m
        if name == "lanyard_side":
            x1 = xi                                      # open to the corner post
        z0 = f["z"][0] - m
        # through the wall and the whole lip (no sliver of lip may bridge the window)
        y_lip = c.W / 2 - c.lip_over - 0.3
        y0 = y_lip if f["side"] > 0 else -yo - 0.5
        cuts += box(x0, y0, z0, x1 - x0, yo + 0.5 - y_lip, 30.0)
    # lanyard slot through the right corner post (threads the tether cord)
    f = END_FEATURES["lanyard_end"]
    cuts += box(xi - 0.5, f["y"][0] - 0.5, f["z"][0] - m, c.post + 1.0, (yi - f["y"][0]) + 0.5,
                (f["z"][1] - f["z"][0]) + 2 * m)
    tray = tray - cuts
    # saddle: three ribs under the tray (plate = the floor); floor windows between them
    sad = Manifold()
    for x0, x1 in ribs(c, d):
        sad += xslab(v_legs_profile(c, yo - 0.2, d["z_apex"] + c.floor / 2), x0 - ov, x1 + ov)
    r = ribs(c, d)
    for (_, a1), (b0, _) in zip(r[:-1], r[1:]):
        tray -= box(a1 + 1.0, -c.floor_win_half, -c.floor - 1, (b0 - a1) - 2.0, 2 * c.floor_win_half, c.floor + 1.5)
    # tie extensions: a block with vertical sides and the same V, rim at the outer end
    ext = Manifold()
    vcut = xslab(v_notch(c, d, lift=0.07), d["x_min"] - 1, d["x_max"] + 1)   # faces 0.05 outside the ribs'
    for x0, x1, xr in ((d["x_min"], d["x_head"] + ov, d["x_min"]),
                       (d["x_tail"] - ov, d["x_max"], d["x_max"] - c.chan_rim)):
        ext += box(x0, -c.ext_half_w, d["z_foot"], x1 - x0, 2 * c.ext_half_w, -d["z_foot"])
        ext += box(xr, -c.ext_half_w, -ov, c.chan_rim, 2 * c.ext_half_w, c.rim_h + ov)   # outer rim
    ext -= vcut
    cradle = tray + sad + ext
    # roll arrow, engraved 0.6 mm into the head-end face: points along the club's face normal,
    # i.e. at the target when the club is soled square (the stick then sits at roll_deg)
    cradle -= arrow(c, d)
    return dict(cradle=cradle, stick=stick(c), _d=d)


def arrow(c: C, d: dict) -> Manifold:
    g = math.radians(c.roll_deg)
    u = np.array([math.sin(g), math.cos(g)])       # face normal in (y, z), see docs/07 §4
    n = np.array([-u[1], u[0]])
    p0 = np.array([-5.0, 3.6])
    p1 = p0 + 11.5 * u
    w = 0.9
    def bar(a, b):
        q = [a + n * w / 2, b + n * w / 2, b - n * w / 2, a - n * w / 2]
        return cs([tuple(v) for v in q]).extrude(0.6).rotate((90, 0, 90)).translate((d["x_head"] - 0.01, 0, 0))
    head1 = p1 - 3.2 * (u * math.cos(math.radians(30)) + n * math.sin(math.radians(30)))
    head2 = p1 - 3.2 * (u * math.cos(math.radians(30)) - n * math.sin(math.radians(30)))
    return bar(p0, p1) + bar(head1, p1) + bar(head2, p1)


def stick(c: C) -> Manifold:
    """StickS3 body (plan corners R3) with the raised front key."""
    from product_cad import rbox
    body = rbox(c.L, c.W, c.T, c.corner_r)
    k = FRONT["key1"]
    key = box(k["x"][0], k["y"][0], c.T, k["x"][1] - k["x"][0], k["y"][1] - k["y"][0], c.key1_h)
    return body + key


def fit_slice(c: C, cradle: Manifold, x0: float = -14.0, length: float = 8.0) -> Manifold:
    """A short slice of the tray cross-section (with lips) to test the stick's fit first."""
    return cradle ^ box(x0, -40, -40, length, 80, 80)


# ------------------------------------------------------------------ checks
def overlap(a: Manifold, b: Manifold) -> float:
    return (a ^ b).volume()


def checks(c: C, s: dict) -> dict:
    d = s["_d"]
    cr, st = s["cradle"], s["stick"]
    out: dict = {}
    out["stick_overlap_mm3"] = overlap(cr, st)
    # every opening stays open: probe boxes just outside the stick, in front of each feature
    probes = {}
    for name, f in FEATURES.items():
        y0 = c.W / 2 if f["side"] > 0 else -c.W / 2 - 3.0
        probes[name] = box(f["x"][0], y0, f["z"][0], f["x"][1] - f["x"][0], 3.0, f["z"][1] - f["z"][0])
    for name, f in END_FEATURES.items():
        probes[name] = box(c.L / 2, f["y"][0], f["z"][0], 3.0, f["y"][1] - f["y"][0], f["z"][1] - f["z"][0])
    for name, f in FRONT.items():
        probes[name] = box(f["x"][0], f["y"][0], c.T, f["x"][1] - f["x"][0], f["y"][1] - f["y"][0], 4.0)
    p = USB_PLUG
    probes["usb_plug"] = box(p["x"][0] + 0.3, p["y"][0], p["z"][0], p["x"][1] - p["x"][0], p["y"][1] - p["y"][0],
                             p["z"][1] - p["z"][0])
    out["blocked"] = {k: round(overlap(cr, v), 3) for k, v in probes.items() if overlap(cr, v) > 1e-3}
    # the lips hold the front face but keep off the screen
    out["lip_to_screen_mm"] = (c.W / 2 - c.lip_over) - FRONT["screen"]["y"][1]
    # shafts
    a = math.radians(c.v_half_deg)
    sh = []
    for dshaft in (c.min_d, 13.0, 14.5, 15.5, c.max_d):
        zc = shaft_axis_z(c, dshaft)
        R = dshaft / 2 + c.liner
        rod = Manifold.cylinder(d["x_max"] - d["x_min"] + 2, dshaft / 2, circular_segments=96).rotate(
            (0, 90, 0)).translate((d["x_min"] - 1, 0, zc))
        lined = Manifold.cylinder(d["x_max"] - d["x_min"] + 2, R - 0.05, circular_segments=96).rotate(
            (0, 90, 0)).translate((d["x_min"] - 1, 0, zc))
        y_contact = R * math.cos(a)
        z_contact = zc + R * math.sin(a)
        sh.append(dict(d=dshaft, axis_z=zc, clash_mm3=overlap(cr, lined), y_contact=y_contact,
                       contact_on_face=bool(y_contact < c.v_half_width - 0.5 and z_contact < d["z_apex"]),
                       gap_to_apex=d["z_apex"] - (zc + dshaft / 2),
                       stick_back_from_axis=-zc, imu_from_axis=c.imu_z - zc,
                       wrap_deg=math.degrees(tie_wrap(c, dshaft)), rod_mm3=overlap(cr, rod)))
    out["shafts"] = sh
    # snap walls: strain at the wall root while the lip passes the stick's edge (cantilever)
    h = d["z_lip"]
    delta = d["y_in"] - (c.W / 2 - c.lip_over)
    out["snap_strain_pct"] = 100 * 1.5 * c.wall * delta / h ** 2
    # printable meshes: closed and with no two sheets touching (slicers merge vertices by position)
    out["mesh_watertight"] = {k: bool(to_trimesh(v).is_watertight) for k, v in
                              (("cradle", cr), ("fit_test", fit_slice(c, cr)))}
    out["dims"] = {k: round(v, 2) for k, v in d.items()}
    out["length_mm"] = d["x_max"] - d["x_min"]
    out["height_mm"] = d["z_top"] - d["z_foot"]
    ok = (out["stick_overlap_mm3"] < 1e-3 and not out["blocked"] and out["lip_to_screen_mm"] >= 1.5
          and all(x["clash_mm3"] < 1e-3 and x["contact_on_face"] and x["gap_to_apex"] > 0.5 for x in sh)
          and out["snap_strain_pct"] <= 1.5 and all(out["mesh_watertight"].values()))
    out["ok"] = bool(ok)
    return out


def tie_wrap(c: C, dshaft: float) -> float:
    """Wrap angle (rad) of a tie on the bare shaft: the tie runs round the convex hull of the
    tie extension's profile and the shaft."""
    from scipy.spatial import ConvexHull
    zc = shaft_axis_z(c, dshaft)
    r = dshaft / 2
    d = dims(c)
    prof = np.array([(c.ext_half_w, 0.0), (-c.ext_half_w, 0.0), (-c.ext_half_w, d["z_foot"]),
                     (c.ext_half_w, d["z_foot"])])
    ang = np.linspace(0, 2 * math.pi, 720, endpoint=False)
    circ = np.column_stack([r * np.cos(ang), zc + r * np.sin(ang)])
    pts = np.vstack([prof, circ])
    hull = ConvexHull(pts)
    on = np.array([i - len(prof) for i in hull.vertices if i >= len(prof)])
    if len(on) == 0:
        return 0.0
    # the hull touches a contiguous arc of the circle: its angular extent
    a = np.sort(ang[on])
    gaps = np.diff(np.concatenate([a, [a[0] + 2 * math.pi]]))
    return 2 * math.pi - gaps.max()


# ------------------------------------------------------------------ mass and loads
def mass_props(c: C, s: dict, dshaft: float = 14.5) -> dict:
    d = s["_d"]
    zc = shaft_axis_z(c, dshaft)
    parts = []
    tm = to_trimesh(s["cradle"])
    m_cr = s["cradle"].volume() / 1000 * c.density
    parts.append(("cradle", m_cr, tm.center_mass, tm.moment_inertia / tm.volume * m_cr))
    # stick: uniform box [A] (its battery and board are not uniform)
    m = c.stick_g
    sx, sy, sz = c.L, c.W, c.T
    parts.append(("stick", m, np.array([0, 0, sz / 2]),
                  m / 12 * np.diag([sy ** 2 + sz ** 2, sx ** 2 + sz ** 2, sx ** 2 + sy ** 2])))
    # liner strip on the V faces and two ties round the shaft (point masses / thin parts)
    slant = c.v_half_width / math.sin(math.radians(c.v_half_deg))
    m_l = 2 * slant * 3 * c.rib_len * c.liner / 1000 * c.liner_density          # a pad per rib
    parts.append(("liner", m_l, np.array([0, 0, (d["z_apex"] + d["z_foot"]) / 2]), np.zeros((3, 3))))
    for x in (d["x_min"] + d["ext"] / 2, d["x_max"] - d["ext"] / 2):
        parts.append(("tie", c.tie_g, np.array([x, 0, zc - dshaft / 2 - 2.0]), np.zeros((3, 3))))
    M = sum(p[1] for p in parts)
    com = sum(p[1] * np.asarray(p[2]) for p in parts) / M
    I = np.zeros((3, 3))
    for _, mm, cc, Ic in parts:
        r = np.asarray(cc) - com
        I += Ic + mm * (np.dot(r, r) * np.eye(3) - np.outer(r, r))
    return dict(shaft_d=dshaft, mass_g=float(M), items=[(p[0], round(float(p[1]), 2)) for p in parts],
                cradle_g=float(m_cr), com_mm=com.tolist(), com_from_axis_mm=[float(com[1]), float(com[2] - zc)],
                I_com_g_mm2=I.tolist(), imu_from_axis_mm=float(c.imu_z - zc))


def tie_capacity(c: C, T_head: float, wrap: float) -> dict:
    """Normal force on the shaft from one tie: band pressure (T x wrap) + the V faces' reaction to
    the band's pull (study_product.band_capacity, with this V angle). The tie is tightened at its
    head under the shaft and slides round the shaft while tightening, so the tension where it
    leaves the shaft is lower by the capstan factor exp(-mu x half the wrap) [A]."""
    a = math.radians(c.v_half_deg)
    cap = lambda T: T * wrap + 2 * T * math.sin(wrap / 2) / math.sin(a)
    T_low = T_head * math.exp(-c.mu_tie * wrap / 2)
    return dict(uniform=cap(T_head), capstan=cap(T_low), t_low=T_low)


def loads(c: C, mp: dict, n: int = 6) -> dict:
    """Clamp demand from simulated swings (study_product.unit_loads) at the design roll."""
    import study_product as sp
    rows = sp.unit_loads(dict(mp), n=n, roll_set=(c.roll_deg,))
    target = [r for r in rows if r["golfer"] in ("beginner", "female_15hcp", "male_avg", "putt")]
    wt = max(target, key=lambda r: r["N_req"])
    wa = max(rows, key=lambda r: r["N_req"])
    # N_req uses study_product.MU; rescale to this cradle's mu if different
    k = sp.MU / c.mu
    return dict(rows=rows, need_target=c.safety * wt["N_req"] * k, need_all=c.safety * wa["N_req"] * k,
                worst_target=f"{wt['golfer']}/{wt['club']}", worst_all=f"{wa['golfer']}/{wa['club']}",
                f_off_max=max(r["F_off"] for r in rows), f_ax_max=max(r["F_ax"] for r in rows))


# ------------------------------------------------------------------ outputs
def export(c: C, s: dict) -> dict:
    OUT.mkdir(parents=True, exist_ok=True)
    files = {"sticks3_cradle.stl": s["cradle"], "sticks3_cradle_fit_test.stl": fit_slice(c, s["cradle"])}
    for name, man in files.items():
        # print orientation: as modelled (V legs on the bed); shift so the bed is z = 0
        lo = man.bounding_box()
        to_trimesh(man.translate((0, 0, -lo[2]))).export(OUT / name)
    return {k: round(v.volume() / 1000 * c.density, 2) for k, v in files.items()}


def draw(c: C, s: dict, ch: dict) -> None:
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from matplotlib.colors import to_rgb

    d = s["_d"]
    dsh = 14.5
    zc = shaft_axis_z(c, dsh)
    shaft = Manifold.cylinder(110, dsh / 2, circular_segments=64).rotate((0, 90, 0)).translate((-60, 0, zc))
    scene = [(to_trimesh(shaft), "#d9d9d9"), (to_trimesh(s["cradle"]), "#e07a2f"),
             (to_trimesh(s["stick"].translate((0, 0, 0))), "#3a3f47")]
    empty = [(to_trimesh(shaft), "#d9d9d9"), (to_trimesh(s["cradle"]), "#e07a2f")]
    fig, axs = plt.subplots(2, 2, figsize=(13, 9), constrained_layout=True)
    views = ((scene, -35, 30, "StickS3 in the cradle on a 14.5 mm shaft (grip to the right)"),
             (empty, -35, 30, "Cradle alone: tray, snap lips, key windows, tie channels"),
             (empty, 90, 8, "Head end, looking toward the grip: the roll arrow"),
             (empty, 150, -25, "From below: V-groove ribs (print on these)"))
    for k, (ax, (sc, az, el, title)) in enumerate(zip(axs.flat, views)):
        if k == 2:
            head_face(ax, c, s, d, zc, dsh)
            continue
        ax.imshow(render(sc, az, el, to_rgb, size=(900, 560), scale=8.0))
        ax.set_axis_off()
        ax.set_title(title, fontsize=11)
    fig.suptitle(f"StickS3 shaft cradle: {ch['length_mm']:.0f} mm long, cradle {ch['mass']['cradle_g']:.1f} g, "
                 f"unit {ch['mass']['mass_g']:.1f} g", fontsize=12)
    fig.savefig(OUT / "sticks3_cradle.png", dpi=110)
    plt.close(fig)

    # cross-sections: through KEY2 (x = 0) and through the lip segment (x = -10), smallest/largest shaft
    fig, axs = plt.subplots(1, 3, figsize=(14, 5.4), constrained_layout=True)
    for ax, (x, dshaft, title) in zip(axs, ((-10.0, c.min_d, f"x = -10 (lips), shaft {c.min_d} mm"),
                                            (-10.0, c.max_d, f"x = -10 (lips), shaft {c.max_d} mm"),
                                            (0.0, 14.5, "x = 0 (KEY2 window), shaft 14.5 mm"))):
        zz = shaft_axis_z(c, dshaft)
        for man, col, al in ((s["cradle"], "#e07a2f", 0.9), (s["stick"], "#3a3f47", 0.55)):
            sec = man.translate((-x, 0, 0)).rotate((0, -90, 0)).slice(0.0)
            for poly in sec.to_polygons():
                poly = np.asarray(poly)
                ax.fill(poly[:, 1], -poly[:, 0], color=col, alpha=al, lw=0.4, ec="#222")
        th = np.linspace(0, 2 * np.pi, 200)
        ax.fill(dshaft / 2 * np.cos(th), zz + dshaft / 2 * np.sin(th), color="#d9d9d9", ec="#555", lw=0.6)
        R = dshaft / 2 + c.liner
        ax.plot(R * np.cos(th), zz + R * np.sin(th), color="#2b2b2b", lw=0.6, ls=":")
        ax.set_aspect("equal")
        ax.set_xlim(-18, 18)
        ax.set_ylim(zz - dshaft / 2 - 3, d["z_top"] + 3)
        ax.grid(True, lw=0.3, color="#ddd")
        ax.set_title(title, fontsize=10)
        ax.set_xlabel("y, across (mm)")
        ax.set_ylabel("z, from the stick's back (mm)")
    fig.savefig(OUT / "sticks3_cradle_section.png", dpi=130)
    plt.close(fig)


def head_face(ax, c: C, s: dict, d: dict, zc: float, dsh: float) -> None:
    """The head-end face seen from the head end (looking toward the grip), cut through the
    engraved arrow, with the stick's outline and the shaft."""
    sec = s["cradle"].translate((-(d["x_head"] + 0.3), 0, 0)).rotate((0, -90, 0)).slice(0.0)
    # looking from the head toward +x: +y is to the viewer's LEFT, so plot -y
    for poly in sec.to_polygons():
        poly = np.asarray(poly)
        ax.fill(-poly[:, 1], -poly[:, 0], color="#e07a2f", lw=0.4, ec="#222")
    W, T = c.W / 2, c.T
    ax.plot([-W, W, W, -W, -W], [0, 0, T, T, 0], color="#3a3f47", lw=1.0, ls="--")
    th = np.linspace(0, 2 * np.pi, 200)
    ax.fill(dsh / 2 * np.cos(th), zc + dsh / 2 * np.sin(th), color="#d9d9d9", ec="#555", lw=0.6)
    ax.text(-W - 1.0, T + 3.8, "engraved arrow: turn the cradle until it points at\nthe target, with the club soled square",
            fontsize=8, color="#1d3557")
    ax.text(W + 1.0, T / 2, "screen\nfaces up", ha="left", va="center", fontsize=8, color="#3a3f47")
    ax.text(-W - 1.0, T / 2, "KEY2\nside", ha="right", va="center", fontsize=8, color="#3a3f47")
    ax.text(0, zc - dsh / 2 - 2.0, f"shaft {dsh} mm", ha="center", va="top", fontsize=8)
    ax.set_aspect("equal")
    ax.set_xlim(-24, 20)
    ax.set_ylim(zc - dsh / 2 - 5, d["z_top"] + 5)
    ax.set_axis_off()
    ax.set_title("Head end, looking toward the grip: the roll arrow", fontsize=11)


def accuracy(c: C, n: int = 20) -> dict:
    """v0.3 accuracy (simulator, p95 errors) with the IMU where this cradle puts it, against the
    design's mount (13 mm from the axis, 0.205 m below the hands). Target golfers only."""
    from swingsim.config import BMI270_CRT, MOUNTS, Mount, SensorSetup
    from swingsim.scenarios import Design, run_jobs
    kw = dict(sat_reconstruct=True, speed_method="omega", club_lever=True,
              impact_jerk_g_per_ms=6.0, impact_gyro_drop_dps_per_ms=80.0)
    d = dims(c)
    # the cradle's grip end sits at the grip's end (0.27 m from the butt; hands 0.09 m from it)
    along = -(0.27 + d["x_max"] / 1000 - 0.09)
    r = (c.imu_z - shaft_axis_z(c, 14.5)) / 1000
    designs = {"design (13 mm)": MOUNTS["shaft60"],
               f"cradle ({r * 1000:.0f} mm)": Mount("cradle", along_shaft_from_hands_m=along, radial_offset_m=r,
                                                    roll_deg=c.roll_deg)}
    pairs = [("beginner", "driver"), ("female_15hcp", "driver"), ("male_avg", "driver"), ("male_avg", "7iron")]
    out = {}
    for name, mount in designs.items():
        des = Design(name, SensorSetup(imu=BMI270_CRT, odr_hz=1600, mount=mount, mount_cal_residual_deg=0.7), kw)
        rows = run_jobs([("swing", g, cl, des, 500 + i, "normal") for g, cl in pairs for i in range(n)])
        res = {}
        for g, cl in pairs:
            rr = [x for x in rows if x["golfer"] == g and x["club"] == cl and x.get("detected")]
            p95 = lambda k: float(np.nanpercentile(np.abs([x[f"err_{k}"] for x in rr]), 95)) if rr else float("nan")
            res[f"{g}/{cl}"] = dict(detected=f"{len(rr)}/{n}", impact=sum(bool(x.get("impact_detected")) for x in rr),
                                    tempo=p95("tempo_ratio"), back_ms=p95("backswing_s"), down_ms=p95("downswing_s"),
                                    speed_pct=p95("head_speed_mph"), face_deg=p95("face_angle_open_deg"),
                                    acc_sat_ms=float(np.median([x.get("q_accel_saturated_ms", 0) for x in rr])) if rr else 0)
        out[name] = res
    return out


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--no-loads", action="store_true", help="skip the simulated-swing clamp check")
    ap.add_argument("--accuracy", action="store_true", help="also compare v0.3 accuracy at this IMU radius (~2 min)")
    a = ap.parse_args(argv)
    c = C()
    s = build(c)
    ch = checks(c, s)
    ch["mass"] = mass_props(c, s)
    mp = ch["mass"]
    print(f"fit: stick overlap {ch['stick_overlap_mm3']:.3f} mm3, blocked openings: {ch['blocked'] or 'none'}, "
          f"lip {ch['lip_to_screen_mm']:.1f} mm clear of the screen, snap strain {ch['snap_strain_pct']:.2f} % (<= 1.5 %)")
    for x in ch["shafts"]:
        print(f"shaft {x['d']:4.1f} mm: clash {x['clash_mm3']:.3f} mm3, contact y {x['y_contact']:.1f} mm "
              f"{'on' if x['contact_on_face'] else 'OFF'} the faces, gap to apex {x['gap_to_apex']:.1f} mm, "
              f"stick back {x['stick_back_from_axis']:.1f} mm and IMU {x['imu_from_axis']:.1f} mm from the axis [A], "
              f"tie wrap {x['wrap_deg']:.0f} deg")
    print(f"size {ch['length_mm']:.1f} x {2 * ch['dims']['y_out']:.1f} mm, {ch['height_mm']:.1f} mm tall; "
          f"mass: " + ", ".join(f"{k} {v} g" for k, v in mp["items"]) + f" -> {mp['mass_g']:.1f} g (HR-2 <= 35 g)")
    ok = ch["ok"] and mp["mass_g"] <= 35.0
    if not a.no_loads:
        L = loads(c, mp)
        ch["loads"] = {k: v for k, v in L.items() if k != "rows"}
        ch["loads"]["rows"] = [{k: (round(v, 2) if isinstance(v, float) else v) for k, v in r.items()}
                               for r in L["rows"]]
        wraps = [x["wrap_deg"] for x in ch["shafts"]]
        caps = [tie_capacity(c, c.tie_tension, math.radians(w)) for w in wraps]
        two_low = 2 * min(k["capstan"] for k in caps)
        two_hi = 2 * max(k["uniform"] for k in caps)
        per_n = two_low / c.tie_tension                     # normal force per N of head tension (worst shaft)
        ch["ties"] = dict(t_head=c.tie_tension, two_ties_normal_min=two_low, two_ties_normal_max=two_hi,
                          ok_target=bool(two_low >= L["need_target"]), ok_all=bool(two_low >= L["need_all"]),
                          t_needed_target=L["need_target"] / per_n, t_needed_all=L["need_all"] / per_n,
                          t_needed_target_rubber=L["need_target"] * c.mu / c.mu_rubber / per_n)
        print(f"clamp demand ({c.safety} x peak / mu {c.mu}): target golfers {L['need_target']:.0f} N "
              f"({L['worst_target']}), all incl. tour {L['need_all']:.0f} N ({L['worst_all']}); "
              f"pull-off force on the unit up to {L['f_off_max']:.1f} N")
        print(f"two ties at {c.tie_tension:.0f} N: {two_low:.0f}-{two_hi:.0f} N normal "
              f"-> {'OK' if ch['ties']['ok_target'] else 'TOO WEAK'} for target golfers, "
              f"{'OK' if ch['ties']['ok_all'] else 'not enough'} for all; tension needed per tie: "
              f"{ch['ties']['t_needed_target']:.0f} N for target golfers ({ch['ties']['t_needed_target_rubber']:.0f} N "
              f"with a rubber liner, mu {c.mu_rubber}), {ch['ties']['t_needed_all']:.0f} N for all")
        ok &= ch["ties"]["ok_target"]
    if a.accuracy:
        ch["accuracy"] = accuracy(c)
        print("v0.3 accuracy, p95 |error| (20 simulated swings each; PR-1 tempo <= 0.10, PR-3 speed <= 5 %, PR-4 face <= 2 deg):")
        for name, res in ch["accuracy"].items():
            for k, v in res.items():
                print(f"  {name:<16} {k:<20} detected {v['detected']}, impacts {v['impact']}, tempo {v['tempo']:.3f}, "
                      f"back {v['back_ms']:.1f} ms, down {v['down_ms']:.1f} ms, speed {v['speed_pct']:.1f} %, "
                      f"face {v['face_deg']:.2f} deg, accel clipped {v['acc_sat_ms']:.0f} ms (median)")
    ch["stl_mass_g"] = export(c, s)
    draw(c, s, ch)
    ch["geometry_ok"] = ch.pop("ok")
    (OUT / "sticks3_cradle.json").write_text(json.dumps(dict(params=asdict(c), ok=bool(ok), **ch), indent=1,
                                                         default=lambda o: o.tolist() if hasattr(o, "tolist") else str(o)))
    print(f"{'OK' if ok else 'PROBLEM'}; STL + drawings + sticks3_cradle.json -> {OUT}")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())

"""Part 3: parametric model of the clip-on unit (docs/05_product_design.md).

Builds the case, the shaft clamp and the internal parts as solids (manifold3d), then
  * checks the fit: parts inside the case with clearance, no part overlaps another,
    antenna keep-out, clamp works on every shaft from MIN_D to MAX_D;
  * computes mass, centre of mass and inertia about the shaft axis (for
    study_product.py: clamp loads, mount resonance, swing weight);
  * writes printable STLs of the case top, case bottom + foot and clamp arm,
    and drawings (iso view, cross-section at the clamp, plan view of the layout).

Frame (mm): X along the shaft, + toward the butt end (grip); Y across; Z away from
the shaft, out of the screen. Origin: centre of the case's bottom face.
The IMU sits on the PCB with its axes as in the StickS3 (Y along the shaft toward
the butt, Z out of the screen), so the firmware and simulator conventions carry over.

    python product_cad.py            # checks + mass properties + STL + drawings
"""
from __future__ import annotations

import json
import math
from dataclasses import asdict, dataclass, field
from pathlib import Path

import manifold3d
import numpy as np
import trimesh
from manifold3d import CrossSection, Manifold

OUT = Path(__file__).resolve().parent / "out" / "cad"


# ------------------------------------------------------------------ parameters
@dataclass
class P:
    # case [A]
    L: float = 52.0            # along the shaft
    W: float = 25.0
    wall: float = 1.4
    corner_r: float = 3.0
    window_t: float = 0.8      # PMMA cover window over the display
    split_z: float = 7.9       # case bottom / top split (PCB underside); v0.3: 5.0 mm cell
    # shaft range the clamp must fit (mm): junior / taper below grip ... oversize
    min_d: float = 12.5
    max_d: float = 16.5
    # V-groove foot under the case
    v_half_deg: float = 50.0   # half-angle of the V, from the vertical
    foot_len: float = 30.0
    foot_depth: float = 7.5
    pad_t: float = 1.0         # TPU liner on the V faces
    # band clamp v0.2: 0.3 mm stainless ladder band (holes every hole_pitch) with a 0.5 mm TPU
    # lining; an over-centre lever on the +Y side pulls the hooked hole through a spring, so the
    # band tension is set by the spring, not by how tight the user makes it
    band_t: float = 0.8
    band_w: float = 10.0       # along the shaft
    hole_pitch: float = 1.5
    n_holes: int = 6
    lever_stroke: float = 6.0  # mm the lever pulls the band end
    spring_k: float = 40.0     # N/mm (v0.3; v0.2 had 35 N/mm and no margin)
    t_min_needed: float = 110.0  # N: study_product.py B needs 99 N for target golfers, + 10 % margin
    # v0.1 thumbscrew, kept for the comparison: thread travel available
    travel_v01: float = 5.0
    # snap fits case top -> bottom (sized in clamp_mech.Snap): hooks on the long walls at x = +-snap_x
    snap_x: float = 19.0


def parts_layout(p: P) -> dict:
    """Internal parts as boxes (x0, y0, z0, sx, sy, sz) and masses (g).
    Stack in z: bottom wall | battery | bottom-side parts | PCB | module | display | window."""
    xi = p.L / 2 - p.wall            # inner half-length
    z_bat0 = p.wall + 0.2            # 0.2 mm foam under the battery
    pcb_z0 = p.split_z
    pcb_t = 0.8
    mod_t = 2.4                      # ESP32-S3-MINI-1 height [datasheet]
    disp_t = 1.6
    disp_z0 = pcb_z0 + pcb_t + mod_t + 0.2
    lay = {
        # ESP32-S3-MINI-1-N4R2, 15.4 x 20.5 x 2.4 mm [datasheet]; antenna end at -X board edge
        "module": ((-xi + 1.0, -7.7, pcb_z0 + pcb_t, 20.5, 15.4, mod_t), 1.6),
        # ER-TFT1.14-2: 1.14" 135x240 IPS (ST7789), outline 31.0 x 17.6 x 1.6 [DS]; mass [A]
        "display": ((-14.4, -8.8, disp_z0, 31.0, 17.6, disp_t), 2.0),
        "pcb": ((-xi + 1.0, -10.5, pcb_z0, 2 * xi - 2.0, 21.0, pcb_t), None),  # mass from FR4 volume
        # LSM6DSV320X LGA-14L 2.5 x 3 x 0.83 on the PCB underside, centred
        "imu": ((-1.5, -1.25, pcb_z0 - 0.83, 3.0, 2.5, 0.83), 0.02),
        # LiPo 502030 with PCM: 5.0 x 20 x 30 mm, 250 mAh [DS]; 3.5-5 g by maker -> 4.5 g;
        # kept 3 mm clear of the antenna zone
        "battery": ((-14.5, -10.0, z_bat0, 30.0, 20.0, 5.0), 4.5),
        # USB-C HRO TYPE-C-31-M-12 under the PCB at the +X end: 8.94 x 7.35 [DS], 3.2 high [A]
        "usb_c": ((xi - 7.35, -4.47, pcb_z0 - 3.2, 7.35, 8.94, 3.2), 0.6),
        # charger, LDO, ESD, Q1/Q2, D1/D2 and passives under the PCB (keep-out box, hw/design.py)
        "power_ics": ((-12.0, 2.0, pcb_z0 - 1.1, 11.0, 7.5, 1.1), 0.3),
        # front key (KEY1) tact switch on the PCB top at the +X end; side key (KEY2) on the +Y edge
        "key1": ((xi - 6.0, -2.0, pcb_z0 + pcb_t, 4.0, 4.0, 2.0), 0.15),
        "key2": ((-2.0, 10.5 - 3.5, pcb_z0 + pcb_t, 4.0, 3.5, 1.8), 0.15),
    }
    antenna = (-xi + 1.0, -7.7, 6.0)   # x0, y0, length of the antenna end of the module
    return dict(boxes=lay, antenna=antenna, window_z0=disp_z0 + disp_t,
                height=disp_z0 + disp_t + p.window_t)


# ------------------------------------------------------------------ solids
def cs(pts) -> CrossSection:
    """2D polygon, wound counter-clockwise (manifold keeps only positive-area loops)."""
    pts = np.asarray(pts, float)
    area = 0.5 * np.sum(pts[:, 0] * np.roll(pts[:, 1], -1) - np.roll(pts[:, 0], -1) * pts[:, 1])
    return CrossSection([(pts if area > 0 else pts[::-1]).tolist()])


def box(x0, y0, z0, sx, sy, sz) -> Manifold:
    return Manifold.cube((sx, sy, sz)).translate((x0, y0, z0))


def rbox(sx, sy, sz, r, z0=0.0) -> Manifold:
    """Box centred in XY, corners rounded about Z."""
    pts = []
    for cx, cy, a0 in ((sx / 2 - r, sy / 2 - r, 0), (-sx / 2 + r, sy / 2 - r, 90),
                       (-sx / 2 + r, -sy / 2 + r, 180), (sx / 2 - r, -sy / 2 + r, 270)):
        for k in range(9):
            a = math.radians(a0 + k * 90 / 8)
            pts.append((cx + r * math.cos(a), cy + r * math.sin(a)))
    return cs(pts).extrude(sz).translate((0, 0, z0))


def shaft_center_z(p: P, d: float) -> float:
    """Shaft axis height below the case bottom when it sits in the lined V."""
    a = math.radians(p.v_half_deg)
    return -(d / 2 + p.pad_t) / math.sin(a)


def build(p: P, d: float) -> dict:
    lay = parts_layout(p)
    H = lay["height"]
    outer = rbox(p.L, p.W, H, p.corner_r)
    inner = rbox(p.L - 2 * p.wall, p.W - 2 * p.wall, H - 2 * p.wall, max(0.5, p.corner_r - p.wall), z0=p.wall)
    # display / window pocket through the top wall
    dx0, dy0, dz0, dsx, dsy, dsz = lay["boxes"]["display"][0]
    win = box(dx0 - 0.3, dy0 - 0.3, lay["window_z0"], dsx + 0.6, dsy + 0.6, p.window_t + 0.01)
    under_win = box(dx0 - 0.2, dy0 - 0.2, H - p.wall - 0.01, dsx + 0.4, dsy + 0.4, p.wall)
    key_hole = Manifold.cylinder(p.wall + 0.2, 2.6, circular_segments=32).translate(
        (p.L / 2 - p.wall - 4.0, 0, H - p.wall - 0.1))
    shell = outer - inner - win - under_win - key_hole
    # side key hole (+Y wall) and USB-C opening (+X wall)
    shell = shell - box(-2.5, p.W / 2 - p.wall - 0.1, p.split_z + 0.8, 5.0, p.wall + 0.2, 2.2)
    shell = shell - box(p.L / 2 - p.wall - 0.1, -4.6, p.split_z - 3.3, p.wall + 0.2, 9.2, 3.4)
    case_bottom = shell ^ box(-p.L, -p.W, -1, 2 * p.L, 2 * p.W, p.split_z + 1)
    case_top = shell - box(-p.L, -p.W, -1, 2 * p.L, 2 * p.W, p.split_z + 1)

    # foot with the V-groove (profile in the YZ plane, extruded along X)
    a = math.radians(p.v_half_deg)
    half_top = p.W / 2 - 0.5
    half_bot = half_top - 1.5
    prof = cs([(-half_top, 0.0), (half_top, 0.0), (half_bot, -p.foot_depth), (-half_bot, -p.foot_depth)])
    v_depth = p.foot_depth + 1.0
    vee = cs([(0.0, 0.0), (v_depth * math.tan(a), -v_depth), (-v_depth * math.tan(a), -v_depth)])
    foot = along_x(prof - vee, p.foot_len)
    pads2d = (vee - vee.translate((0.0, -p.pad_t / math.sin(a)))) \
        ^ CrossSection.square((2 * half_top, p.foot_depth)).translate((-half_top, -p.foot_depth))
    pads = along_x(pads2d, p.foot_len - 2.0)

    # shaft, seated in the lined V
    zc = shaft_center_z(p, d)
    shaft = Manifold.cylinder(p.L + 40, d / 2, circular_segments=64).rotate((0, 90, 0)).translate(
        (-(p.L + 40) / 2, 0, zc))

    # band: lined stainless strap from the -Y anchor, under the shaft, to the +Y tension block
    bp = band_path(p, d)
    band = along_x(strip(bp["pts"], p.band_t), p.band_w)
    # lever housing on the +Y side of the foot; the lever (closed) lies along it, axis along X
    blk_y0 = half_bot - 0.5
    block = box(-p.band_w / 2 - 2.0, blk_y0, -p.foot_depth - 0.5, p.band_w + 4.0, 3.0, 5.5)
    lever = box(-9.0, blk_y0 + 3.0, -p.foot_depth - 0.5, 18.0, 2.2, 4.5)       # closed position
    foot = foot + block

    parts = {k: box(*v[0]) for k, v in lay["boxes"].items()}
    sn = snap_solids(p)
    case_top = case_top + sn["hooks"]
    case_bottom = case_bottom - sn["recesses"]
    parts["pcb"] = parts["pcb"] - sn["notches"]
    window = box(dx0 - 0.25, dy0 - 0.25, lay["window_z0"], dsx + 0.5, dsy + 0.5, p.window_t)
    return dict(case_bottom=case_bottom + foot, case_top=case_top, window=window, pads=pads,
                band=band, lever=lever, shaft=shaft, **parts,
                _layout=lay, _zc=zc, _H=H, _band=bp, _snap=sn)


def snap_solids(p: P) -> dict:
    """Four cantilever hooks hanging from the case top inside the long walls, at x = +-snap_x.
    Each hook's lip sits in a blind recess in the bottom shell's inner wall (the wall stays closed
    for IP54). The beam is clear of the wall by 0.05 mm when assembled; the PCB is notched where
    the hook roots pass its edge. Also returns each beam's swept volume while it snaps in
    (deflected inward by the undercut), for the clash check."""
    from clamp_mech import Snap
    s = Snap()
    yi = p.W / 2 - p.wall                        # inner face of the long walls
    z_tip = p.split_z - s.l                      # free end of the beam
    lip_h = 1.0
    hooks, recesses, notches, sweeps = [], [], [], []
    for sx in (-1, 1):
        x0 = sx * p.snap_x - s.b / 2
        for sy in (-1, 1):
            y_wall = sy * yi                     # wall face (y > 0: +Y wall)

            def ybox(y_a, y_b, z0, dz, xx0=x0, dx=s.b):
                lo, hi = sorted((y_a, y_b))
                return box(xx0, lo, z0, dx, hi - lo, dz)
            y_face = y_wall - sy * 0.05          # beam's outer face, 0.05 mm off the wall
            y_back = y_face - sy * s.h
            beam = ybox(y_back, y_face, z_tip, s.l)
            root = ybox(y_back, y_wall + sy * 0.01, p.split_z, 1.6)        # ties the beam to the top wall
            # lip profile (YZ): lead-in ramp at lead_deg to the insertion direction, flat, retaining face at
            # retain_deg (the angles clamp_mech.check_snap uses for the assembly and retention forces)
            u = s.undercut
            z_lead = u / math.tan(math.radians(s.lead_deg))
            z_ret = u / math.tan(math.radians(s.retain_deg))
            prof = [(y_face, z_tip), (y_face + sy * u, z_tip + z_lead), (y_face + sy * u, z_tip + lip_h - z_ret),
                    (y_face, z_tip + lip_h), (y_face - sy * 0.2, z_tip + lip_h), (y_face - sy * 0.2, z_tip)]
            lip = along_x(cs(prof), s.b).translate((sx * p.snap_x, 0, 0))
            hooks += [beam, root, lip]
            recesses.append(ybox(y_wall - sy * 0.01, y_wall + sy * (s.undercut + 0.1), z_tip - 0.1, lip_h + 0.2,
                                 x0 - 0.2, s.b + 0.4))
            notches.append(ybox(y_back - sy * 0.3, y_wall, p.split_z - 0.1, 1.0, x0 - 0.3, s.b + 0.6))
            sweeps.append(ybox(y_back - sy * s.undercut, y_face, z_tip, s.l))
    u = lambda xs: Manifold.batch_boolean(xs, manifold3d.OpType.Add) if len(xs) > 1 else xs[0]
    return dict(hooks=u(hooks), recesses=u(recesses), notches=u(notches), sweeps=u(sweeps), snap=s)


def along_x(cs: CrossSection, length: float) -> Manifold:
    """Extrude a YZ profile (2D x -> Y, 2D y -> Z) along X, centred on x = 0."""
    return cs.extrude(length).rotate((90, 0, 90)).translate((-length / 2, 0, 0))


def strip(pts: np.ndarray, t: float) -> CrossSection:
    """A strip of thickness t on the outer side of a polyline (2D, YZ)."""
    pts = np.asarray(pts)
    n = np.zeros_like(pts)
    seg = np.diff(pts, axis=0)
    seg /= np.linalg.norm(seg, axis=1)[:, None]
    nn = np.column_stack([seg[:, 1], -seg[:, 0]])       # right-hand normal (outside of the loop)
    n[:-1] += nn
    n[1:] += nn
    n /= np.linalg.norm(n, axis=1)[:, None]
    outer = pts + t * n
    return cs(np.vstack([pts, outer[::-1]]))


def band_path(p: P, d: float, n_arc: int = 48) -> dict:
    """Band centre-line in YZ: anchor (-Y) -> tangent -> arc under the shaft -> tangent -> anchor (+Y).
    Returns the points, the band length and the wrap angle (contact arc on the shaft)."""
    half_bot = p.W / 2 - 0.5 - 1.5
    zc = shaft_center_z(p, d)
    R = d / 2                                      # band inner face on the shaft surface
    A1 = np.array([-(half_bot - 0.8), -p.foot_depth + 0.2])
    A2 = np.array([half_bot - 0.8, -p.foot_depth + 0.2])
    C = np.array([0.0, zc])

    def tangent(A, side):
        v = A - C
        dist = np.linalg.norm(v)
        beta = math.acos(R / dist)
        phi = math.atan2(v[1], v[0])
        return phi - side * beta                  # lower tangent point angle

    t1 = tangent(A1, -1)                           # -Y side
    t2 = tangent(A2, +1)                           # +Y side
    # arc from t1 (left, e.g. ~ -140 deg) down through -90 to t2 (right, e.g. ~ -40 deg)
    a1 = t1 if t1 < 0 else t1 - 2 * math.pi
    a2 = t2
    angs = np.linspace(a1, a2, n_arc)
    arc = C + R * np.column_stack([np.cos(angs), np.sin(angs)])
    pts = np.vstack([A1, arc, A2])
    length = float(np.sum(np.linalg.norm(np.diff(pts, axis=0), axis=1)))
    return dict(pts=pts, length=length, wrap_rad=float(a2 - a1), zc=zc)

# ------------------------------------------------------------------ checks
# g/cm^3: PC/ABS case, PMMA window, TPU pads, band (0.3 steel + 0.5 TPU), lever, FR4
DENSITY = {"case_bottom": 1.15, "case_top": 1.15, "window": 1.18, "pads": 1.20, "band": 3.71,
           "lever": 2.0, "pcb": 1.85}   # lever: glass-filled nylon with a steel pin and spring (avg)


def checks(p: P) -> list[dict]:
    res = []
    lay = parts_layout(p)
    for d in (p.min_d, (p.min_d + p.max_d) / 2, p.max_d):
        s = build(p, d)
        inner_names = [k for k in lay["boxes"]]
        solid = ["case_bottom", "case_top", "window"]
        clash = []
        for i, a in enumerate(inner_names):
            for b in inner_names[i + 1:]:
                if b == "imu" and a == "pcb" or a == "imu" and b == "pcb":
                    continue
                v = (s[a] ^ s[b]).volume()
                if v > 1e-6 and not ({a, b} <= {"pcb", "module", "key1", "key2", "usb_c", "power_ics"}
                                     and ("pcb" in (a, b))):
                    clash.append(f"{a}/{b} {v:.2f} mm3")
            for c in solid:
                v = (s[a] ^ s[c]).volume()
                if v > 1e-6:
                    clash.append(f"{a}/{c} {v:.2f} mm3")
        # parts touching the PCB are mounted on it; everything else needs >= 0.2 mm
        gaps = []
        for a in ("battery", "display"):
            for b in ("case_bottom", "case_top"):
                g = s[a].min_gap(s[b], 5.0)
                if g < 0.19:
                    gaps.append(f"{a}-{b} {g:.2f} mm")
        # snap hooks: assembled, they touch nothing but the top shell; while snapping in, the swept
        # beam stays clear of every internal part
        sn = s["_snap"]
        v = (sn["hooks"] ^ s["case_bottom"]).volume()
        if v > 1e-6:
            clash.append(f"snap hooks/case_bottom {v:.3f} mm3")
        for k in inner_names:
            v = ((sn["hooks"] + sn["sweeps"]) ^ s[k]).volume()
            if v > 1e-6:
                clash.append(f"snap hooks (incl. snapping-in sweep)/{k} {v:.3f} mm3")
        shaft_body = s["shaft"].min_gap(s["case_bottom"], 10.0)        # hard plastic never touches
        shaft_overlap = (s["shaft"] ^ (s["case_bottom"] + s["pads"] + s["band"])).volume()
        band_foot = (s["band"] ^ s["case_bottom"]).volume()               # only the anchor ends
        screw_v = (s["lever"] ^ (s["shaft"] + s["pads"] + s["band"])).volume()
        res.append(dict(d=d, clash=clash, gaps=gaps, shaft_center_z=s["_zc"],
                        shaft_to_hard_case_mm=shaft_body, shaft_overlap_mm3=shaft_overlap,
                        band_in_foot_mm3=band_foot, screw_hits_shaft_mm3=screw_v,
                        band_len=s["_band"]["length"], wrap_deg=math.degrees(s["_band"]["wrap_rad"])))
    return res


def clamp_check(p: P, ch: list[dict]) -> dict:
    """v0.2 ladder band + over-centre lever + spring: range, tension and diameter window per hole."""
    lens = [c["band_len"] for c in ch]
    take_up = max(lens) - min(lens)
    window = p.lever_stroke - p.t_min_needed / p.spring_k       # slack a hole may leave and still reach t_min
    ladder_range = (p.n_holes - 1) * p.hole_pitch + window
    t_min, t_max = p.spring_k * (p.lever_stroke - window), p.spring_k * p.lever_stroke
    d_per_mm = (max(c["d"] for c in ch) - min(c["d"] for c in ch)) / take_up   # shaft mm per mm of band
    return dict(take_up=take_up, window=window, ladder_range=ladder_range, range_ok=ladder_range >= take_up,
                t_min=t_min, t_max=t_max, tension_ok=t_min >= p.t_min_needed and window >= p.hole_pitch,
                d_window=window * d_per_mm, ok=ladder_range >= take_up and t_min >= p.t_min_needed
                and window >= p.hole_pitch)


def antenna_check(p: P) -> dict:
    """Plan-view keep-out: no battery, display, USB-C or key within 3 mm of the antenna end."""
    lay = parts_layout(p)
    ax0, ay0, alen = lay["antenna"]
    zone = (ax0 - 3, ax0 + alen + 3, ay0 - 3, ay0 + 15.4 + 3)
    hits = []
    for k in ("battery", "display", "usb_c", "key1", "key2", "power_ics"):
        x0, y0, _, sx, sy, _ = lay["boxes"][k][0]
        if x0 < zone[1] and x0 + sx > zone[0] and y0 < zone[3] and y0 + sy > zone[2]:
            hits.append(k)
    return dict(zone=zone, hits=hits)


def mass_props(p: P, d: float) -> dict:
    s = build(p, d)
    lay = s["_layout"]
    tot_m, mom, items = 0.0, np.zeros(3), []
    meshes = {}
    for k, man in s.items():
        if k.startswith("_") or k == "shaft":
            continue
        if k in DENSITY:
            m = man.volume() / 1000 * DENSITY[k]
        else:
            m = lay["boxes"][k][1]
        tm = to_trimesh(man)
        if tm.volume <= 0:
            raise ValueError(f"part {k} has no volume (bad solid)")
        meshes[k] = (tm, m)
        c = tm.center_mass
        tot_m += m
        mom += m * c
        items.append((k, round(m, 2)))
    com = mom / tot_m
    # inertia about the shaft axis (line along X through (0, 0, zc)); each part as its own
    # mesh inertia (uniform density scaled to its mass) + parallel axis
    I_axis = 0.0
    I_com = np.zeros((3, 3))
    for k, (tm, m) in meshes.items():
        if tm.volume <= 0:
            continue
        Ik = tm.moment_inertia / tm.volume * m          # about the part's own COM (g mm^2)
        c = tm.center_mass
        r = c - com
        I_com += Ik + m * (np.dot(r, r) * np.eye(3) - np.outer(r, r))
        dy, dz = c[1], c[2] - s["_zc"]
        I_axis += Ik[0, 0] + m * (dy * dy + dz * dz)
    imu_box = lay["boxes"]["imu"][0]
    imu_c = np.array([imu_box[0] + imu_box[3] / 2, imu_box[1] + imu_box[4] / 2, imu_box[2] + imu_box[5] / 2])
    return dict(shaft_d=d, mass_g=tot_m, items=items, com_mm=com.tolist(),
                com_from_axis_mm=[com[1], com[2] - s["_zc"]],
                I_axis_g_mm2=I_axis, I_com_g_mm2=I_com.tolist(),
                imu_from_axis_mm=[imu_c[1], imu_c[2] - s["_zc"]], imu_x_mm=imu_c[0],
                height_mm=s["_H"], height_above_shaft_mm=s["_H"] - (s["_zc"] + d / 2))


def to_trimesh(m: Manifold) -> trimesh.Trimesh:
    mesh = m.to_mesh()
    return trimesh.Trimesh(np.asarray(mesh.vert_properties)[:, :3], np.asarray(mesh.tri_verts), process=True)


# ------------------------------------------------------------------ outputs
def render(scene, az_deg: float, el_deg: float, to_rgb, size=(900, 620), scale=10.0) -> np.ndarray:
    """Orthographic z-buffer render of [(trimesh, colour)], Lambert shading, white background."""
    az, el = math.radians(az_deg), math.radians(el_deg)
    Rz = np.array([[math.cos(az), -math.sin(az), 0], [math.sin(az), math.cos(az), 0], [0, 0, 1]])
    Rx = np.array([[1, 0, 0], [0, math.cos(el), -math.sin(el)], [0, math.sin(el), math.cos(el)]])
    # world -> view: rotate about Z (azimuth), then tilt; view looks along -Y'
    R = Rx @ Rz
    W, H = size
    img = np.ones((H, W, 3))
    zbuf = np.full((H, W), -np.inf)
    light = np.array([0.3, 0.5, 0.8]); light /= np.linalg.norm(light)
    for tm, col in scene:
        v = tm.vertices @ R.T
        # screen: x right, y up = view z; depth = -view y (toward the viewer is larger)
        sx = v[:, 0] * scale + W / 2
        sy = H / 2 - v[:, 2] * scale + 40
        depth = -v[:, 1]
        n = tm.face_normals @ R.T
        shade = 0.30 + 0.70 * np.abs(n @ np.array([light[0], -light[2], light[1]]))
        base = np.array(to_rgb(col))
        for f, sh in zip(tm.faces, shade):
            x, y, z = sx[f], sy[f], depth[f]
            x0, x1 = int(max(0, np.floor(x.min()))), int(min(W - 1, np.ceil(x.max())))
            y0, y1 = int(max(0, np.floor(y.min()))), int(min(H - 1, np.ceil(y.max())))
            if x1 < x0 or y1 < y0:
                continue
            den = (y[1] - y[2]) * (x[0] - x[2]) + (x[2] - x[1]) * (y[0] - y[2])
            if abs(den) < 1e-12:
                continue
            gx, gy = np.meshgrid(np.arange(x0, x1 + 1) + 0.5, np.arange(y0, y1 + 1) + 0.5)
            l1 = ((y[1] - y[2]) * (gx - x[2]) + (x[2] - x[1]) * (gy - y[2])) / den
            l2 = ((y[2] - y[0]) * (gx - x[2]) + (x[0] - x[2]) * (gy - y[2])) / den
            l3 = 1 - l1 - l2
            inside = (l1 >= 0) & (l2 >= 0) & (l3 >= 0)
            if not inside.any():
                continue
            zz = l1 * z[0] + l2 * z[1] + l3 * z[2]
            sub = zbuf[y0:y1 + 1, x0:x1 + 1]
            upd = inside & (zz > sub)
            sub[upd] = zz[upd]
            img[y0:y1 + 1, x0:x1 + 1][upd] = np.clip(base * sh, 0, 1)
    return img


def export(p: P, d: float):
    OUT.mkdir(parents=True, exist_ok=True)
    s = build(p, d)
    for k in ("case_bottom", "case_top"):
        to_trimesh(s[k]).export(OUT / f"{k}.stl")


def draw(p: P):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from mpl_toolkits.mplot3d.art3d import Poly3DCollection

    OUT.mkdir(parents=True, exist_ok=True)
    colors = {"case_bottom": "#8a8f98", "case_top": "#b8bcc4", "window": "#9fc7ef", "band": "#5d6470",
              "pads": "#2b2b2b", "lever": "#c9a227", "shaft": "#d9d9d9",
              "display": "#1d3557", "pcb": "#2a9d8f", "module": "#cfcfcf", "battery": "#e9c46a",
              "usb_c": "#adb5bd", "imu": "#e63946", "power_ics": "#264653", "key1": "#e76f51", "key2": "#e76f51"}

    # 1) cross-section at x = 0 for the smallest and largest shaft
    fig, axs = plt.subplots(1, 2, figsize=(10, 5.2), constrained_layout=True)
    for ax, d in zip(axs, (p.min_d, p.max_d)):
        s = build(p, d)
        for k, man in s.items():
            if k.startswith("_"):
                continue
            # section plane x = 0: rotate so X becomes Z, then slice at 0
            sec = man.rotate((0, -90, 0)).slice(0.0)
            for poly in sec.to_polygons():
                poly = np.asarray(poly)
                # rotate (0,-90,0) maps (x, y, z) -> (-z, y, x): plot y against height z = -x'
                ax.fill(poly[:, 1], -poly[:, 0], color=colors.get(k, "#999"),
                        alpha=0.9 if k != "shaft" else 0.6, lw=0.4, ec="#222")
        ax.set_aspect("equal")
        ax.set_title(f"Section at the clamp, shaft {d:.1f} mm", fontsize=11)
        ax.set_xlabel("across the shaft, mm")
        ax.set_ylabel("height, mm")
        ax.grid(True, lw=0.3, color="#ddd")
    fig.savefig(OUT / "section.png", dpi=150)
    plt.close(fig)

    # 1b) snap-fit detail: section through a hook at x = +snap_x, +Y wall
    s = build(p, 14.5)
    fig, ax = plt.subplots(figsize=(5.2, 5.6), constrained_layout=True)
    for k in ("case_bottom", "case_top", "pcb", "battery", "module"):
        sec = s[k].translate((-p.snap_x, 0, 0)).rotate((0, -90, 0)).slice(0.0)
        for poly in sec.to_polygons():
            poly = np.asarray(poly)
            ax.fill(poly[:, 1], -poly[:, 0], color=colors.get(k, "#999"), alpha=0.9, lw=0.4, ec="#222")
    sw = s["_snap"]["sweeps"].translate((-p.snap_x, 0, 0)).rotate((0, -90, 0)).slice(0.0)
    for poly in sw.to_polygons():
        poly = np.asarray(poly)
        ax.fill(poly[:, 1], -poly[:, 0], fill=False, ls="--", lw=0.8, ec="#c00")
    sn = s["_snap"]["snap"]
    ax.set_xlim(p.W / 2 - 5.5, p.W / 2 + 1.0); ax.set_ylim(0.5, 11.0); ax.set_aspect("equal")
    ax.set_title(f"Snap fit at x = {p.snap_x:.0f} mm (+Y wall)\nbeam {sn.l} x {sn.h} x {sn.b} mm, undercut {sn.undercut} mm;"
                 " red dashes: beam while snapping in", fontsize=9)
    ax.set_xlabel("across, mm"); ax.set_ylabel("height, mm"); ax.grid(True, lw=0.3, color="#ddd")
    fig.savefig(OUT / "snap_fit.png", dpi=150)
    plt.close(fig)

    # 2) shaded views of the assembly on a 14.5 mm shaft (z-buffer renderer: correct hidden surfaces)
    s = build(p, 14.5)
    from matplotlib.colors import to_rgb
    shaft_short = Manifold.cylinder(90, 14.5 / 2, circular_segments=64).rotate((0, 90, 0)).translate(
        (-45, 0, s["_zc"]))
    scene = [(to_trimesh(shaft_short), "#d9d9d9")] + [
        (to_trimesh(s[k]), colors[k]) for k in ("case_bottom", "case_top", "window", "band", "lever", "pads")]
    fig, axs = plt.subplots(1, 2, figsize=(12, 4.8), constrained_layout=True)
    for ax, (az, el, title) in zip(axs, ((-35, 28, "From the screen side (grip to the right)"),
                                         (145, -20, "From below: V-groove, band and lever"))):
        ax.imshow(render(scene, az, el, to_rgb))
        ax.set_axis_off()
        ax.set_title(title, fontsize=11)
    fig.suptitle("Clip unit on a 14.5 mm shaft (concept model)", fontsize=12)
    fig.savefig(OUT / "iso.png", dpi=150)
    plt.close(fig)

    # 3) plan view of the layout (top view) with the antenna keep-out
    lay = parts_layout(p)
    fig, ax = plt.subplots(figsize=(9, 4.6), constrained_layout=True)
    ax.add_patch(plt.Rectangle((-p.L / 2, -p.W / 2), p.L, p.W, fill=False, lw=1.5, ec="#333"))
    for k in ("battery", "pcb", "module", "display", "usb_c", "power_ics", "key1", "key2", "imu"):
        x0, y0, _, sx, sy, _ = lay["boxes"][k][0]
        ax.add_patch(plt.Rectangle((x0, y0), sx, sy, fc=colors[k], ec="#222", lw=0.6,
                                   alpha=0.35 if k in ("pcb", "battery") else 0.75))
        ax.text(x0 + sx / 2, y0 + sy / 2, k, ha="center", va="center", fontsize=8,
                color="#000" if k in ("battery", "module", "usb_c", "pcb") else "#fff")
    z = antenna_check(p)["zone"]
    ax.add_patch(plt.Rectangle((z[0], z[2]), z[1] - z[0], z[3] - z[2], fill=False, ls="--", ec="#c00"))
    ax.text(z[0] + 0.5, z[3] + 0.8, "antenna keep-out", color="#c00", fontsize=8)
    ax.annotate("", xy=(p.L / 2 + 6, 0), xytext=(p.L / 2 + 1, 0), arrowprops=dict(arrowstyle="->"))
    ax.text(p.L / 2 + 6.5, 0, "grip", va="center", fontsize=9)
    ax.set_xlim(-p.L / 2 - 4, p.L / 2 + 12); ax.set_ylim(-p.W / 2 - 3, p.W / 2 + 4)
    ax.set_aspect("equal"); ax.set_xlabel("along the shaft, mm"); ax.set_ylabel("across, mm")
    ax.set_title("Layout, top view", fontsize=11)
    fig.savefig(OUT / "layout.png", dpi=150)
    plt.close(fig)


def main():
    p = P()
    ch = checks(p)
    ant = antenna_check(p)
    mp = [mass_props(p, d) for d in (p.min_d, 14.5, p.max_d)]
    ok = True
    for c in ch:
        fit = (not c["clash"] and not c["gaps"] and c["shaft_overlap_mm3"] < 0.05
               and c["screw_hits_shaft_mm3"] < 1e-3 and c["shaft_to_hard_case_mm"] > 0.2)
        ok &= fit
        print(f"shaft {c['d']:4.1f} mm: {'fit' if fit else 'PROBLEM'}  axis z {c['shaft_center_z']:.1f} mm, "
              f"gap to hard case {c['shaft_to_hard_case_mm']:.2f} mm, band {c['band_len']:.1f} mm, wrap {c['wrap_deg']:.0f} deg"
              + (f"  clash: {c['clash']}" if c["clash"] else "") + (f"  gaps: {c['gaps']}" if c["gaps"] else "")
              + (f"  shaft overlap {c['shaft_overlap_mm3']:.2f}" if c["shaft_overlap_mm3"] > 0.05 else "")
              + (f"  lever hits shaft/band {c['screw_hits_shaft_mm3']:.2f}" if c["screw_hits_shaft_mm3"] > 1e-3 else ""))
    cl = clamp_check(p, ch)
    ok &= cl["ok"]
    print(f"band take-up over {p.min_d}-{p.max_d} mm: {cl['take_up']:.1f} mm; v0.1 thumbscrew travel {p.travel_v01} mm "
          f"-> {'OK' if cl['take_up'] <= p.travel_v01 else 'too short'}; ladder covers {cl['ladder_range']:.1f} mm "
          f"-> {'OK' if cl['range_ok'] else 'too short'}")
    print(f"lever clamp: band tension {cl['t_min']:.0f}-{cl['t_max']:.0f} N (needed >= {p.t_min_needed:.0f} N) "
          f"{'OK' if cl['tension_ok'] else 'LOW'}; one hole fits a {cl['d_window']:.1f} mm range of shaft diameters")
    print(f"antenna keep-out: {'clear' if not ant['hits'] else 'HIT ' + ', '.join(ant['hits'])}")
    for m in mp:
        print(f"shaft {m['shaft_d']:4.1f}: mass {m['mass_g']:.1f} g, COM {m['com_from_axis_mm'][1]:.1f} mm from the axis, "
              f"IMU {m['imu_from_axis_mm'][1]:.1f} mm, I_axis {m['I_axis_g_mm2'] / 1e3:.2f} g cm^2 x100, "
              f"height {m['height_mm']:.1f} mm (+{m['height_above_shaft_mm'] - m['height_mm']:.1f} above shaft)")
    print("mass breakdown (g):", ", ".join(f"{k} {v}" for k, v in mp[1]["items"]))
    export(P(), 14.5)
    draw(p)
    (OUT / "mass_props.json").write_text(json.dumps(dict(params=asdict(p), fit_ok=bool(ok), checks=ch,
                                                          clamp=clamp_check(p, ch), antenna=ant, mass=mp),
                                                     indent=1, default=str))
    print(f"fit {'OK' if ok else 'FAILED'}; STL + drawings + mass_props.json -> {OUT}")


if __name__ == "__main__":
    main()

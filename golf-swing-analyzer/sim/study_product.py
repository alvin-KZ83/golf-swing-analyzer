"""Part 3 virtual tests for the clip unit (docs/05_product_design.md).

Inputs: the parametric model's mass properties (product_cad.py -> out/cad/mass_props.json)
and the Part 1 swing simulator. Sections:
  A  loads on the unit at the clamp (every golfer profile, impact shock included)
  B  clamp: normal force needed so nothing slips (axial and roll), per clamp concept
  C  mount stiffness: deflection at peak load and first resonance of the unit on its liners
  D  swing weight and moment of inertia change, per club
  E  power budget and battery life
  F  measurement accuracy with the product IMU (LSM6DSV320X at its real rates) and geometry
  G  memory budget of the analysis on the ESP32-S3 module

    python study_product.py            # all sections (F takes ~1 min)
    python study_product.py --skip-imu
"""
from __future__ import annotations

import argparse
import json
import math
from pathlib import Path

import numpy as np

from swingsim.config import CLUBS, GOLFERS, LSM6DSV320X, MPH, Mount, SensorSetup
from swingsim.kinematics import simulate_swing
from swingsim.scenarios import Design, golfer_swing, jitter

ROOT = Path(__file__).resolve().parent
CAD = ROOT / "out" / "cad" / "mass_props.json"
OUT = ROOT / "out" / "product"
G = 9.80665
GRIP_LEN = 0.27          # m, grip length the simulator uses; the unit clamps right below it
FULCRUM = 14 * 0.0254    # m, lorythmic swing-weight scale fulcrum from the butt [web: swing weight scale]

# ---------------------------------------------------------------- assumptions [A]
MU = 0.4                 # TPU liner on painted steel / graphite, dry; conservative (rubber 0.5-0.8) [A]
SAFETY = 2.0             # clamp force margin over the worst peak demand
TPU_E = 25e6             # Pa, TPU ~90A Young's modulus [A]
TPU_G = TPU_E / 3
V_HALF = math.radians(50)


def load_cad():
    j = json.loads(CAD.read_text())
    return j


# ---------------------------------------------------------------- A: loads
PAIRS = ([(g, "driver") for g in GOLFERS]
         + [(g, "7iron") for g in ("beginner", "male_avg", "scratch")]
         + [("male_avg", "wedge"), ("putt", "putter")])


def add_parts(mp: dict, parts) -> dict:
    """Mass properties with extra parts added: (name, g, centre (x, y, z) mm, box size mm); negative mass
    takes a part out. Each part is a uniform box (own inertia) at its centre (parallel axis)."""
    zc = mp["com_mm"][2] - mp["com_from_axis_mm"][1]
    m0, c0, i0 = mp["mass_g"], np.array(mp["com_mm"]), np.array(mp["I_com_g_mm2"])
    m = m0 + sum(q[1] for q in parts)
    c = (m0 * c0 + sum(q[1] * np.array(q[2]) for q in parts)) / m
    sh = lambda mm, r: mm * (np.dot(r, r) * np.eye(3) - np.outer(r, r))
    i = i0 + sh(m0, c0 - c)
    for _, mm, cc, sz in parts:
        i += mm / 12 * np.diag([sz[1] ** 2 + sz[2] ** 2, sz[0] ** 2 + sz[2] ** 2, sz[0] ** 2 + sz[1] ** 2]) \
            + sh(mm, np.array(cc) - c)
    return dict(mp, mass_g=m, com_mm=c.tolist(), com_from_axis_mm=[c[1], c[2] - zc], I_com_g_mm2=i.tolist(),
                I_axis_g_mm2=i[0, 0] + m * (c[1] ** 2 + (c[2] - zc) ** 2))


def unit_loads(mp: dict, n: int = 6, roll_set=(0.0, 90.0, 180.0, 270.0), pairs=None):
    """Peak force and torque the clamp must supply, per golfer/club (worst over rolls & swings)."""
    m = mp["mass_g"] / 1000
    r_com = math.hypot(*mp["com_from_axis_mm"]) / 1000
    x_dev = GRIP_LEN + 0.026                                  # unit centre from the butt end
    along = -(x_dev - 0.09)                                   # simulator: + toward butt, from the hands
    I_c = np.asarray(mp["I_com_g_mm2"]) * 1e-9                # kg m^2, unit frame (X shaft, Y across, Z up)
    # unit frame -> club frame (simulator club frame: z along the shaft toward the butt)
    rows = []
    for g, c in (pairs or PAIRS):
        worst = dict(golfer=g, club=c, f_peak_g=0, shock_g=0, F_ax=0, T_roll=0, F_off=0, N_req=0)
        for roll in roll_set:
            mount = Mount("unit", along_shaft_from_hands_m=along, radial_offset_m=r_com, roll_deg=roll)
            ca, sa = math.cos(math.radians(roll)), math.sin(math.radians(roll))
            # COM direction from the axis in the club frame, and the unit inertia rotated into it
            u = np.array([ca, sa, 0.0])
            Rz = np.array([[ca, -sa, 0], [sa, ca, 0], [0, 0, 1]])
            # unit frame axes in club frame: unit X (shaft, toward grip) = club +z, unit Z (up) = u,
            # unit Y = z x u
            ex, ez = np.array([0, 0, 1.0]), u
            ey = np.cross(ez, ex)
            Rcu = np.column_stack([ex, ey, ez])
            I_club = Rcu @ I_c @ Rcu.T
            for i in range(n):
                rng = np.random.default_rng(1000 * PAIRS.index((g, c)) + i)
                sw = jitter(golfer_swing("male_avg" if g == "putt" else g, c), rng)
                tr = simulate_swing(sw, mount, seed=int(rng.integers(1e9)))
                f = tr.f_c + tr.shock_acc_c                       # specific force at the COM, club frame
                w = tr.w_c + tr.shock_gyro_c
                dt = tr.t[1] - tr.t[0]
                alpha = np.gradient(w, dt, axis=0)
                F = m * f                                          # force the clamp must apply (N)
                r = r_com * u
                M = np.cross(r, F) + alpha @ I_club.T + np.cross(w, w @ I_club.T)
                F_ax = np.abs(F[:, 2])
                T_roll = np.abs(M[:, 2])
                F_off = np.maximum(0, F @ u)                       # pulls the unit off the shaft
                R_sh = 0.0073                                      # shaft radius at the clamp (14.6 mm)
                N_req = np.sqrt(F_ax ** 2 + (T_roll / R_sh) ** 2) / MU
                fn = np.linalg.norm(tr.f_c, axis=1).max() / G
                sh = np.linalg.norm(tr.shock_acc_c, axis=1).max() / G
                k = int(np.argmax(N_req))
                if N_req[k] > worst["N_req"]:
                    worst.update(f_peak_g=fn, shock_g=sh, F_ax=F_ax.max(), T_roll=T_roll.max() * 1000,
                                 F_off=F_off.max(), N_req=N_req[k], roll=roll,
                                 at=("impact" if abs(tr.t[k] - tr.events.get("t_impact", -9)) < 0.01 else "swing"),
                                 speed=sw.head_speed_mph if c != "putter" else 0)
                worst["f_peak_g"] = max(worst["f_peak_g"], fn)
                worst["shock_g"] = max(worst["shock_g"], sh)
        rows.append(worst)
    return rows


# ---------------------------------------------------------------- B: clamp
def band_capacity(T, wrap_rad):
    """Total normal force on the shaft for band tension T and wrap angle: band (T*wrap) + V faces."""
    F_b = 2 * T * math.sin(wrap_rad / 2)                  # band resultant, pushes the shaft into the V
    return T * wrap_rad + F_b / math.sin(V_HALF)


CONCEPTS = {  # tension range the user can produce [A]
    "silicone strap (stretched)": (15, 40),
    "ladder strap + over-centre cam": (60, 150),
    "v0.1 steel band + M3 thumbscrew": (100, 300),
    "v0.2 ladder band + lever, 35 N/mm spring": (97, 210),
    # the current design's range is read from the CAD model (product_cad.clamp_check) in main()
}


# ---------------------------------------------------------------- C: stiffness / resonance
def mount_modes(mp: dict, wrap_rad: float, d_mm: float):
    """Unit on its liners: V faces (two 28 x 2.5 mm contact strips, 1.0 mm TPU) + band (0.5 mm TPU)."""
    R = d_mm / 2 / 1000
    A_v = 2 * 0.028 * 0.0025
    A_b = 0.010 * R * wrap_rad
    k_ax = TPU_G * (A_v / 1.0e-3 + A_b / 0.5e-3)           # shear along the shaft
    k_th = k_ax * R * R                                     # torsion about the shaft (shear at radius R)
    k_c = TPU_E * (A_v / 1.0e-3 + A_b / 0.5e-3)            # compression (rocking)
    m = mp["mass_g"] / 1000
    I_axis = mp["I_axis_g_mm2"] * 1e-9
    I_rock = np.asarray(mp["I_com_g_mm2"])[1, 1] * 1e-9 + m * (mp["com_from_axis_mm"][1] / 1000) ** 2
    k_rock = k_c * 0.028 ** 2 / 12                          # contact length 28 mm
    f = lambda k, mm: math.sqrt(k / mm) / (2 * math.pi)
    return dict(k_ax=k_ax, k_th=k_th, f_axial=f(k_ax, m), f_roll=f(k_th, I_axis), f_rock=f(k_rock, I_rock))


# ---------------------------------------------------------------- D: swing weight, MOI
# component masses [A]: head (simulator), shaft, grip
SHAFT_G = {"driver": 60, "7iron": 115, "wedge": 120, "putter": 120}
GRIP_G = {"driver": 50, "7iron": 50, "wedge": 50, "putter": 80}


def club_effect(mp: dict):
    m = mp["mass_g"] / 1000
    x_dev = GRIP_LEN + 0.026 + mp["com_mm"][0] / 1000
    rows = []
    for name, c in CLUBS.items():
        L = c.length_m
        x_head = L - 0.025                                  # head CG from the butt [A]
        pt = 0.002 * (x_head - FULCRUM)                      # 1 point = 2 g at the head [web rule of thumb]
        d_points = m * (x_dev - FULCRUM) / pt
        a = c.grip_center_from_butt_m                        # hands
        ms, mg, mh = SHAFT_G[name] / 1000, GRIP_G[name] / 1000, c.head_mass_kg
        I = mh * (x_head - a) ** 2 + ms * ((L - a) ** 3 + a ** 3) / (3 * L) + mg * (0.13 - a) ** 2
        dI = m * (x_dev - a) ** 2
        rows.append(dict(club=name, d_points=d_points, I=I, dI_pct=100 * dI / I, x_dev=x_dev))
    return rows


# ---------------------------------------------------------------- E: power
POWER = [  # (item, typical mA, worst mA, note)
    ("ESP32-S3 at 80 MHz, BLE connected, IMU FIFO read every 4 ms", 22.0, 40.0, "[A] modem-sleep figures; StickS3 measured 36.7 mA whole-device [S1]"),
    ("BLE radio events (30-50 ms interval)", 2.0, 6.0, "[A]"),
    ("Display panel logic (ST7789V)", 8.0, 10.0, "[DS] ER-TFT1.14-2 §4.3: IDD 8 mA typ, 10 mA max"),
    ("Display backlight (40 % / 100 % PWM)", 5.0, 19.6, "[DS] §4.4 LED 15/20 mA; R11 24 R -> 12.5 mA typ, "
                                                        "19.6 mA worst at full (hw/check.py E13)"),
    ("LSM6DSV320X, gyro + both accels, high-performance", 0.9, 1.5, "[DS] DS14623 Table 4: 0.67 mA gyro + low-g, "
                                                                   "+0.225 mA high-g (typ only; worst = margin)"),
    ("LDO quiescent, leakage, fuel-gauge divider", 0.1, 0.2, "[A]"),
]
BATTERY_MAH = 250        # 502030 LiPo with PCM, 5.0 x 20 x 30 mm [DS]
USABLE = 0.85            # end-of-life capacity margin
STANDBY_UA = 37.6        # itemised in hw/check.py E12 [A]/[DS]


def power():
    typ = sum(x[1] for x in POWER)
    worst = sum(x[2] for x in POWER)
    return dict(typ_mA=typ, worst_mA=worst, typ_h=BATTERY_MAH * USABLE / typ, worst_h=BATTERY_MAH * USABLE / worst,
                standby_days=BATTERY_MAH * USABLE / (STANDBY_UA / 1000) / 24)


# ---------------------------------------------------------------- F: IMU accuracy
def imu_check(mp: dict, n: int):
    from run_evaluation import V03_KW, check_requirements, make_jobs, run_jobs, GOLFER_CLUBS
    r_imu = math.hypot(*mp["imu_from_axis_mm"]) / 1000
    along = -(GRIP_LEN + 0.026 + mp["imu_x_mm"] / 1000 - 0.09)
    out = {}
    kw = dict(V03_KW, sat_reconstruct=False, speed_method="rigid")
    for odr in (1920, 3840):
        for roll in (60.0, 90.0):
            mount = Mount("unit", along_shaft_from_hands_m=along, radial_offset_m=r_imu, roll_deg=roll)
            d = Design(f"unit {odr} Hz roll {roll:.0f}",
                       SensorSetup(imu=LSM6DSV320X, odr_hz=odr, mount=mount, mount_cal_residual_deg=0.7), kw)
            jobs = make_jobs([d], GOLFER_CLUBS, n, 7000)
            rows = run_jobs(jobs)
            res = {}
            for g, c in GOLFER_CLUBS:
                g2 = "male_avg" if g == "putt" else g
                rs = [r for r in rows if r["golfer"] == g2 and r["club"] == c]
                res[f"{g}/{c}"] = check_requirements(rs, putt=(c == "putter"), speed="err_head_speed_rigid_mph")
            out[d.name] = res
    return out


# ---------------------------------------------------------------- G: memory
def memory(odr: float, window_s: float = 6.0, ring_s: float = 8.5, real_bytes: int = 4):
    per_sample = 21 * real_bytes + 5          # analysis arrays (swing_core Analyzer) + flags
    analysis = odr * window_s * per_sample
    ring = odr * ring_s * 18                  # raw int16: gyro 3 + low-g 3 + high-g 3
    return dict(odr=odr, analysis_kB=analysis / 1024, ring_kB=ring / 1024, total_kB=(analysis + ring) / 1024)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--skip-imu", action="store_true")
    ap.add_argument("--n", type=int, default=12)
    a = ap.parse_args()
    OUT.mkdir(parents=True, exist_ok=True)
    cad = load_cad()
    mp = {round(m["shaft_d"], 1): m for m in cad["mass"]}
    mid = mp[14.5]
    wraps = {round(c["d"], 1): math.radians(c["wrap_deg"]) for c in cad["checks"]}
    res = {}

    print("A  Loads on the unit (worst over 4 roll angles and 6 swings; impact shock included)")
    loads = unit_loads(mid)
    print(f"   {'golfer/club':<22}{'mph':>5}{'|f| g':>8}{'shock g':>9}{'axial N':>9}{'roll N.mm':>10}{'pull-off N':>11}{'N needed':>10}")
    for r in loads:
        print(f"   {r['golfer'] + '/' + r['club']:<22}{r.get('speed', 0):>5.0f}{r['f_peak_g']:>8.0f}{r['shock_g']:>9.0f}"
              f"{r['F_ax']:>9.1f}{r['T_roll']:>10.0f}{r['F_off']:>11.1f}{r['N_req']:>10.0f}  ({r.get('at', '')})")
    worst = max(loads, key=lambda r: r["N_req"])
    target = [r for r in loads if r["golfer"] in ("beginner", "female_15hcp", "male_avg", "putt")]
    worst_t = max(target, key=lambda r: r["N_req"])
    res["loads"] = loads

    print(f"\nB  Clamp: normal force needed = {SAFETY} x peak demand / mu ({MU})")
    need_all = SAFETY * worst["N_req"]
    need_t = SAFETY * worst_t["N_req"]
    print(f"   target golfers (<= ~100 mph): {need_t:.0f} N;  all incl. long drive: {need_all:.0f} N")
    res["clamp"] = {}
    cl = cad["clamp"]
    concepts = dict(CONCEPTS)
    concepts[f"current: ladder band + lever, {cad['params']['spring_k']:.0f} N/mm spring"] = (cl["t_min"], cl["t_max"])
    for name, (t_lo, t_hi) in concepts.items():
        caps = {d: (band_capacity(t_lo, w), band_capacity(t_hi, w)) for d, w in wraps.items()}
        lo = min(c[0] for c in caps.values())
        hi = max(c[1] for c in caps.values())
        ok_t = lo >= need_t
        print(f"   {name:<42} tension {t_lo:>3.0f}-{t_hi:<3.0f} N -> normal {lo:>4.0f}-{hi:<4.0f} N   "
              f"{'OK' if ok_t else 'too weak'} for target golfers, {'OK' if lo >= need_all else 'not'} for all")
        res["clamp"][name] = dict(normal_min=lo, normal_max=hi, ok_target=ok_t, ok_all=lo >= need_all)
    t_needed = need_t / min(band_capacity(1, w) for w in wraps.values())
    print(f"   band tension needed (target golfers, smallest wrap; v0.3 band in the CAD, uniform tension): {t_needed:.0f} N")
    # v0.6: the strap slides round the shaft while the lever closes, so its tension falls off from the lever
    # end (capstan); clamp_mech.py D gives the lever-end tension the clamp needs on the v0.6 strap path
    import clamp_mech
    fr = clamp_mech.strap_friction(clamp_mech.Strap(roller_r=0.0, demand_N=MU * worst_t["N_req"], safety=SAFETY,
                                                    mu_liner=MU))
    print(f"   v0.6 strap, capstan model, cam at the strap's entry (clamp_mech.py D): lever-end tension needed {fr['t_need']:.0f} N "
          f"(wrap {fr['wrap_deg'][0]:.0f}-{fr['wrap_deg'][1]:.0f} deg; uniform-tension model {fr['t_need_uniform']:.0f} N)")
    res["clamp_capstan"] = dict(t_need=fr["t_need"], t_need_uniform=fr["t_need_uniform"], wrap_deg=fr["wrap_deg"])
    # v0.6 side module detailed (clamp_mech.py F): the module's own mass sits ~21 mm from the shaft axis, and the
    # roll torque at impact (the largest demand) grows with the unit's inertia about the shaft. Springs counted as
    # the set that worked before detailing (clamp_mech.py B), a floor: none fits on the detailed strap path.
    b0 = clamp_mech.design_buckle(clamp_mech.Buckle())
    spr = ("springs (B, floor)", clamp_mech.spring_mass_g(b0["spring"], clamp_mech.Buckle().n_springs),
           clamp_mech.SIDE_SPRINGS_AT, (40.0, 7.3, 15.0))
    mp_side = add_parts(mid, list(clamp_mech.SIDE_PARTS) + [spr])
    pair = (worst_t["golfer"], worst_t["club"])
    side = unit_loads(mp_side, pairs=[pair])[0]
    dm = clamp_mech.detailed_side_module(clamp_mech.Strap(demand_N=MU * side["N_req"], safety=SAFETY, mu_liner=MU),
                                         counts=())
    res["side_module"] = dict(pair=pair, mass_g=mp_side["mass_g"], mass_before_g=mid["mass_g"], springs_g=spr[1],
                              I_axis=mp_side["I_axis_g_mm2"], I_axis_before=mid["I_axis_g_mm2"],
                              N_req=side["N_req"], N_req_before=worst_t["N_req"], T_roll=side["T_roll"],
                              t_need_cam=dm["t_need_cam"], t_cap_cam=dm["t_cap_cam"])
    print(f"   side module detailed (clamp_mech.py F): unit {mid['mass_g']:.1f} -> {mp_side['mass_g']:.1f} g (P3-4: <= 30 g); "
          f"inertia about the shaft x{mp_side['I_axis_g_mm2'] / mid['I_axis_g_mm2']:.2f}")
    print(f"     -> {pair[0]}/{pair[1]} needs {side['N_req']:.0f} N, not {worst_t['N_req']:.0f} N; tension needed at the cam "
          f"{dm['t_need_cam']:.0f} N vs a {dm['t_cap_cam']:.0f} N cap -> {'closes' if dm['t_need_cam'] <= dm['t_cap_cam'] else 'does not close'}")

    print("\nC  Mount stiffness on the TPU liners")
    for d, w in wraps.items():
        mm = mount_modes(mp[d], w, d)
        defl = worst_t["T_roll"] / 1000 / mm["k_th"]
        print(f"   shaft {d:4.1f} mm: first modes axial {mm['f_axial']:5.0f} Hz, roll {mm['f_roll']:5.0f} Hz, "
              f"rocking {mm['f_rock']:5.0f} Hz; roll deflection at peak load {math.degrees(defl) * 60:.1f} arcmin")
        res.setdefault("modes", {})[d] = dict(mm, roll_defl_deg=math.degrees(defl))

    print("\nD  Club balance with the unit just below the grip")
    for r in club_effect(mid):
        print(f"   {r['club']:<7} swing weight {r['d_points']:+.1f} points, inertia about the hands +{r['dI_pct']:.2f} %")
    sky = club_effect(dict(mid, mass_g=23.5))[0]
    print(f"   check: a 23.5 g clip (SkyPro) at the same spot -> {sky['d_points']:+.1f} points on a driver "
          f"(one magazine test measured -3: D2 -> C9)")
    res["club"] = club_effect(mid)

    print("\nE  Power")
    pw = power()
    for item, t, w, note in POWER:
        print(f"   {item:<60} {t:5.1f} / {w:5.1f} mA  {note}")
    print(f"   total {pw['typ_mA']:.1f} mA typical, {pw['worst_mA']:.1f} mA worst -> {pw['typ_h']:.1f} h / "
          f"{pw['worst_h']:.1f} h on {BATTERY_MAH} mAh x {USABLE}; standby {pw['standby_days']:.0f} days "
          f"(LiPo self-discharge will dominate)")
    res["power"] = pw

    print("\nG  Memory on ESP32-S3-MINI-1-N4R2 (2 MB PSRAM)")
    for odr in (1920, 3840):
        for rb in (4, 8):
            mem = memory(odr, real_bytes=rb)
            print(f"   {odr} Hz, {'float' if rb == 4 else 'double'} analysis: {mem['analysis_kB']:.0f} kB + ring "
                  f"{mem['ring_kB']:.0f} kB = {mem['total_kB']:.0f} kB  {'fits' if mem['total_kB'] < 1700 else 'does NOT fit'}")
    res["memory"] = [memory(o, real_bytes=b) for o in (1920, 3840) for b in (4, 8)]

    if not a.skip_imu:
        print("\nF  Measurement accuracy, product IMU and geometry (p95 vs Part 1 requirements)")
        acc = imu_check(mid, a.n)
        for dname, per in acc.items():
            fails = [f"{gc}: {k}" for gc, chk in per.items() for k, (s, _) in chk.items() if s != "PASS"]
            print(f"   {dname:<24} {'all PASS' if not fails else 'FAIL ' + '; '.join(fails)}")
        res["imu"] = acc
    old = OUT / "study_product.json"
    if a.skip_imu and old.exists():
        res["imu"] = json.loads(old.read_text()).get("imu")      # keep the last accuracy run
    old.write_text(json.dumps(res, indent=1, default=float))
    print(f"\n-> {OUT / 'study_product.json'}")


if __name__ == "__main__":
    main()

"""Configuration: clubs, golfer/swing profiles, mounts and IMU specifications.

Every number has a tag:
  [Sx] = verified source listed in docs/sources.md
  [A]  = modelling assumption, still to be checked against real data
"""
from __future__ import annotations

from dataclasses import dataclass, field, replace

MPH = 0.44704  # m/s per mph
G = 9.80665    # standard gravity, m/s^2


# --------------------------------------------------------------------------
# Clubs
# --------------------------------------------------------------------------
@dataclass(frozen=True)
class Club:
    name: str
    length_m: float            # butt end to clubhead along the shaft [A] typical
    plane_deg: float           # swing-plane inclination from the ground [A]
    head_mass_kg: float        # for the impact speed-drop model [A]
    cor: float                 # face coefficient of restitution (driver <= 0.830 [S13])
    grip_center_from_butt_m: float = 0.09  # "hands point" of the model [A]
    putter: bool = False
    # v0.3 omega speed model v = w * (hands_to_head + lever); lever = hand-speed
    # share, fitted in the simulator [A] -> to be re-fitted against a launch monitor
    omega_lever_m: float = 0.18

    @property
    def hands_to_head_m(self) -> float:
        return self.length_m - self.grip_center_from_butt_m


CLUBS: dict[str, Club] = {
    "driver": Club("driver", 1.156, 48.0, 0.200, 0.83, omega_lever_m=0.143),   # 45.5 in
    "7iron": Club("7iron", 0.940, 60.0, 0.262, 0.78, omega_lever_m=0.131),     # 37.0 in
    "wedge": Club("wedge", 0.902, 62.0, 0.290, 0.75, omega_lever_m=0.138),     # 35.5 in
    "putter": Club("putter", 0.864, 72.0, 0.350, 0.70, putter=True),  # 34 in
}

BALL_MASS_KG = 0.04593  # max allowed by rule [S13]
ARM_LENGTH_M = 0.65     # swing hub (lead shoulder) to hands [A]


# --------------------------------------------------------------------------
# Swing / golfer profile
# --------------------------------------------------------------------------
@dataclass(frozen=True)
class Swing:
    """Parameters of one swing (the true values the simulator generates)."""
    club: str = "driver"
    head_speed_mph: float = 93.0     # clubhead speed at impact (target)
    backswing_s: float = 0.90        # takeaway -> top  [S4]
    downswing_s: float = 0.30        # top -> impact    [S4]
    club_top_deg: float = 250.0      # club rotation in the plane at the top [A]
    wrist_cock_deg: float = 90.0     # wrist hinge at the top [A]
    release_peak_frac: float = 0.85  # where wrist-release speed peaks (1 = at impact) [A]
    release_end_ratio: float = 0.92  # release rate at impact / peak (low = "casting") [A]
    arm_end_ratio: float = 0.55      # arm speed at impact / arm peak (arm slows) [S5]
    face_top_open_deg: float = 60.0  # face open relative to the arc at the top [A]
    face_impact_open_deg: float = 3.0  # face rotation at impact vs address (+ = open)
    roll_rate_impact_dps: float = 1100.0  # shaft-roll (closing) rate at impact [S9]
    finish_deg: float = 220.0        # club rotation after impact [A]
    hub_shift_m: float = 0.06        # lateral hub shift toward target in downswing [A]
    ball: bool = True                # True = real shot, False = practice swing
    address_s: float = 1.5           # still at address before takeaway
    tremor_dps: float = 0.8          # hand tremor (rms, per axis) [A]
    waggle: bool = False             # waggle during address (detector robustness)
    hitch_at_top_s: float = 0.0      # pause at the top (some golfers)

    def with_(self, **kw) -> "Swing":
        return replace(self, **kw)


# Golfer presets (driver values; iron/wedge scaled in scenarios.py).
# Speeds: [S6][S7][S8]; tempo: [S4]; the rest [A].
GOLFERS: dict[str, Swing] = {
    "beginner": Swing(head_speed_mph=65, backswing_s=1.05, downswing_s=0.38,
                      club_top_deg=210, wrist_cock_deg=75, release_peak_frac=0.70,
                      release_end_ratio=0.80, face_top_open_deg=50,
                      face_impact_open_deg=6, roll_rate_impact_dps=600,
                      hub_shift_m=0.03, finish_deg=180),
    "female_15hcp": Swing(head_speed_mph=79, backswing_s=0.95, downswing_s=0.33,
                          club_top_deg=240, wrist_cock_deg=85, release_peak_frac=0.80,
                          release_end_ratio=0.88, roll_rate_impact_dps=900,
                          face_impact_open_deg=2),
    "male_avg": Swing(),  # 93 mph, 14-15 hcp
    "scratch": Swing(head_speed_mph=110, backswing_s=0.80, downswing_s=0.275,
                     club_top_deg=260, wrist_cock_deg=95, release_peak_frac=0.92,
                     release_end_ratio=0.96, roll_rate_impact_dps=1400,
                     face_impact_open_deg=1),
    "tour": Swing(head_speed_mph=115, backswing_s=0.78, downswing_s=0.26,
                  club_top_deg=265, wrist_cock_deg=100, release_peak_frac=0.94,
                  release_end_ratio=0.98, roll_rate_impact_dps=1600,
                  face_impact_open_deg=0, hub_shift_m=0.08),
    "long_drive": Swing(head_speed_mph=140, backswing_s=0.75, downswing_s=0.24,
                        club_top_deg=285, wrist_cock_deg=105, release_peak_frac=0.95,
                        release_end_ratio=0.98, roll_rate_impact_dps=2000,
                        face_impact_open_deg=0, hub_shift_m=0.10),
}

# Club-speed scaling relative to driver (TrackMan tour: 7-iron 92 / driver 115,
# wedge 84 / 115) [S7]
CLUB_SPEED_FACTOR = {"driver": 1.0, "7iron": 0.80, "wedge": 0.73}

PUTT = Swing(club="putter", head_speed_mph=1.8 / MPH, backswing_s=0.62,
             downswing_s=0.31, club_top_deg=12.0, wrist_cock_deg=0.0,
             release_peak_frac=1.0, release_end_ratio=1.0, arm_end_ratio=1.0,
             face_top_open_deg=2.0, face_impact_open_deg=0.5,
             roll_rate_impact_dps=15.0, finish_deg=14.0, hub_shift_m=0.0,
             tremor_dps=0.5)  # tempo 2:1 [S11]


# --------------------------------------------------------------------------
# Mount
# --------------------------------------------------------------------------
@dataclass(frozen=True)
class Mount:
    """Where and how the StickS3 sits on the club.

    Case frame (assumed = IMU frame until HW-1 confirms it):
      X across the 24 mm width, Y along the 48 mm length, Z out of the screen.
    The stick's Y axis is parallel to the shaft, pointing toward the butt end.
    `roll_deg` turns the stick about the shaft. 0 = screen faces the target
    at address.
    """
    name: str
    along_shaft_from_hands_m: float  # + toward the butt end, - toward the head
    radial_offset_m: float           # IMU distance from the shaft axis
    roll_deg: float = 0.0
    misalign_sigma_deg: float = 2.0  # how carefully the user straps it on [A]


MOUNTS: dict[str, Mount] = {
    # butt-end cap: stick centre about 25 mm past the butt end [A]
    "butt": Mount("butt", along_shaft_from_hands_m=0.09 + 0.025, radial_offset_m=0.004),
    "butt45": Mount("butt45", along_shaft_from_hands_m=0.09 + 0.025,
                    radial_offset_m=0.004, roll_deg=45.0),
    # v0.2: best roll angle found by the simulator sweep (equivalent to -30 deg)
    "butt60": Mount("butt60", along_shaft_from_hands_m=0.09 + 0.025,
                    radial_offset_m=0.004, roll_deg=60.0),
    # strapped to the shaft just below a 0.27 m grip
    "shaft": Mount("shaft", along_shaft_from_hands_m=-(0.27 - 0.09 + 0.025),
                   radial_offset_m=0.013),
}
# v0.3: user requirement - clamp on the shaft directly below the grip (commercial
# design). Same position, different roll of the stick about the shaft.
for _r in (30, 45, 60, 90):
    MOUNTS[f"shaft{_r}"] = Mount(f"shaft{_r}", along_shaft_from_hands_m=-(0.27 - 0.09 + 0.025),
                                 radial_offset_m=0.013, roll_deg=float(_r))


# --------------------------------------------------------------------------
# IMU specifications
# --------------------------------------------------------------------------
@dataclass(frozen=True)
class ImuSpec:
    name: str
    gyro_range_dps: float
    acc_range_g: float
    gyro_lsb_per_dps: float
    acc_lsb_per_g: float
    gyro_noise_dps_rthz: float
    acc_noise_g_rthz: float
    gyro_bias_dps: float
    acc_bias_g: float
    gyro_scale_err: float
    acc_scale_err: float
    gyro_cross: float
    acc_cross: float
    align_deg: float
    gyro_g_sens_dps_per_g: float
    acc_nonlin_fs: float
    odr_err: float
    # 3 dB bandwidth (Hz) by ODR (Hz) at the normal filter setting
    gyro_bw: dict = field(default_factory=dict)
    acc_bw: dict = field(default_factory=dict)
    max_acc_odr: float = 1600.0
    max_gyro_odr: float = 6400.0

    def with_(self, **kw) -> "ImuSpec":
        return replace(self, **kw)


# Bosch BMI270, datasheet BST-BMI270-DS000-07 rev 1.5, Tables 2 & 3 [S3]
BMI270 = ImuSpec(
    name="BMI270",
    gyro_range_dps=2000.0, acc_range_g=16.0,
    gyro_lsb_per_dps=16.384, acc_lsb_per_g=2048.0,
    gyro_noise_dps_rthz=0.007,      # performance mode
    acc_noise_g_rthz=160e-6,
    gyro_bias_dps=0.5, acc_bias_g=0.020,
    gyro_scale_err=0.02,            # +-2 %; +-0.4 % after CRT
    acc_scale_err=0.004,
    gyro_cross=0.002, acc_cross=0.01,
    align_deg=0.5,
    gyro_g_sens_dps_per_g=0.1,
    acc_nonlin_fs=0.005,
    odr_err=0.017,
    gyro_bw={25: 11, 50: 20, 100: 39, 200: 77, 400: 152, 800: 300, 1600: 557,
             3200: 751, 6400: 712},
    acc_bw={12.5: 5.5, 25: 11, 50: 22, 100: 44, 200: 89, 400: 178, 800: 343,
            1600: 740},
)
BMI270_CRT = BMI270.with_(name="BMI270+CRT", gyro_scale_err=0.004)

# ST LSM6DSV320X (Part 3 candidate) [S12]. Modelled as the merged output the
# firmware builds: low-g channel (+-16 g, 60 ug/rtHz) below 16 g, high-g
# channel above it, so the range is +-320 g with low-g precision in normal
# motion. Gyro +-4000 dps, 3.8 mdps/rtHz [S12]. Offsets and gain errors reuse
# BMI270-class values [A] until the full datasheet tables are read.
LSM6DSV320X = BMI270.with_(
    name="LSM6DSV320X",
    gyro_range_dps=4000.0, acc_range_g=320.0,
    gyro_lsb_per_dps=8.192, acc_lsb_per_g=2048.0,
    gyro_noise_dps_rthz=0.0038, acc_noise_g_rthz=60e-6,
    gyro_scale_err=0.01,
    gyro_bw={800: 300, 1600: 557, 3200: 751, 7680: 1000},
    acc_bw={800: 343, 1600: 740, 3200: 1000, 7680: 1500},
    max_acc_odr=7680.0, max_gyro_odr=7680.0,
)


@dataclass(frozen=True)
class SensorSetup:
    imu: ImuSpec = BMI270
    odr_hz: float = 1600.0
    mount: Mount = MOUNTS["butt"]
    odr_calibrated: bool = True     # SR-4: rate measured against the ESP32 crystal
    # SR-9 (v0.2): 2-pose mount calibration. None = analysis uses the nominal mount;
    # a value = residual error (deg, 1-sigma per axis) of the calibrated mount
    mount_cal_residual_deg: float | None = None
    fifo_gap_s: float = 0.0         # simulated FIFO overrun (lost samples)
    fifo_gap_at_s: float = 0.0      # when the gap starts (relative to takeaway)

    def with_(self, **kw) -> "SensorSetup":
        return replace(self, **kw)

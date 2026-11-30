# Virtual test environment (`sim/`)

A Python simulator for developing and testing the swing-analysis software
before any hardware exists, and for checking design choices (mount, sample
rate, IMU part) against the requirements.

```
 swing model (physics)  ->  sensor model (BMI270)  ->  analysis (reference algorithm)
  true motion of club       int16 counts as the        detected swing + metrics
  and sensor                firmware will read them    compared against the truth
```

## Setup

```powershell
powershell -ExecutionPolicy Bypass -File setup_env.ps1
.\.venv\Scripts\Activate.ps1
```
(If the folder path is very long, Windows' 260-character limit can break pip.
Pass a short path: `setup_env.ps1 -VenvPath C:\venvs\golfsim`.)

## Run

```powershell
python -m pytest -q tests          # unit + requirement regression tests (~30 s)
python run_evaluation.py --n 30     # full campaign (~2 min) -> results/
```

`results/summary.md` holds all tables, `results/runs.csv` one row per simulated
swing, and `results/figures/` the plots.

## What is modelled

| Part | File | Notes |
|------|------|-------|
| Swing | `swingsim/kinematics.py` | Arm + club double pendulum in an inclined plane, wrist release, forearm roll (opens and closes the face), hub shift, hand tremor, ball impact (speed drop + shock transient). Tuned to published tempo and speed data (`docs/sources.md`) |
| Non-swing motions | same | Waggle, half motion, ground tap, walking with the club |
| Sensor | `swingsim/imu.py` | Bosch BMI270 datasheet values: range clipping, 16-bit quantisation, noise density, bias, gain and cross-axis errors, package and strapping misalignment, g-sensitivity, on-chip low-pass, ODR error (±1.7 %), FIFO overrun gaps. Also the LSM6DSV320X (Part 3) |
| Analysis | `swingsim/analysis.py` | The reference algorithm, written to port 1:1 to the C++ firmware |
| Scenarios | `swingsim/scenarios.py` | Golfer levels × clubs × design options, Monte-Carlo swing and sensor variation |

## Known modelling limits (check with real data)
* The swing is a planar model plus roll. Real swings shift plane and rotate
  out of plane, so real errors will be somewhat larger.
* The impact shock amplitude and frequency at the grip are assumptions.
* Hand-tremor level (0.8 °/s rms) is an assumption, and it limits putting
  timing accuracy.
* Left-handed golfers are not simulated yet. The algorithm itself does not
  depend on handedness (the swing axis sign is learned from the backswing).

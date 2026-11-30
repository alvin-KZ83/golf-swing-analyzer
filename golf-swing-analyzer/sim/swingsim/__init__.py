"""swingsim — virtual test environment for the golf swing motion analyzer.

Modules
-------
config      clubs, golfer profiles, mount options, BMI270 datasheet values
kinematics  physics-based swing model -> ground-truth motion of club and sensor
imu         BMI270 sensor model (range, noise, bias, scale, ODR, filters, FIFO gaps)
analysis    reference metric pipeline (to be ported 1:1 to the firmware)
scenarios   scenario matrix + Monte-Carlo runner
"""

__version__ = "0.2.0"

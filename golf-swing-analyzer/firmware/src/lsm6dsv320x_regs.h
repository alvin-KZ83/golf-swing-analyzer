// LSM6DSV320X register facts for the Part 3 board (docs/05_product_design.md).
//
// Source (fields quoted verbatim from the little-endian struct branch): ST's register driver
// as vendored in Zephyr
//   https://raw.githubusercontent.com/zephyrproject-rtos/hal_st/master/sensor/stmemsc/lsm6dsv320x_STdC/driver/lsm6dsv320x_reg.h
// [UNVERIFIED] = not seen verbatim; check against the datasheet (DS14623).
#pragma once

#include <cstdint>

namespace lsm6dsv320x {

// ---- addresses
constexpr uint8_t FIFO_CTRL1 = 0x07;         // wtm[8]: watermark, 1 LSB = 1 FIFO row (tag 1 B + data 6 B)
constexpr uint8_t FIFO_CTRL2 = 0x08;
constexpr uint8_t FIFO_CTRL3 = 0x09;         // bdr_xl[4] b0-3, bdr_gy[4] b4-7
constexpr uint8_t FIFO_CTRL4 = 0x0A;         // fifo_mode[3] b0-2, g_eis_fifo_en b3, odr_t_batch[2] b4-5, dec_ts_batch[2] b6-7
constexpr uint8_t COUNTER_BDR_REG1 = 0x0B;   // cnt_bdr_th[2] b0-1, xl_hg_batch_en b3, trig_counter_bdr[2] b5-6
constexpr uint8_t WHO_AM_I = 0x0F;
constexpr uint8_t CTRL1 = 0x10;              // odr_xl[4] b0-3, op_mode_xl[3] b4-6
constexpr uint8_t CTRL2 = 0x11;              // odr_g[4] b0-3, op_mode_g[3] b4-6
constexpr uint8_t CTRL3 = 0x12;              // sw_reset b0, if_inc b2, bdu b6, boot b7
constexpr uint8_t CTRL6 = 0x15;              // fs_g[3] b0-2, lpf1_g_bw[3] b4-6
constexpr uint8_t CTRL7 = 0x16;              // lpf1_g_en b0, int2_drdy_xl_hg b6, int1_drdy_xl_hg b7
constexpr uint8_t CTRL8 = 0x17;              // fs_xl[2] b0-1, hp_lpf2_xl_bw[3] b5-7
constexpr uint8_t FIFO_STATUS1 = 0x1B;       // diff_fifo[7:0]
constexpr uint8_t FIFO_STATUS2 = 0x1C;       // diff_fifo[8] b0, fifo_ovr_latched b3, fifo_full_ia b5, fifo_ovr_ia b6, fifo_wtm_ia b7
constexpr uint8_t STATUS_REG = 0x1E;         // xlda b0, gda b1, tda b2, xlhgda b3
constexpr uint8_t UI_OUTX_L_A_OIS_HG = 0x34; // high-g output, X_L..Z_H = 0x34..0x39
constexpr uint8_t WAKE_UP_SRC = 0x45;        // wu_ia b3
constexpr uint8_t CTRL2_XL_HG = 0x4D;        // xl_hg_st[2] b0-1, hg_usr_off_on_wu b4
constexpr uint8_t CTRL1_XL_HG = 0x4E;        // fs_xl_hg[3] b0-2, odr_xl_hg[3] b3-5, hg_usr_off_on_out b6, xl_hg_regout_en b7
constexpr uint8_t FUNCTIONS_ENABLE = 0x50;   // inact_en[2] b0-1, dis_rst_lir_all_int b3, timestamp_en b6, interrupts_enable b7
constexpr uint8_t TAP_CFG0 = 0x56;           // lir b0, tap_z/y/x_en b1-3, slope_fds b4
constexpr uint8_t WAKE_UP_THS = 0x5B;        // wk_ths[6] b0-5, usr_off_on_wu b6, single_double_tap b7
constexpr uint8_t WAKE_UP_DUR = 0x5C;        // sleep_dur[4] b0-3, wake_dur[2] b5-6, ff_dur b7
constexpr uint8_t MD1_CFG = 0x5E;            // int1_wu b5
constexpr uint8_t MD2_CFG = 0x5F;            // int2_wu b5
constexpr uint8_t FIFO_DATA_OUT_TAG = 0x78;  // tag_cnt[2] b1-2, tag_sensor[5] b3-7
constexpr uint8_t FIFO_DATA_OUT_X_L = 0x79;  // [UNVERIFIED] the 6 data bytes after the tag

constexpr uint8_t ID = 0x73;                 // expected WHO_AM_I value

// ---- field values (enums in the ST header)
constexpr uint8_t ODR_1920HZ = 0xA, ODR_3840HZ = 0xB, ODR_7680HZ = 0xC;   // lsm6dsv320x_data_rate_t
constexpr uint8_t ODR_15HZ = 0x3;          // low-power, high-performance, normal mode [DS14623 Table 54]
constexpr uint8_t MODE_HIGH_PERFORMANCE = 0x0;                            // xl / gy mode
constexpr uint8_t MODE_LOW_POWER_1 = 0x4;  // OP_MODE_XL 100: LPM1 (2 mean); ODR 1.875-240 Hz [DS14623 Table 53, 6.2]
// INACTIVITY_DUR (54h): WU_INACT_THS_W[2:0] in b4-6 sets the weight of 1 LSB of WK_THS:
// 000 7.8125 mg (default), 001 15.625, 010 31.25, 011 62.5, 100 125, 101-111 250 mg [DS14623 Table 161]
constexpr uint8_t INACTIVITY_DUR = 0x54;
constexpr uint8_t WU_THS_W_31MG = 0x2;
constexpr uint8_t BDR_1920HZ = 0xA;          // XL_/GY_BATCHED_AT_1920Hz (FIFO_CTRL3 encoding assumed the same)
constexpr uint8_t FIFO_STREAM = 0x6;         // LSM6DSV320X_STREAM_MODE
enum class GyroFs : uint8_t { Dps250 = 0x1, Dps500 = 0x2, Dps1000 = 0x3, Dps2000 = 0x4, Dps4000 = 0x5 };
enum class AccFs : uint8_t { G2 = 0x0, G4 = 0x1, G8 = 0x2, G16 = 0x3 };
enum class HgFs : uint8_t { G32 = 0x0, G64 = 0x1, G128 = 0x2, G256 = 0x3, G320 = 0x4 };
enum class HgOdr : uint8_t { Off = 0x0, Hz480 = 0x3, Hz960 = 0x4, Hz1920 = 0x5, Hz3840 = 0x6, Hz7680 = 0x7 };

// ---- FIFO tags (tag_sensor), from the enum in lsm6dsv320x_fifo_out_raw_t
constexpr uint8_t TAG_GYRO = 0x01, TAG_XL = 0x02, TAG_XL_HG = 0x1D, TAG_HG_PEAK = 0x18;

// ---- nominal sensitivities (Zephyr binding): gyro 140 mdps/LSB at 4000 dps; accel 0.061 mg/LSB
// at 2 g (so 0.488 mg/LSB at 16 g, derived), high-g 10.417 mg/LSB at 320 g
constexpr double kGyroDpsPerLsb4000 = 0.140;
constexpr double kXlMgPerLsb16 = 0.488;
constexpr double kHgMgPerLsb320 = 10.417;

}  // namespace lsm6dsv320x

#pragma once

#include "sh68f90.h"
#include "keycodes.h"
#include <stdint.h>
#include <stdbool.h>

// Redragon K530 RGB PRO: SH68F90A (marked BYK916) and a BK3632 radio, on the
// reference PCB of the NuPhy Air60 v1. smk row n = stock firmware row n + 1.

#define MATRIX_ROWS 5
#define MATRIX_COLS 14

// Power-on ISP escape (smk/early_isp.c): hold Esc (column 0, row 0) or Enter
// (column 13, row 2) at power-on to enter the stock ISP bootloader.
#define EARLY_ISP_KEY_COLS {0, 13}
#define EARLY_ISP_KEY_ROWS {0, 2}

// Its pins: only SFRs, registers and the stack (nothing is initialised yet).
// Rows: pull-ups on (the pins are inputs after reset). Column latches low before
// a column is driven (the columns stay inputs), so a column never drives high
// and every latch ends in the reset state, low. The column directions are not
// written: this relies on the reset state (inputs).
#define EARLY_ISP_PINS_PREPARE()            \
    do {                                    \
        GPIO_PULLUP_ON(7, KB_ROWS_P7_MASK); \
        GPIO_PULLUP_ON(5, KB_ROWS_P5_MASK); \
        GPIO_LOW(2, KB_C_P2_MASK);          \
        GPIO_LOW(3, KB_C_P3_MASK);          \
        GPIO_LOW(5, KB_C_P5_MASK);          \
    } while (0)
#define EARLY_ISP_PINS_RESTORE()             \
    do {                                     \
        GPIO_PULLUP_OFF(7, KB_ROWS_P7_MASK); \
        GPIO_PULLUP_OFF(5, KB_ROWS_P5_MASK); \
    } while (0)

// The normal column select (user_matrix.c) drives the pin itself and touches
// only SFRs, so the escape uses it too.
#define EARLY_ISP_COL_SELECT(col)   user_matrix_col_select(col)
#define EARLY_ISP_COL_DESELECT(col) user_matrix_col_deselect(col)

// Scan period. Timer 2 runs one key scan and one 400 us LED subframe in turn.
// The key scan takes 520 us (release image, cycle count at 24 MHz), so a scan
// comes at least every 920 us; the 870 us below is a safe lower bound. Measured
// on the board, a scan comes every ~0.94 ms (14.05 ms per LED frame of 15
// subframes; it changes a little with the LED effect).
//
// Key debounce (smk/matrix.c, QMK sym_defer_g): a change must be stable for
// 5 ms; the keys bounce in 1 ms steps. It counts scans at the shortest period:
// 6 scans of at least 870 us = at least 5.2 ms.
#define MATRIX_DEBOUNCE_MS    5
#define MATRIX_SCAN_PERIOD_US 870

// Key scans since boot, one byte (user_matrix.c), so 255 scans span about
// 240 ms. For short waits in whole scans: the frame slots (wireless.c), the
// steps of the state dump (dump.c) and the Fn2 tap (layout.c). General timing
// uses the clock (smk/timer.h). Written only by the scan interrupt: a main-loop
// read is atomic.
extern volatile uint8_t k530_scan_count;
#define K530_SCANS_SINCE(mark) ((uint8_t)(k530_scan_count - (mark)))

// Clock (smk/timer.h): one count per LED subframe (smk/tick.c). An LED frame is
// 15 subframes (5 rows x 3 colours) and takes 14.05 ms (measured, see above), so
// a count is 14050 / 15 = 936.67 us, rounded to 937.
#define K530_LED_FRAME_US 14050
#define TIMER_TICK_US     ((K530_LED_FRAME_US + 7) / 15)

// Wait after the last LED key before the flash write (smk/settings.h). Not in the
// images without LED keys: they never write the settings.
#ifdef K530_WIRELESS
#    define SETTINGS_SAVE_DELAY_MS 5000
#endif

// Wireless idle sleep (user_sleep.c): seconds without a key change, as stock
// (smk/sleep.c).
#define SLEEP_IDLE_S 53

// Row Pin Bits
#define KB_R0_P7_1 _P7_1
#define KB_R1_P7_2 _P7_2
#define KB_R2_P7_3 _P7_3
#define KB_R3_P5_3 _P5_3
#define KB_R4_P5_4 _P5_4

// Row Pins (input, pull-up, active low)
#define KB_R0 P7_1
#define KB_R1 P7_2
#define KB_R2 P7_3
#define KB_R3 P5_3
#define KB_R4 P5_4

// Row pins per port
#define KB_ROWS_P7_MASK (uint8_t)(KB_R0_P7_1 | KB_R1_P7_2 | KB_R2_P7_3)
#define KB_ROWS_P5_MASK (uint8_t)(KB_R3_P5_3 | KB_R4_P5_4)

// The row byte: bit n = row n, 1 = idle (pull-up), 0 = a key on a driven
// column. SFR reads only, so the power-on escape may use it before data init.
// The int cast keeps SDCC's code as it was: P5 read once, before the AND.
#define KB_READ_ROWS() (uint8_t)(((P7 >> 1) & (KB_ROWS_P7_MASK >> 1)) | (P5 & (int)KB_ROWS_P5_MASK) | 0xE0)

// Column Pin Bits
#define KB_C0_P5_0  _P5_0
#define KB_C1_P5_1  _P5_1
#define KB_C2_P5_2  _P5_2
#define KB_C3_P3_5  _P3_5
#define KB_C4_P3_4  _P3_4
#define KB_C5_P3_3  _P3_3
#define KB_C6_P3_2  _P3_2
#define KB_C7_P3_1  _P3_1
#define KB_C8_P3_0  _P3_0
#define KB_C9_P2_5  _P2_5
#define KB_C10_P2_4 _P2_4
#define KB_C11_P2_3 _P2_3
#define KB_C12_P2_2 _P2_2
#define KB_C13_P2_1 _P2_1

// Column Pins (driven low one at a time; input when not selected)
#define KB_C0  P5_0
#define KB_C1  P5_1
#define KB_C2  P5_2
#define KB_C3  P3_5
#define KB_C4  P3_4
#define KB_C5  P3_3
#define KB_C6  P3_2
#define KB_C7  P3_1
#define KB_C8  P3_0
#define KB_C9  P2_5
#define KB_C10 P2_4
#define KB_C11 P2_3
#define KB_C12 P2_2
#define KB_C13 P2_1

// Column pins per port
#define KB_C_P2_MASK (uint8_t)(KB_C13_P2_1 | KB_C12_P2_2 | KB_C11_P2_3 | KB_C10_P2_4 | KB_C9_P2_5)
#define KB_C_P3_MASK (uint8_t)(KB_C8_P3_0 | KB_C7_P3_1 | KB_C6_P3_2 | KB_C5_P3_3 | KB_C4_P3_4 | KB_C3_P3_5)
#define KB_C_P5_MASK (uint8_t)(KB_C0_P5_0 | KB_C1_P5_1 | KB_C2_P5_2)

// LED PWM Registers (one per column)
#define LED_PWM_C0  PWM40
#define LED_PWM_C1  PWM41
#define LED_PWM_C2  PWM42
#define LED_PWM_C3  PWM05
#define LED_PWM_C4  PWM04
#define LED_PWM_C5  PWM03
#define LED_PWM_C6  PWM02
#define LED_PWM_C7  PWM01
#define LED_PWM_C8  PWM00
#define LED_PWM_C9  PWM15
#define LED_PWM_C10 PWM14
#define LED_PWM_C11 PWM13
#define LED_PWM_C12 PWM12
#define LED_PWM_C13 PWM11

// RGB Row Pins (LED row sinks, high = on). Row X is the extra stock LED row 0;
// row 4 has R/B swapped compared with the NuPhy Air60.
#define RGB_RXR P4_1
#define RGB_RXG P6_0
#define RGB_RXB P4_0
#define RGB_R0R P0_4
#define RGB_R0G P6_1
#define RGB_R0B P0_3
#define RGB_R1R P6_7
#define RGB_R1G P6_2
#define RGB_R1B P6_6
#define RGB_R2R P0_2
#define RGB_R2G P6_3
#define RGB_R2B P5_7
#define RGB_R3R P4_5
#define RGB_R3G P6_4
#define RGB_R3B P4_6
#define RGB_R4R P4_3
#define RGB_R4G P6_5
#define RGB_R4B P4_4

// RGB Row Pin Bits
#define RGB_RXR_P4_1 _P4_1
#define RGB_RXG_P6_0 _P6_0
#define RGB_RXB_P4_0 _P4_0
#define RGB_R0R_P0_4 _P0_4
#define RGB_R0G_P6_1 _P6_1
#define RGB_R0B_P0_3 _P0_3
#define RGB_R1R_P6_7 _P6_7
#define RGB_R1G_P6_2 _P6_2
#define RGB_R1B_P6_6 _P6_6
#define RGB_R2R_P0_2 _P0_2
#define RGB_R2G_P6_3 _P6_3
#define RGB_R2B_P5_7 _P5_7
#define RGB_R3R_P4_5 _P4_5
#define RGB_R3G_P6_4 _P6_4
#define RGB_R3B_P4_6 _P4_6
#define RGB_R4R_P4_3 _P4_3
#define RGB_R4G_P6_5 _P6_5
#define RGB_R4B_P4_4 _P4_4

// LED row sink pins per port
#define LED_SINKS_P0 (uint8_t)(RGB_R2R_P0_2 | RGB_R0B_P0_3 | RGB_R0R_P0_4)
#define LED_SINKS_P4 (uint8_t)(RGB_RXB_P4_0 | RGB_RXR_P4_1 | RGB_R4R_P4_3 | RGB_R4B_P4_4 | RGB_R3R_P4_5 | RGB_R3B_P4_6)
#define LED_SINKS_P5 (uint8_t)(RGB_R2B_P5_7)
#define LED_SINKS_P6 (uint8_t)(RGB_RXG_P6_0 | RGB_R0G_P6_1 | RGB_R1G_P6_2 | RGB_R2G_P6_3 | RGB_R3G_P6_4 | RGB_R4G_P6_5 | RGB_R1B_P6_6 | RGB_R1R_P6_7) // all of P6

// Power pins
#define CABLE_DETECT P7_5 // input, no pull-up: 1 = USB cable power present
#define BOOST_EN     P7_6 // output: LED supply boost, on while there is no cable power

#define CABLE_DETECT_P7_5 _P7_5
#define BOOST_EN_P7_6     _P7_6
#define UNUSED_P7_7       _P7_7 // Win-lock LED output of the reference design (no LED here): held high

// Macros, not static inline functions: SDCC emits a static inline function in
// every file that includes this header. P7 is read as a byte: the same on the
// chip, and the simulator models the level of P7.5 only for byte reads.
#define K530_CABLE_POWER()  ((P7 & CABLE_DETECT_P7_5) != 0)
#define K530_BOOST_UPDATE() (BOOST_EN = !(P7 & CABLE_DETECT_P7_5))

// K1 mode switch, inputs with pull-up. (A, B): 2.4G = (1, 1), BT1 = (1, 0),
// BT2 = (0, 1), (0, 0) = between positions.
#define MODE_SW_A_P1_0 _P1_0
#define MODE_SW_B_P5_6 _P5_6

// Unused outputs (columns 14-19 of the reference design): kept low.
#define UNUSED_OUT_P1_MASK (uint8_t)(_P1_1 | _P1_2 | _P1_3 | _P1_4 | _P1_5)
#define UNUSED_OUT_P2_MASK (uint8_t)(_P2_0)

// Sleep pins (user_sleep.c): P7.0 is an unused row of the reference design,
// kept as a wake pin as stock does. P5.5 is the charge status input.
#define UNUSED_ROW_P7_0    _P7_0
#define CHARGE_STATUS_P5_5 _P5_5

// BK3632 bit-banged SPI, transmit-only (bk3632-tx, wireless.c): this module
// never answers, so MISO and ACK are never read.

#define RF_BB_SPI_CS   P7_4
#define RF_BB_SPI_SCK  P4_7
#define RF_BB_SPI_MISO P0_6
#define RF_BB_SPI_MOSI P0_7
#define RF_BB_SPI_MOT  P0_5
#define RF_BB_SPI_ACK  P4_2

#define RF_BB_SPI_CS_P7_4   _P7_4
#define RF_BB_SPI_SCK_P4_7  _P4_7
#define RF_BB_SPI_MISO_P0_6 _P0_6
#define RF_BB_SPI_MOSI_P0_7 _P0_7
#define RF_BB_SPI_MOT_P0_5  _P0_5
#define RF_BB_SPI_ACK_P4_2  _P4_2

enum custom_keycodes {
    FX_NEXT = SAFE_RANGE, // cycle to the next RGB animation
    FX_PREV,              // cycle to the previous RGB animation
    LED_TOG,              // backlight off / on
    BRI_UP,               // backlight brightness up
    BRI_DN,               // backlight brightness down
    SPD_UP,               // animation speed up
    SPD_DN,               // animation speed down
    HUE_UP,               // Solid effect colour: next hue step (wraps; 16 = white)
    HUE_DN,               // Solid effect colour: previous hue step (wraps)
    BAT_LVL,              // show the battery level on the number row for about 3 s
    ST_DUMP,              // type the keyboard's state as text (layout `default`)

    RF_PAIR,     // wireless (layout `default`): BK3632 pairing for the active link
    RF_LINK_24,  // wireless (layout `default`): use 2.4G until K1 moves
    RF_LINK_BT1, // wireless (layout `default`): use BT1 until K1 moves
    RF_LINK_BT2, // wireless (layout `default`): use BT2 until K1 moves

    KB_SAFE_RANGE,
};

// clang-format off

// 61-key ANSI. Kcc_r = column cc, smk row r. Positions without a switch are KC_NO.
#define LAYOUT_61_ANSI( \
                   K00_0, K01_0, K02_0, K03_0, K04_0, K05_0, K06_0, K07_0, K08_0, K09_0, K10_0, K11_0, K12_0, K13_0, \
                   K00_1, K01_1, K02_1, K03_1, K04_1, K05_1, K06_1, K07_1, K08_1, K09_1, K10_1, K11_1, K12_1, K13_1, \
                   K00_2, K01_2, K02_2, K03_2, K04_2, K05_2, K06_2, K07_2, K08_2, K09_2, K10_2, K11_2,        K13_2, \
                   K00_3, K01_3, K02_3, K03_3, K04_3, K05_3, K06_3, K07_3, K08_3, K09_3, K10_3,               K13_3, \
                   K00_4, K01_4, K02_4,                      K05_4,               K08_4, K09_4,        K12_4, K13_4  \
                 ) { \
    { K00_0, K01_0, K02_0, K03_0, K04_0, K05_0, K06_0, K07_0, K08_0, K09_0, K10_0, K11_0, K12_0, K13_0 }, \
    { K00_1, K01_1, K02_1, K03_1, K04_1, K05_1, K06_1, K07_1, K08_1, K09_1, K10_1, K11_1, K12_1, K13_1 }, \
    { K00_2, K01_2, K02_2, K03_2, K04_2, K05_2, K06_2, K07_2, K08_2, K09_2, K10_2, K11_2, KC_NO, K13_2 }, \
    { K00_3, K01_3, K02_3, K03_3, K04_3, K05_3, K06_3, K07_3, K08_3, K09_3, K10_3, KC_NO, KC_NO, K13_3 }, \
    { K00_4, K01_4, K02_4, KC_NO, KC_NO, K05_4, KC_NO, KC_NO, K08_4, K09_4, KC_NO, KC_NO, K12_4, K13_4 }  \
}

// clang-format on

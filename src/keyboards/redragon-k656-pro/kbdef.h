#pragma once

#include "sh68f90.h"
#include "keycodes.h"
#include <stdint.h>
#include <stdbool.h>

// Redragon K656WGB-RGB-PRO: SH68F90A family MCU and a two-way BK3632 radio.
// Rows and columns are numbered as in the stock firmware.
//
// The LED matrix is turned by 90 degrees compared with the K530 / NuPhy boards:
// the key columns also select the LEDs (active low), and the 18 PWM pins are
// 6 rows x R, G, B. An LED is on when its column is low AND its PWM pin is
// high, so a PWM pin must never be held high while a column is low.

#define MATRIX_ROWS 6
#define MATRIX_COLS 19

// Power-on ISP escape (smk/early_isp.c): hold Esc (column 0, row 0) or Enter
// (column 13, row 3) at power-on to enter the stock ISP bootloader.
// early_isp_col_select() (user_matrix.c) knows only these two columns.
#define EARLY_ISP_KEY_COLS {0, 13}
#define EARLY_ISP_KEY_ROWS {0, 3}

// Its pins: only SFRs, registers and the stack (nothing is initialised yet).
// Rows: pull-ups on (the pins are inputs after reset).
// Columns to inputs: they are inputs after a reset, but not if the app is
// entered again without one (a crash into the reset vector). The latches must
// never pull all 21 columns low at once. Then the latches low (the columns stay
// inputs), so a column never drives high and every latch ends in the reset
// state, low.
#define EARLY_ISP_PINS_PREPARE()            \
    do {                                    \
        GPIO_PULLUP_ON(7, KB_ROWS_P7_MASK); \
        GPIO_PULLUP_ON(5, KB_ROWS_P5_MASK); \
        GPIO_INPUT(0, KB_C_P0_MASK);        \
        GPIO_INPUT(4, KB_C_P4_MASK);        \
        GPIO_INPUT(5, KB_C_P5_MASK);        \
        GPIO_INPUT(6, KB_C_P6_MASK);        \
        GPIO_INPUT(7, KB_C_P7_MASK);        \
        GPIO_LOW(0, KB_C_P0_MASK);          \
        GPIO_LOW(4, KB_C_P4_MASK);          \
        GPIO_LOW(5, KB_C_P5_MASK);          \
        GPIO_LOW(6, KB_C_P6_MASK);          \
        GPIO_LOW(7, KB_C_P7_MASK);          \
    } while (0)
#define EARLY_ISP_PINS_RESTORE()             \
    do {                                     \
        GPIO_PULLUP_OFF(7, KB_ROWS_P7_MASK); \
        GPIO_PULLUP_OFF(5, KB_ROWS_P5_MASK); \
    } while (0)

// The columns stay inputs, but for the one that is checked: these make it an
// output with its latch low. The normal select (user_matrix.c) only changes the
// latch, so it would drive nothing.
void early_isp_col_select(uint8_t col);
void early_isp_col_deselect(uint8_t col);
#define EARLY_ISP_COL_SELECT(col)   early_isp_col_select(col)
#define EARLY_ISP_COL_DESELECT(col) early_isp_col_deselect(col)

// Scan period. Timer 2 runs one key scan and one 400 us LED subframe in turn.
// matrix_scan_full() takes 712 us in the release image and 735 us in the debug
// one (CPU cycles counted at 24 MHz, no key held; not measured on the board), so
// a scan comes at least every 712 + 400 us, rounded down to 10 us. In `ledwalk`
// it also switches the LEDs off, which takes about 10 us more: the lower bound
// of 1110 us still holds.
//
// Key debounce (smk/matrix.c, QMK sym_defer_g): a change must be stable for
// 5 ms. 5 scans of at least 1110 us = at least 5.5 ms.
#define MATRIX_DEBOUNCE_MS 5
#ifndef K656_FULL_IMAGE
#    define MATRIX_SCAN_PERIOD_US 1110
#else

// K656_FULL_IMAGE (meson.build): the `default` image, with radio, LED tick and
// sleep.
//
// Its tick (k656_tick.c) has no Timer 2 pattern. One column (LEDs and keys) per
// PWM period of 240 us, columns 0-18 = one frame of 4.56 ms (219 Hz). Debounce:
// 5 ms = 2 frames.
#    define LED_SLOT_PERIOD       1440 // PWM counts of 1/6 us
#    define LED_SLOT_US           (LED_SLOT_PERIOD / 6)
#    define LED_SLOTS             19 // columns 19 and 20 have no LED (NOTES 11)
#    define MATRIX_SCAN_PERIOD_US (LED_SLOT_US * LED_SLOTS)

// The tick interrupt reads the rows and hands them in, one column at a time
// (smk/matrix.h).
#    define MATRIX_SCAN_FEED

// Clock (smk/timer.h): one count each 4 slots = 0.96 ms.
#    define TICK_SLOTS    4
#    define TIMER_TICK_US (LED_SLOT_US * TICK_SLOTS)

// Wait after the last settings change before the flash write (smk/settings.h).
#    define SETTINGS_SAVE_DELAY_MS 5000

// Idle sleep (user_sleep.c): seconds without a key change (smk/sleep.c).
#    define SLEEP_IDLE_S 180
#endif

// Row Pin Bits (input, pull-up, active low)
#define KB_R0_P7_0 _P7_0
#define KB_R1_P7_1 _P7_1
#define KB_R2_P7_2 _P7_2
#define KB_R3_P7_3 _P7_3
#define KB_R4_P5_3 _P5_3
#define KB_R5_P5_4 _P5_4

// Row pins per port
#define KB_ROWS_P7_MASK (uint8_t)(KB_R0_P7_0 | KB_R1_P7_1 | KB_R2_P7_2 | KB_R3_P7_3)
#define KB_ROWS_P5_MASK (uint8_t)(KB_R4_P5_3 | KB_R5_P5_4)

// The row byte: bit n = row n, 1 = idle (pull-up), 0 = a key on a driven
// column. SFR reads only, so the power-on escape may use it before data init.
#define KB_READ_ROWS() (uint8_t)((P7 & KB_ROWS_P7_MASK) | ((P5 & KB_ROWS_P5_MASK) << 1) | 0xC0)

// Column Pin Bits (output: selected = low, idle = high)
#define KB_C0_P6_0  _P6_0
#define KB_C1_P6_1  _P6_1
#define KB_C2_P6_2  _P6_2
#define KB_C3_P6_3  _P6_3
#define KB_C4_P6_4  _P6_4
#define KB_C5_P6_5  _P6_5
#define KB_C6_P6_6  _P6_6
#define KB_C7_P6_7  _P6_7
#define KB_C8_P5_0  _P5_0
#define KB_C9_P5_1  _P5_1
#define KB_C10_P5_2 _P5_2
#define KB_C11_P5_7 _P5_7
#define KB_C12_P4_0 _P4_0
#define KB_C13_P4_2 _P4_2
#define KB_C14_P4_3 _P4_3
#define KB_C15_P4_5 _P4_5
#define KB_C16_P4_6 _P4_6
#define KB_C17_P7_4 _P7_4
#define KB_C18_P0_5 _P0_5

// Columns 19 and 20 of the stock scan: no keys and no LEDs (NOTES 11). Idle
// while awake; only `ledwalk` selects them. Low in the sleep, as all columns.
#define SPARE_C19_P0_6 _P0_6
#define SPARE_C20_P0_7 _P0_7

// Column pins per port. P0 includes columns 19 and 20.
#define KB_C_P0_MASK (uint8_t)(KB_C18_P0_5 | SPARE_C19_P0_6 | SPARE_C20_P0_7)
#define KB_C_P4_MASK (uint8_t)(KB_C12_P4_0 | KB_C13_P4_2 | KB_C14_P4_3 | KB_C15_P4_5 | KB_C16_P4_6)
#define KB_C_P5_MASK (uint8_t)(KB_C8_P5_0 | KB_C9_P5_1 | KB_C10_P5_2 | KB_C11_P5_7)
#define KB_C_P6_MASK (uint8_t)(KB_C0_P6_0 | KB_C1_P6_1 | KB_C2_P6_2 | KB_C3_P6_3 | KB_C4_P6_4 | KB_C5_P6_5 | KB_C6_P6_6 | KB_C7_P6_7) // all of P6
#define KB_C_P7_MASK (uint8_t)(KB_C17_P7_4)

// All 21 columns to idle (latch high).
#define KB_COLS_HIGH()              \
    do {                            \
        GPIO_HIGH(0, KB_C_P0_MASK); \
        GPIO_HIGH(4, KB_C_P4_MASK); \
        GPIO_HIGH(5, KB_C_P5_MASK); \
        GPIO_HIGH(6, KB_C_P6_MASK); \
        GPIO_HIGH(7, KB_C_P7_MASK); \
    } while (0)

// LED PWM pins: PWM20-25 = P1.0-5, PWM10-15 = P2.0-5, PWM00-05 = P3.0-5.
#define LED_PWM_PINS_MASK (uint8_t)0x3F // the same bits on P1, P2 and P3

// LED positions (NOTES 11): the LED of a key is at the key's column and row.
// Rows with a key LED per column 0-18, bit n = row n, status LEDs not included.
// The initialiser list of a table (layouts/default/k656_backlight.c).
#define LED_KEY_ROWS                                                              \
    {                                                                             \
        0x3F, 0x3F, 0x3F, 0x1F, 0x1F, 0x3F, 0x1F, 0x1F, 0x3F, 0x3F, /* c0-c9 */   \
        0x3F, 0x0F, 0x07, 0x3F, 0x31, 0x3F, 0x3F, 0x3F, 0x17,       /* c10-c18 */ \
    }

// Status LEDs: three RGB positions without a key.
#define LED_CONN_COL 14 // connection LED: one RGB LED
#define LED_CONN_ROW 2
#define LED_BATT_COL 14 // R battery 2, G battery 3, B battery 1
#define LED_BATT_ROW 3
#define LED_LOCK_COL 4 // R Caps Lock, G Num Lock, B battery 4
#define LED_LOCK_ROW 5

// Host lock LEDs, the same bits in the USB LED report and the radio status.
#define HOST_LED_NUM  0x01
#define HOST_LED_CAPS 0x02

// Power pins
#define CABLE_DETECT_P4_4  _P4_4 // input, no pull-up: 1 = USB cable power present
#define BOOST_EN           P7_6  // output: LED supply boost, on while there is no cable power
#define BOOST_EN_P7_6      _P7_6
#define CHARGE_STATUS_P7_7 _P7_7 // input, pull-up: 0 = charging

// P4 is read as a byte: the simulator models the level of P4.4 only for byte reads.
#define K656_BOOST_UPDATE() (BOOST_EN = !(P4 & CABLE_DETECT_P4_4))

// Mode switch, inputs with pull-up. (P5.5, P5.6): USB = (1, 1), 2.4G = (0, x),
// Bluetooth = (1, 0). Read by the `default` image (wireless.c).
#define MODE_SW_A_P5_5 _P5_5
#define MODE_SW_B_P5_6 _P5_6

// BK3632 radio lines. Idle (released) after user_init(), see radio_pins_idle();
// only the `default` image drives them (k656_link.c).
#define RF_BB_SPI_MOT       P0_2
#define RF_BB_SPI_MISO      P0_3
#define RF_BB_SPI_MOSI      P0_4
#define RF_BB_SPI_ACK       P4_1
#define RF_BB_SPI_SCK       P4_7
#define RF_BB_SPI_CS        P7_5
#define RF_BB_SPI_MOT_P0_2  _P0_2
#define RF_BB_SPI_MISO_P0_3 _P0_3
#define RF_BB_SPI_MOSI_P0_4 _P0_4
#define RF_BB_SPI_ACK_P4_1  _P4_1
#define RF_BB_SPI_SCK_P4_7  _P4_7
#define RF_BB_SPI_CS_P7_5   _P7_5

// clang-format off

// 100-key ANSI. Kcc_r = column cc, row r. Positions without a switch are KC_NO.
#define LAYOUT_100_ANSI( \
    K00_0, K01_0, K02_0, K03_0, K04_0, K05_0, K06_0, K07_0, K08_0, K09_0, K10_0, K11_0, K12_0, K13_0, K14_0, K15_0, K16_0, K17_0, K18_0, \
    K00_1, K01_1, K02_1, K03_1, K04_1, K05_1, K06_1, K07_1, K08_1, K09_1, K10_1, K11_1, K12_1, K13_1,        K15_1, K16_1, K17_1, K18_1, \
    K00_2, K01_2, K02_2, K03_2, K04_2, K05_2, K06_2, K07_2, K08_2, K09_2, K10_2, K11_2, K12_2, K13_2,        K15_2, K16_2, K17_2, K18_2, \
    K00_3, K01_3, K02_3, K03_3, K04_3, K05_3, K06_3, K07_3, K08_3, K09_3, K10_3, K11_3,        K13_3,        K15_3, K16_3, K17_3,        \
    K00_4, K01_4, K02_4, K03_4, K04_4, K05_4, K06_4, K07_4, K08_4, K09_4, K10_4,               K13_4, K14_4, K15_4, K16_4, K17_4, K18_4, \
    K00_5, K01_5, K02_5,               K05_5,               K08_5, K09_5, K10_5,               K13_5, K14_5, K15_5, K16_5, K17_5         \
  ) { \
    { K00_0, K01_0, K02_0, K03_0, K04_0, K05_0, K06_0, K07_0, K08_0, K09_0, K10_0, K11_0, K12_0, K13_0, K14_0, K15_0, K16_0, K17_0, K18_0 }, \
    { K00_1, K01_1, K02_1, K03_1, K04_1, K05_1, K06_1, K07_1, K08_1, K09_1, K10_1, K11_1, K12_1, K13_1, KC_NO, K15_1, K16_1, K17_1, K18_1 }, \
    { K00_2, K01_2, K02_2, K03_2, K04_2, K05_2, K06_2, K07_2, K08_2, K09_2, K10_2, K11_2, K12_2, K13_2, KC_NO, K15_2, K16_2, K17_2, K18_2 }, \
    { K00_3, K01_3, K02_3, K03_3, K04_3, K05_3, K06_3, K07_3, K08_3, K09_3, K10_3, K11_3, KC_NO, K13_3, KC_NO, K15_3, K16_3, K17_3, KC_NO }, \
    { K00_4, K01_4, K02_4, K03_4, K04_4, K05_4, K06_4, K07_4, K08_4, K09_4, K10_4, KC_NO, KC_NO, K13_4, K14_4, K15_4, K16_4, K17_4, K18_4 }, \
    { K00_5, K01_5, K02_5, KC_NO, KC_NO, K05_5, KC_NO, KC_NO, K08_5, K09_5, K10_5, KC_NO, KC_NO, K13_5, K14_5, K15_5, K16_5, K17_5, KC_NO }  \
}

// clang-format on

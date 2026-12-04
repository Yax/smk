#include "kbdef.h"
#include "gpio.h"
#include "ldo.h"
#include "clock.h"
#include "isp.h"
#include "user_matrix.h"

// Power-on ISP escape: the way back to the stock bootloader without a hardware
// programmer. __sdcc_external_startup (sino51lib/startup.c) calls the hook as
// its first instruction, so only the reset ljmp, crt0's `mov sp` and two lcalls
// run before it. Nothing is initialised yet (no XINIT copy, RAM not cleared),
// so this file uses only SFRs, registers, the stack and constant tables in
// code memory: no static or __xdata variables, no initialised data. The
// column select/deselect functions of user_matrix.c touch only SFRs too.
//
// Entry state from the stock bootloader (redragon re/NOTES.md "Cold boot"):
// CLKCON = 0x0C (24 MHz RC), regulator and PLL off, EA = 0. The stock ISP
// entry (0xFF00) needs the regulator on and the PLL running, and starts
// neither, so a held key runs ldo_init() and clock_init() before isp_jump().
//
// Only Esc or Enter (EARLY_ISP_KEY_COLS / _ROWS in kbdef.h) enter ISP, alone
// or with other keys; any other key, or none, starts the application.

#ifndef ISP_ENABLE
#    error "redragon-k530-pro: the power-on ISP escape needs ISP_ENABLE (meson option isp=enabled)"
#endif

#if !defined(EARLY_ISP_KEY_COLS) || !defined(EARLY_ISP_KEY_ROWS)
#    error "redragon-k530-pro: define EARLY_ISP_KEY_COLS and EARLY_ISP_KEY_ROWS in kbdef.h"
#endif

// The escape keys (kbdef.h), in code memory: they need no data init.
static const __code uint8_t early_key_cols[] = EARLY_ISP_KEY_COLS;
static const __code uint8_t early_key_rows[] = EARLY_ISP_KEY_ROWS;

#define EARLY_KEYS (sizeof(early_key_cols) / sizeof(early_key_cols[0]))

_Static_assert(sizeof(early_key_cols) == sizeof(early_key_rows), "EARLY_ISP_KEY_COLS and EARLY_ISP_KEY_ROWS differ in length");

#define EARLY_ROW_PULLUPS_P7 (uint8_t)(KB_R0_P7_1 | KB_R1_P7_2 | KB_R2_P7_3)
#define EARLY_ROW_PULLUPS_P5 (uint8_t)(KB_R3_P5_3 | KB_R4_P5_4)

#define EARLY_SAMPLES      8
#define EARLY_SETTLE_FIRST 200 // loop passes after the column goes low
#define EARLY_SETTLE       50  // loop passes between two samples

#define EARLY_SETTLE_LOOP(n)                                \
    do {                                                    \
        for (uint8_t settle = (n); settle != 0; settle--) { \
            __asm__("nop");                                 \
        }                                                   \
    } while (0)

void    startup_early_hook(void);
uint8_t early_isp_read_rows(void);

// The row byte of user_matrix_read_rows(): bit n = row Rn, 1 = idle (pull-up),
// 0 = a key on a driven column. Its own function so tests can break on it.
uint8_t early_isp_read_rows(void)
{
    return (uint8_t)(((P7 >> 1) & 0x07) | (P5 & 0x18) | 0xE0);
}

void startup_early_hook(void)
{
    uint8_t held = 0;

    // Rows: pull-ups on (the pins are inputs after reset).
    GPIO_PULLUP_ON(7, EARLY_ROW_PULLUPS_P7);
    GPIO_PULLUP_ON(5, EARLY_ROW_PULLUPS_P5);

    // Column latches low first (the columns stay inputs), so a column never
    // drives high and every latch ends in the reset state, low.
    GPIO_LOW(2, KB_C_P2_MASK);
    GPIO_LOW(3, KB_C_P3_MASK);
    GPIO_LOW(5, KB_C_P5_MASK);

    // One escape key at a time: only its column is driven and only its row
    // counts, so no other key, on that row or that column, can trigger the
    // escape.
    for (uint8_t k = 0; k < EARLY_KEYS; k++) {
        uint8_t rows_seen_high = 0;

        user_matrix_col_select(early_key_cols[k]);

        EARLY_SETTLE_LOOP(EARLY_SETTLE_FIRST);

        // All samples of all keys are always taken, so the check takes the
        // same time whatever is held.
        for (uint8_t i = 0; i < EARLY_SAMPLES; i++) {
            rows_seen_high |= early_isp_read_rows();
            EARLY_SETTLE_LOOP(EARLY_SETTLE);
        }

        // Back to input (its latch is low).
        user_matrix_col_deselect(early_key_cols[k]);

        // Held = the key's row was low in every sample.
        if (!(rows_seen_high & (uint8_t)(1 << early_key_rows[k]))) {
            held = 1;
        }
    }

    // Always restore the reset state: the row pull-ups off again.
    GPIO_PULLUP_OFF(7, EARLY_ROW_PULLUPS_P7);
    GPIO_PULLUP_OFF(5, EARLY_ROW_PULLUPS_P5);

    if (held) {
        ldo_init();
        clock_init();
        isp_jump(); // never returns
    }
}

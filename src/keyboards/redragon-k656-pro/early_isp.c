#include "kbdef.h"
#include "gpio.h"
#include "ldo.h"
#include "clock.h"
#include "isp.h"

// Power-on ISP escape: the way back to the stock bootloader without a hardware
// programmer. __sdcc_external_startup (sino51lib/startup.c) calls the hook as
// its first instruction, so only the reset ljmp, crt0's `mov sp` and two lcalls
// run before it. Nothing is initialised yet (no XINIT copy, RAM not cleared),
// so this file uses only SFRs, registers, the stack and constant tables in
// code memory: no static or __xdata variables, no initialised data.
//
// The columns are inputs here (reset state) and stay so, but for the one that
// is checked: early_col_select() makes it an output with its latch low. The
// select of user_matrix.c only changes the latch, so it would drive nothing.
//
// Entry state from the stock bootloader: CLKCON = 0x0C (24 MHz RC), regulator
// and PLL off, EA = 0. The stock ISP entry (0xFF00) needs the regulator on and
// the PLL running, and starts neither, so a held key runs ldo_init() and
// clock_init() before isp_jump().
//
// Only Esc or Enter (EARLY_ISP_KEY_COLS / _ROWS in kbdef.h) enter ISP, alone
// or with other keys; any other key, or none, starts the application.

#ifndef ISP_ENABLE
#    error "redragon-k656-pro: the power-on ISP escape needs ISP_ENABLE (meson option isp=enabled)"
#endif

#if !defined(EARLY_ISP_KEY_COLS) || !defined(EARLY_ISP_KEY_ROWS)
#    error "redragon-k656-pro: define EARLY_ISP_KEY_COLS and EARLY_ISP_KEY_ROWS in kbdef.h"
#endif

// The escape keys (kbdef.h), in code memory: they need no data init.
static const __code uint8_t early_key_cols[] = EARLY_ISP_KEY_COLS;
static const __code uint8_t early_key_rows[] = EARLY_ISP_KEY_ROWS;

#define EARLY_KEYS (sizeof(early_key_cols) / sizeof(early_key_cols[0]))

_Static_assert(sizeof(early_key_cols) == sizeof(early_key_rows), "EARLY_ISP_KEY_COLS and EARLY_ISP_KEY_ROWS differ in length");

#define EARLY_SAMPLES      8
#define EARLY_SETTLE_FIRST 200 // loop passes after the column goes low (~95 us at 24 MHz)
#define EARLY_SETTLE       50  // loop passes between two samples (~26 us); whole check ~640 us

#define EARLY_SETTLE_LOOP(n)                                \
    do {                                                    \
        for (uint8_t settle = (n); settle != 0; settle--) { \
            __asm__("nop");                                 \
        }                                                   \
    } while (0)

// Esc's and Enter's columns only (EARLY_ISP_KEY_COLS in kbdef.h). The latch is
// cleared again first, so the pin can never drive high.
static void early_col_select(uint8_t col)
{
    switch (col) {
        case 0:
            GPIO_LOW(6, KB_C0_P6_0);
            GPIO_OUTPUT(6, KB_C0_P6_0);
            break;
        case 13:
            GPIO_LOW(4, KB_C13_P4_2);
            GPIO_OUTPUT(4, KB_C13_P4_2);
            break;
    }
}

static void early_col_deselect(uint8_t col) // back to input
{
    switch (col) {
        case 0:
            GPIO_INPUT(6, KB_C0_P6_0);
            break;
        case 13:
            GPIO_INPUT(4, KB_C13_P4_2);
            break;
    }
}

void    startup_early_hook(void);
uint8_t early_isp_read_rows(void);

// KB_READ_ROWS() in its own function: a test hook (the tests break on it).
uint8_t early_isp_read_rows(void)
{
    return KB_READ_ROWS();
}

void startup_early_hook(void)
{
    uint8_t held = 0;

    // Rows: pull-ups on (the pins are inputs after reset).
    GPIO_PULLUP_ON(7, KB_ROWS_P7_MASK);
    GPIO_PULLUP_ON(5, KB_ROWS_P5_MASK);

    // Columns to inputs: they are inputs after a reset, but not if the app
    // is entered again without one (a crash into the reset vector). The
    // latches below must never pull all 21 columns low at once.
    GPIO_INPUT(0, KB_C_P0_MASK);
    GPIO_INPUT(4, KB_C_P4_MASK);
    GPIO_INPUT(5, KB_C_P5_MASK);
    GPIO_INPUT(6, KB_C_P6_MASK);
    GPIO_INPUT(7, KB_C_P7_MASK);

    // Column latches low (the columns stay inputs), so a column never
    // drives high and every latch ends in the reset state, low.
    GPIO_LOW(0, KB_C_P0_MASK);
    GPIO_LOW(4, KB_C_P4_MASK);
    GPIO_LOW(5, KB_C_P5_MASK);
    GPIO_LOW(6, KB_C_P6_MASK);
    GPIO_LOW(7, KB_C_P7_MASK);

    // One escape key at a time: only its column is driven and only its row
    // counts, so no other key, on that row or that column, can trigger the
    // escape.
    for (uint8_t k = 0; k < EARLY_KEYS; k++) {
        uint8_t rows_seen_high = 0;

        early_col_select(early_key_cols[k]);

        EARLY_SETTLE_LOOP(EARLY_SETTLE_FIRST);

        // All samples of all keys are always taken, so the check takes the
        // same time whatever is held.
        for (uint8_t i = 0; i < EARLY_SAMPLES; i++) {
            rows_seen_high |= early_isp_read_rows();
            EARLY_SETTLE_LOOP(EARLY_SETTLE);
        }

        // Back to input (its latch is low).
        early_col_deselect(early_key_cols[k]);

        // Held = the key's row was low in every sample.
        if (!(rows_seen_high & (uint8_t)(1 << early_key_rows[k]))) {
            held = 1;
        }
    }

    // Always restore the reset state: the row pull-ups off again.
    GPIO_PULLUP_OFF(7, KB_ROWS_P7_MASK);
    GPIO_PULLUP_OFF(5, KB_ROWS_P5_MASK);

    if (held) {
        ldo_init();
        clock_init();
        isp_jump(); // never returns
    }
}

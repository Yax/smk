#ifndef STARTUP_EARLY_HOOK
typedef int early_isp_disabled_placeholder_t;
#else

#    include "kbdef.h"
#    include "gpio.h"
#    include "ldo.h"
#    include "clock.h"
#    include "isp.h"
#    include "user_matrix.h"

// Power-on ISP escape: the way back to the stock bootloader without a hardware
// programmer. __sdcc_external_startup (sino51lib/startup.c) calls the hook as
// its first instruction, so only the reset ljmp, crt0's `mov sp` and two lcalls
// run before it. Nothing is initialised yet (no XINIT copy, RAM not cleared),
// so this file uses only SFRs, registers, the stack and constant tables in
// code memory: no static or __xdata variables, no initialised data. The same
// rule holds for everything a board gives it in kbdef.h.
//
// Entry state from the stock bootloader: CLKCON = 0x0C (24 MHz RC), regulator
// and PLL off, EA = 0. The stock ISP entry (0xFF00) needs the regulator on and
// the PLL running, and starts neither, so a held key runs ldo_init() and
// clock_init() before isp_jump().
//
// Only Esc or Enter (EARLY_ISP_KEY_COLS / _ROWS) enter ISP, alone or with other
// keys; any other key, or none, starts the application.
//
// Built only with STARTUP_EARLY_HOOK (a cc_arg of the board). kbdef.h defines:
//   EARLY_ISP_KEY_COLS, _KEY_ROWS  the escape keys, as initialiser lists
//                                  (rows 0-7: one row byte)
//   KB_READ_ROWS()                 the row byte: bit n = row n, 0 = key down
//   EARLY_ISP_PINS_PREPARE()       row pull-ups on, all columns inputs with
//                                  their latches low
//   EARLY_ISP_PINS_RESTORE()       back to the reset state: row pull-ups off
//   EARLY_ISP_COL_SELECT(col)      this column (an escape key's) to output, low
//   EARLY_ISP_COL_DESELECT(col)    and back to input
//
// Rules for these macros:
// - A column never drives high, and the columns never drive low all at once.
//   PREPARE: when the columns can be outputs at this point (the application
//   entered again without a reset, e.g. a crash into the reset vector), first
//   make them inputs, then clear their latches. A board that relies on the
//   reset state (columns are inputs) clears the latches only.
// - COL_SELECT clears the latch before it makes the pin an output, and handles
//   every column of EARLY_ISP_KEY_COLS: a column it does not know leaves that
//   escape key dead, without a build error.
// - The settle times below are loop counts at the 24 MHz boot clock.

#    ifndef ISP_ENABLE
#        error "the power-on ISP escape needs ISP_ENABLE (meson option isp=enabled)"
#    endif

#    if !defined(EARLY_ISP_KEY_COLS) || !defined(EARLY_ISP_KEY_ROWS)
#        error "STARTUP_EARLY_HOOK: define EARLY_ISP_KEY_COLS and EARLY_ISP_KEY_ROWS in kbdef.h"
#    endif

#    if !defined(EARLY_ISP_PINS_PREPARE) || !defined(EARLY_ISP_PINS_RESTORE) || !defined(EARLY_ISP_COL_SELECT) || !defined(EARLY_ISP_COL_DESELECT) || !defined(KB_READ_ROWS)
#        error "STARTUP_EARLY_HOOK: define KB_READ_ROWS and the EARLY_ISP_ pin macros in kbdef.h (see above)"
#    endif

// The escape keys (kbdef.h), in code memory: they need no data init.
static const __code uint8_t early_key_cols[] = EARLY_ISP_KEY_COLS;
static const __code uint8_t early_key_rows[] = EARLY_ISP_KEY_ROWS;

#    define EARLY_KEYS (sizeof(early_key_cols) / sizeof(early_key_cols[0]))

_Static_assert(sizeof(early_key_cols) == sizeof(early_key_rows), "EARLY_ISP_KEY_COLS and EARLY_ISP_KEY_ROWS differ in length");

#    define EARLY_SAMPLES      8
#    define EARLY_SETTLE_FIRST 200 // loop passes after the column goes low (~95 us at 24 MHz)
#    define EARLY_SETTLE       50  // loop passes between two samples (~26 us); whole check ~640 us

#    define EARLY_SETTLE_LOOP(n)                            \
    do {                                                    \
        for (uint8_t settle = (n); settle != 0; settle--) { \
            __asm__("nop");                                 \
        }                                                   \
    } while (0)

void    startup_early_hook(void);
uint8_t early_isp_read_rows(void);

// A function of its own: the escape tests of the flash gate stop here (tests/devices.py power_on()).
uint8_t early_isp_read_rows(void)
{
    return KB_READ_ROWS();
}

void startup_early_hook(void)
{
    uint8_t held = 0;

    EARLY_ISP_PINS_PREPARE();

    // One escape key at a time: only its column is driven and only its row
    // counts, so no other key, on that row or that column, can trigger the
    // escape.
    for (uint8_t k = 0; k < EARLY_KEYS; k++) {
        uint8_t rows_seen_high = 0;

        EARLY_ISP_COL_SELECT(early_key_cols[k]);

        EARLY_SETTLE_LOOP(EARLY_SETTLE_FIRST);

        // All samples of all keys are always taken, so the check takes the
        // same time whatever is held.
        for (uint8_t i = 0; i < EARLY_SAMPLES; i++) {
            rows_seen_high |= early_isp_read_rows();
            EARLY_SETTLE_LOOP(EARLY_SETTLE);
        }

        // Back to input (its latch is low).
        EARLY_ISP_COL_DESELECT(early_key_cols[k]);

        // Held = the key's row was low in every sample.
        if (!(rows_seen_high & (uint8_t)(1 << early_key_rows[k]))) {
            held = 1;
        }
    }

    // Always, held or not.
    EARLY_ISP_PINS_RESTORE();

    if (held) {
        ldo_init();
        clock_init();
        isp_jump(); // never returns
    }
}

#endif

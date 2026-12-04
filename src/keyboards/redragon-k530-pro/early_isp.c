#include "kbdef.h"
#include "gpio.h"
#include "ldo.h"
#include "clock.h"
#include "isp.h"

// Power-on ISP escape: the way back to the stock bootloader without a hardware
// programmer. __sdcc_external_startup (sino51lib/startup.c) calls the hook as
// its first instruction, so only the reset ljmp, crt0's `mov sp` and two lcalls
// run before it. Nothing is initialised yet (no XINIT copy, RAM not cleared),
// so this file uses only SFRs, registers and the stack: no static or __xdata
// variables, no initialised data.
//
// Entry state from the stock bootloader (redragon re/NOTES.md "Cold boot"):
// CLKCON = 0x0C (24 MHz RC), regulator and PLL off, EA = 0. The stock ISP
// entry (0xFF00) needs the regulator on and the PLL running, and starts
// neither, so a held key runs ldo_init() and clock_init() before isp_jump().

#ifndef ISP_ENABLE
#    error "redragon-k530-pro: the power-on ISP escape needs ISP_ENABLE (meson option isp=enabled)"
#endif

#ifndef EARLY_ISP_ANY_KEY
#    error "redragon-k530-pro: define EARLY_ISP_ANY_KEY in kbdef.h"
#endif

#if EARLY_ISP_ANY_KEY
// Every column driven, every row counted: any of the 61 keys enters ISP.
#    define EARLY_COLS_P2 KB_C_P2_MASK
#    define EARLY_COLS_P3 KB_C_P3_MASK
#    define EARLY_COLS_P5 KB_C_P5_MASK
#    define EARLY_ROWS    0x1F // R0-R4 in the row byte
#else
// Only C0 driven and only R0 counted: Esc (c0, r0) alone enters ISP.
#    define EARLY_COLS_P5 KB_C0_P5_0
#    define EARLY_ROWS    0x01 // R0 in the row byte
#endif

#define EARLY_ROW_PULLUPS_P7 (uint8_t)(KB_R0_P7_1 | KB_R1_P7_2 | KB_R2_P7_3)
#define EARLY_ROW_PULLUPS_P5 (uint8_t)(KB_R3_P5_3 | KB_R4_P5_4)

#define EARLY_SAMPLES      8
#define EARLY_SETTLE_FIRST 200 // loop passes after the columns go low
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
    uint8_t held = 1;

    // Rows: pull-ups on (the pins are inputs after reset).
    GPIO_PULLUP_ON(7, EARLY_ROW_PULLUPS_P7);
    GPIO_PULLUP_ON(5, EARLY_ROW_PULLUPS_P5);

    // Columns: latch low first, then output, so a column never drives high.
#if EARLY_ISP_ANY_KEY
    GPIO_LOW(2, EARLY_COLS_P2);
    GPIO_LOW(3, EARLY_COLS_P3);
#endif
    GPIO_LOW(5, EARLY_COLS_P5);
#if EARLY_ISP_ANY_KEY
    GPIO_OUTPUT(2, EARLY_COLS_P2);
    GPIO_OUTPUT(3, EARLY_COLS_P3);
#endif
    GPIO_OUTPUT(5, EARLY_COLS_P5);

    EARLY_SETTLE_LOOP(EARLY_SETTLE_FIRST);

    // Held = every sample has at least one counted row low. All samples are
    // always taken, so the check takes the same time either way.
    for (uint8_t i = 0; i < EARLY_SAMPLES; i++) {
        if (!(~early_isp_read_rows() & EARLY_ROWS)) {
            held = 0;
        }
        EARLY_SETTLE_LOOP(EARLY_SETTLE);
    }

    // Always restore the reset state: columns back to input (their latches
    // are already low, the reset value), then the pull-ups off again.
#if EARLY_ISP_ANY_KEY
    GPIO_INPUT(2, EARLY_COLS_P2);
    GPIO_INPUT(3, EARLY_COLS_P3);
#endif
    GPIO_INPUT(5, EARLY_COLS_P5);
    GPIO_PULLUP_OFF(7, EARLY_ROW_PULLUPS_P7);
    GPIO_PULLUP_OFF(5, EARLY_ROW_PULLUPS_P5);

    if (held) {
        ldo_init();
        clock_init();
        isp_jump(); // never returns
    }
}

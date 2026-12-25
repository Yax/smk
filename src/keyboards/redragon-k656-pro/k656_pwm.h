#pragma once

#include "pwm.h"
#include <stdint.h>

// The 18 LED PWM channels of the K656, for the LED drive (k656_tick.c) and the pin
// setup at boot (user_init.c). Values as stock (0x7501, 0xC4E1, 0xC6B5).
//
// The order in which the channels start is not here: the LED drive has it, with
// the reason.

// Rows and their channels: X(row, R, G, B). Pins: LED_PWM_PINS_MASK (kbdef.h).
#define K656_PWM_ROWS(X)      \
    X(0, PWM20, PWM21, PWM22) \
    X(1, PWM23, PWM24, PWM25) \
    X(2, PWM10, PWM11, PWM12) \
    X(3, PWM13, PWM14, PWM15) \
    X(4, PWM03, PWM04, PWM05) \
    X(5, PWM00, PWM01, PWM02)

// DUTY1 (start of the pulse) of the channel of (row, colour 0-2). Each channel
// starts one count after the one before, as stock, so they do not switch at the
// same time. `first` = DUTY1 of row 0, red.
#define K656_PWM_START(first, row, colour) ((first) + 3 * (row) + (colour))

// Control bytes. Channel 0 of a group has the enable bit of the whole group.
// MOD = 0 always when SS is set.
#define LED_CON_GROUP (uint8_t)(PWM_MODE_ENABLE | PWM_SS | PWM_CLK_DIV_4)
#define LED_CON_PWM00 (uint8_t)(LED_CON_GROUP | PWM_INT_ENABLE)
#define LED_CON_ON    (uint8_t)(PWM_SS)
#define LED_CON_OFF   (uint8_t)(PWM_MOD | PWM_CLK_DIV_4) // pin = GPIO, latch 0; stock's off state after boot

// The period of the three groups, in PWM counts of 1/6 us (a constant).
#define K656_PWM_PERIOD_SET(counts)           \
    do {                                      \
        PWM0PERDH = (uint8_t)((counts) >> 8); \
        PWM0PERDL = (uint8_t)(counts);        \
        PWM1PERDH = (uint8_t)((counts) >> 8); \
        PWM1PERDL = (uint8_t)(counts);        \
        PWM2PERDH = (uint8_t)((counts) >> 8); \
        PWM2PERDL = (uint8_t)(counts);        \
    } while (0)

// Writes `con` to all 18 channels, to turn them off: LED_CON_OFF, or PWM_CON_OFF
// (the reset value) at boot. Never to turn them on.
//
// The caller puts all columns high first (user_matrix_cols_deselect_all() or
// KB_COLS_HIGH()): then no LED can light, and the order of the channels does not
// matter. Exception: user_init(), before the pins are outputs.
void k656_pwm_all_off(uint8_t con);

// Every channel gets an empty pulse (dark) at its start: DUTY2 = DUTY1. Never
// DUTY2 = 0: the pin would be high up to DUTY1. `first` as in K656_PWM_START.
void k656_pwm_empty_pulses(uint8_t first);

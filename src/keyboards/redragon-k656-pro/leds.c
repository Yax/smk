#include "leds.h"
#include "kbdef.h"
#include "gpio.h"
#include "pwm.h"
#include "user_matrix.h"
#include <stdint.h>

// LED drive. An LED is on while its column is low AND its PWM pin is high.
// Nothing but the PWM duty limits the LED current, so the rules below are the
// protection of the LEDs, also if the CPU hangs at any instruction:
//
//   - While a PWM runs, the pulse of every channel is LED_PULSE counts or none,
//     and at most one column is low. A hang leaves an LED on for at most
//     LED_PULSE / LED_PERIOD = 2.8 % of the time (stock: 2.9 % at full level).
//   - Duties are written only while the PWM is off.
//   - Each PWM start begins a new pulse, so leds_show() must not run twice
//     within one period (180 us). The key scan between two LED slots takes
//     longer than that (smk/tick.c).
//
// Clock, period, pulse starts and control bytes are the ones of the stock
// firmware (0x7501, 0xC4E1, 0xC6B5).

#define LED_PERIOD 1080 // PWM counts of 1/6 us: 180 us
#define LED_PULSE  30

_Static_assert(LED_PULSE * 1000UL / LED_PERIOD <= 28, "LED pulse longer than 2.8 % of the period");

// Channel -> row and colour (kbdef.h: P1 / P2 / P3) and start of its pulse
// (DUTY1): X(channel, row, colour, start). The starts differ, as in stock, so
// the channels do not switch at the same time. All ends are below 0x100: the
// high bytes of the duties are always 0.
#define LED_CHANNELS(X)   \
    X(PWM20, 0, 0, 0x26)  \
    X(PWM21, 0, 1, 0x27)  \
    X(PWM22, 0, 2, 0x28)  \
    X(PWM23, 1, 0, 0x29)  \
    X(PWM24, 1, 1, 0x2A)  \
    X(PWM25, 1, 2, 0x2B)  \
    X(PWM10, 2, 0, 0x2C)  \
    X(PWM11, 2, 1, 0x2D)  \
    X(PWM12, 2, 2, 0x2E)  \
    X(PWM13, 3, 0, 0x2F)  \
    X(PWM14, 3, 1, 0x30)  \
    X(PWM15, 3, 2, 0x31)  \
    X(PWM03, 4, 0, 0x32)  \
    X(PWM04, 4, 1, 0x33)  \
    X(PWM05, 4, 2, 0x34)  \
    X(PWM00, 5, 0, 0x35)  \
    X(PWM01, 5, 1, 0x36)  \
    X(PWM02, 5, 2, 0x37)

// Dark = an empty pulse, DUTY2 = DUTY1. Never DUTY2 = 0: the pin would be high
// up to DUTY1.
#define LED_DUTY_INIT(pwm, r, c, start)     \
    SET_PWM_DUTY_1(pwm, (uint16_t)(start)); \
    SET_PWM_DUTY_2(pwm, (uint16_t)(start));

#define LED_DUTY_SET(pwm, r, c, start) \
    pwm##DUTY2H = 0;                   \
    pwm##DUTY2L = (color == (c) && (all_rows || row == (r))) ? (uint8_t)((start) + LED_PULSE) : (uint8_t)(start);

// Channel 0 of a group has the enable bit of the whole group. The interrupt
// flag of PWM00 is as stock; the interrupt itself stays off (IEN1).
#define LED_CON_GROUP (uint8_t)(PWM_MODE_ENABLE | PWM_SS | PWM_CLK_DIV_4)
#define LED_CON_PWM00 (uint8_t)(LED_CON_GROUP | PWM_INT_ENABLE)
#define LED_CON_ON    (uint8_t)(PWM_SS)
#define LED_CON_OFF   (uint8_t)(PWM_MOD | PWM_CLK_DIV_4) // pin = GPIO, latch 0

static void leds_pwm_off(void)
{
    PWM00CON = LED_CON_OFF;
    PWM01CON = LED_CON_OFF;
    PWM02CON = LED_CON_OFF;
    PWM03CON = LED_CON_OFF;
    PWM04CON = LED_CON_OFF;
    PWM05CON = LED_CON_OFF;

    PWM10CON = LED_CON_OFF;
    PWM11CON = LED_CON_OFF;
    PWM12CON = LED_CON_OFF;
    PWM13CON = LED_CON_OFF;
    PWM14CON = LED_CON_OFF;
    PWM15CON = LED_CON_OFF;

    PWM20CON = LED_CON_OFF;
    PWM21CON = LED_CON_OFF;
    PWM22CON = LED_CON_OFF;
    PWM23CON = LED_CON_OFF;
    PWM24CON = LED_CON_OFF;
    PWM25CON = LED_CON_OFF;
}

// Each group's counter starts before its other pins switch to PWM, so no pin
// is a PWM output while its counter stands still.
static void leds_pwm_on(void)
{
    PWM00CON = LED_CON_PWM00;
    PWM01CON = LED_CON_ON;
    PWM02CON = LED_CON_ON;
    PWM03CON = LED_CON_ON;
    PWM04CON = LED_CON_ON;
    PWM05CON = LED_CON_ON;

    PWM10CON = LED_CON_GROUP;
    PWM11CON = LED_CON_ON;
    PWM12CON = LED_CON_ON;
    PWM13CON = LED_CON_ON;
    PWM14CON = LED_CON_ON;
    PWM15CON = LED_CON_ON;

    PWM20CON = LED_CON_GROUP;
    PWM21CON = LED_CON_ON;
    PWM22CON = LED_CON_ON;
    PWM23CON = LED_CON_ON;
    PWM24CON = LED_CON_ON;
    PWM25CON = LED_CON_ON;
}

// Columns 0-18 are the key columns; any other number than 0-20 selects none.
static void leds_col_select(uint8_t col)
{
    switch (col) {
        case 19:
            GPIO_LOW(0, SPARE_C19_P0_6);
            break;
        case 20:
            GPIO_LOW(0, SPARE_C20_P0_7);
            break;
        default:
            user_matrix_col_select(col);
            break;
    }
}

void leds_init(void)
{
    leds_off();

    PWM0PERDH = (uint8_t)(LED_PERIOD >> 8);
    PWM0PERDL = (uint8_t)LED_PERIOD;
    PWM1PERDH = (uint8_t)(LED_PERIOD >> 8);
    PWM1PERDL = (uint8_t)LED_PERIOD;
    PWM2PERDH = (uint8_t)(LED_PERIOD >> 8);
    PWM2PERDL = (uint8_t)LED_PERIOD;

    LED_CHANNELS(LED_DUTY_INIT)
}

// All columns high first, then the PWM off: the order of the stock firmware.
void leds_off(void)
{
    user_matrix_cols_deselect_all();
    leds_pwm_off();
}

// Lights the LED of (col, row, color), or with LED_ROW_ALL the six LEDs of that
// colour in the column, until leds_off(). A row or colour out of range lights
// nothing. Only for the tick interrupt.
void leds_show(uint8_t col, uint8_t row, uint8_t color)
{
    const uint8_t all_rows = row == LED_ROW_ALL;

    leds_off();
    leds_col_select(col);
    LED_CHANNELS(LED_DUTY_SET)
    leds_pwm_on();
}

#include "k656_walk_leds.h"
#include "kbdef.h"
#include "gpio.h"
#include "k656_pwm.h"
#include "user_matrix.h"
#include <stdint.h>

// LED drive. An LED is on while its column is low AND its PWM pin is high.
// Nothing but the PWM duty limits the LED current, so the rules below are the
// protection of the LEDs, also if the CPU hangs at any instruction:
//
//   - While a PWM runs, the pulse of every channel is WALK_PULSE counts or none,
//     and at most one column is low. A hang leaves an LED on for at most
//     WALK_PULSE / WALK_PERIOD = 2.8 % of the time (stock: 2.9 % at full level).
//   - Duties are written only while the PWM is off.
//   - Each PWM start begins a new pulse, so walk_leds_show() must not run twice
//     within one period (180 us). The key scan between two LED slots takes
//     longer than that (smk/tick.c).
//
// Clock, period, pulse starts and control bytes are the ones of the stock
// firmware (k656_pwm.h).

#define WALK_PERIOD 1080 // PWM counts of 1/6 us: 180 us
#define WALK_PULSE  30
#define WALK_START  0x26 // DUTY1 of the first channel (K656_PWM_START)

_Static_assert(WALK_PULSE * 1000UL / WALK_PERIOD <= 28, "LED pulse longer than 2.8 % of the period");
_Static_assert(WALK_START + 17 + WALK_PULSE <= 255, "duty high bytes must be 0");

// Dark = an empty pulse, DUTY2 = DUTY1. Never DUTY2 = 0: the pin would be high
// up to DUTY1.
#define LED_DUTY_INIT(pwm, start)           \
    SET_PWM_DUTY_1(pwm, (uint16_t)(start)); \
    SET_PWM_DUTY_2(pwm, (uint16_t)(start));
#define LED_ROW_INIT(r, pr, pg, pb)                     \
    LED_DUTY_INIT(pr, K656_PWM_START(WALK_START, r, 0)) \
    LED_DUTY_INIT(pg, K656_PWM_START(WALK_START, r, 1)) \
    LED_DUTY_INIT(pb, K656_PWM_START(WALK_START, r, 2))

#define LED_DUTY_SET(pwm, r, c, start) \
    pwm##DUTY2H = 0;                   \
    pwm##DUTY2L = (color == (c) && (all_rows || row == (r))) ? (uint8_t)((start) + WALK_PULSE) : (uint8_t)(start);
#define LED_ROW_SET(r, pr, pg, pb)                           \
    LED_DUTY_SET(pr, r, 0, K656_PWM_START(WALK_START, r, 0)) \
    LED_DUTY_SET(pg, r, 1, K656_PWM_START(WALK_START, r, 1)) \
    LED_DUTY_SET(pb, r, 2, K656_PWM_START(WALK_START, r, 2))

// Each group's counter starts before its other pins switch to PWM, so no pin
// is a PWM output while its counter stands still. The interrupt flag of PWM00 is
// as stock; the interrupt itself stays off (IEN1).
static void walk_leds_pwm_on(void)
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
static void walk_leds_col_select(uint8_t col)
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

void walk_leds_init(void)
{
    walk_leds_off();

    K656_PWM_PERIOD_SET(WALK_PERIOD);
    K656_PWM_ROWS(LED_ROW_INIT)
}

// All columns high first, then the PWM off: the order of the stock firmware.
void walk_leds_off(void)
{
    user_matrix_cols_deselect_all();
    k656_pwm_all_off(LED_CON_OFF);
}

// Lights the LED of (col, row, color), or with WALK_ROW_ALL the six LEDs of that
// colour in the column, until walk_leds_off(). A row or colour out of range lights
// nothing. Only for the tick interrupt.
void walk_leds_show(uint8_t col, uint8_t row, uint8_t color)
{
    const uint8_t all_rows = row == WALK_ROW_ALL;

    walk_leds_off();
    walk_leds_col_select(col);
    K656_PWM_ROWS(LED_ROW_SET)
    walk_leds_pwm_on();
}

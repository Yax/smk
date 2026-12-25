#include "indicators.h"
#include "k656_leds.h"
#include "kbdef.h"
#include "gpio.h"
#include "pwm.h"
#include "user_matrix.h"
#include <stdint.h>
#include <stdbool.h>

// LED multiplex of the `default` image: the key backlight in one colour and
// the seven indicators. Logic of the indicators: k656_leds.c.
//
// An LED is on while its column is low AND its PWM pin is high. Nothing but
// the PWM duty limits the current, so these rules protect the LEDs:
//
//   - A column is low with the PWM running only between an LED slot of the
//     tick interrupt (smk/tick.c) and the next tick. Every tick, LED slot or
//     key scan, first sets all columns high and the PWM off (leds_off()).
//   - One column per slot, one pulse per slot: the slot restarts Timer 2 just
//     after the PWM start, so the next tick comes LED_SLOT_TICKS later
//     (180 us), after the longest pulse (DUTY1 + 1024 counts = 179.8 us).
//   - The pulse is stock's (DUTY1 of stock, DUTY2 = DUTY1 + value, value at
//     most 1020 for keys and 1024 for indicators, as stock at its full level).
//     The period is LED_PERIOD = 2047 counts, longer than stock's 1080: the
//     next pulse would start 347 us after the PWM start, not 186 us, so a late
//     tick (another interrupt, a short critical section) does not give a
//     second pulse, and a CPU that hangs in a slot leaves at most
//     1024 / 2047 = 50 % on that column (stock: 94.8 %) until the watchdog.
//   - Every place that holds the tick off (radio frames in k656_link.c, the
//     ISP entry in usb.c) calls indicators_pwm_disable() right after
//     tick_pause(): the LEDs are dark for that time.
//   - The key scan calls indicators_pwm_disable() first (smk/matrix.c), so a
//     scan never lights an LED; indicators_pwm_enable() starts nothing.
//   - Duties are written only while the PWM is off.

#define LED_PERIOD 2047 // PWM counts of 1/6 us: 341 us. PERDH = 7: bits 0-2 only, as stock's 4
#define KEY_MAX    1020 // stock: colour byte 255 x level 4
#define IND_VALUE  1024 // stock: indicators 0x0400

// Timer 2 counts 1/2 us (smk systick: 801 counts = 400 us).
#define LED_SLOT_TICKS 360 // 180 us from the PWM start to the next tick
#define LED_SLOT_RELOAD (uint16_t)(65536UL - LED_SLOT_TICKS)

#define LED_SLOTS 19 // columns 0-18; columns 19 and 20 have no LED (NOTES 11)

_Static_assert(0x37 + IND_VALUE < LED_PERIOD, "pulse longer than the period");
// In PWM counts (1/6 us; a Timer 2 count is 3 of them): the slot lasts at
// least to the end of the longest pulse, and the next pulse starts more than
// 100 us (600 counts) after the slot end.
_Static_assert(0x37 + IND_VALUE <= LED_SLOT_TICKS * 3UL, "the slot ends before the longest pulse");
_Static_assert(LED_SLOT_TICKS * 3UL + 600 < LED_PERIOD + 0x26, "next pulse too close to the slot end");

// Channel -> row, colour, DUTY1 (stock 0x7524): X(channel, row, colour, start).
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

#define LED_DUTY_INIT(pwm, r, c, start)     \
    SET_PWM_DUTY_1(pwm, (uint16_t)(start)); \
    SET_PWM_DUTY_2(pwm, (uint16_t)(start));

// High byte first (datasheet).
#define LED_DUTY_SET(pwm, r, c, start)                          \
    duty         = (uint16_t)((start) + slot_val[(r) * 3 + (c)]); \
    pwm##DUTY2H = (uint8_t)(duty >> 8);                          \
    pwm##DUTY2L = (uint8_t)duty;

// As leds.c (stock 0xC4E1 / 0xC6B5): MOD = 0 always when SS is set.
#define LED_CON_GROUP (uint8_t)(PWM_MODE_ENABLE | PWM_SS | PWM_CLK_DIV_4)
#define LED_CON_PWM00 (uint8_t)(LED_CON_GROUP | PWM_INT_ENABLE)
#define LED_CON_ON    (uint8_t)(PWM_SS)
#define LED_CON_OFF   (uint8_t)(PWM_MOD | PWM_CLK_DIV_4) // pin = GPIO, latch 0

// Key LEDs per column, bit n = row n (NOTES 11; indicators not included).
static const uint8_t __code key_rows[LED_SLOTS] = {
    0x3F, 0x3F, 0x3F, 0x1F, 0x1F, 0x3F, 0x1F, 0x1F, 0x3F, 0x3F, // c0-c9
    0x3F, 0x0F, 0x07, 0x3F, 0x31, 0x3F, 0x3F, 0x3F, 0x17,       // c10-c18
};

// Written by the main loop (k656_leds.c) with the interrupts off; read by the
// slots. Key values R, G, B; indicator bits 0 R, 1 G, 2 B per position.
volatile __xdata uint16_t k656_key_val[3];
volatile uint8_t          k656_ind_c4r5;
volatile uint8_t          k656_ind_c14r2;
volatile uint8_t          k656_ind_c14r3;

static uint8_t          slot_col;
static __xdata uint16_t slot_val[18]; // row x 3 + colour

static void pwm_off(void)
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

// Each group's counter starts before its other pins switch to PWM.
static void pwm_on(void)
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

// All columns high first, then the PWM off: the order of the stock firmware.
static void leds_off(void)
{
    user_matrix_cols_deselect_all();
    pwm_off();
}

static void ind_set(uint8_t row, uint8_t bits)
{
    __xdata uint16_t *v = &slot_val[row * 3];
    v[0]                = (bits & 1) ? IND_VALUE : 0;
    v[1]                = (bits & 2) ? IND_VALUE : 0;
    v[2]                = (bits & 4) ? IND_VALUE : 0;
}

// The 18 values of column `col`.
static void slot_fill(uint8_t col)
{
    uint16_t key[3];

    for (uint8_t c = 0; c < 3; c++) {
        key[c] = k656_key_val[c];
        if (key[c] > KEY_MAX) {
            key[c] = 0;
        }
    }

    uint8_t rows = key_rows[col];
    for (uint8_t r = 0; r < 6; r++) {
        __xdata uint16_t *v = &slot_val[r * 3];
        const bool        on = rows & 1;
        v[0]                 = on ? key[0] : 0;
        v[1]                 = on ? key[1] : 0;
        v[2]                 = on ? key[2] : 0;
        rows >>= 1;
    }

    if (col == 4) {
        ind_set(5, k656_ind_c4r5);
    } else if (col == 14) {
        ind_set(2, k656_ind_c14r2);
        ind_set(3, k656_ind_c14r3);
    }
}

static void slot_timer_restart(void)
{
    TR2    = 0;
    RCAP2H = (uint8_t)(LED_SLOT_RELOAD >> 8);
    RCAP2L = (uint8_t)LED_SLOT_RELOAD;
    TH2    = (uint8_t)(LED_SLOT_RELOAD >> 8);
    TL2    = (uint8_t)LED_SLOT_RELOAD;
    TR2    = 1;
}

void indicators_init()
{
    k656_key_val[0] = 0;
    k656_key_val[1] = 0;
    k656_key_val[2] = 0;
    k656_ind_c4r5   = 0;
    k656_ind_c14r2  = 0;
    k656_ind_c14r3  = 0;
    slot_col        = 0;

    leds_off();

    PWM0PERDH = (uint8_t)(LED_PERIOD >> 8);
    PWM0PERDL = (uint8_t)LED_PERIOD;
    PWM1PERDH = (uint8_t)(LED_PERIOD >> 8);
    PWM1PERDL = (uint8_t)LED_PERIOD;
    PWM2PERDH = (uint8_t)(LED_PERIOD >> 8);
    PWM2PERDL = (uint8_t)LED_PERIOD;

    LED_CHANNELS(LED_DUTY_INIT)

    k656_leds_init();
}

// One LED slot (tick interrupt): the next column for one PWM pulse.
bool indicators_update_step(keyboard_state_t *keyboard, uint8_t current_step)
{
    uint16_t duty;

    keyboard;
    current_step;

    leds_off();

    if (++slot_col >= LED_SLOTS) {
        slot_col = 0;
    }
    slot_fill(slot_col);
    LED_CHANNELS(LED_DUTY_SET)

    user_matrix_col_select(slot_col);
    pwm_on();
    slot_timer_restart();

    return slot_col == LED_SLOTS - 1;
}

void indicators_pwm_disable()
{
    leds_off();
}

void indicators_pwm_enable()
{
    // Nothing: the next LED slot starts the PWM.
}

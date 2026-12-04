#include "indicators.h"
#include "kbdef.h"
#include "pwm.h"
#include "keyboard.h"
#include "user_matrix.h"
#include <stdint.h>
#include <stdbool.h>

// LED walk test image: one LED position (row, colour, column) lit, nothing
// else, so the LED wiring can be checked on the board one position at a time.
//
// The multiplex runs like nuphy-air60's: indicators_update_step() is one LED
// subframe of the Timer2 tick (smk/tick.c), which takes turns with the key scan.
// matrix_scan_full() blanks the LEDs for the scan (indicators_pwm_disable(),
// then user_matrix_sinks_off()) and calls indicators_pwm_enable() after it.
// Each subframe: stop the PWM, clear every sink, load the column duties, raise
// exactly one sink, start the PWM again. So at most one sink is ever high.

// Walk rows: 0 = the extra LED row X (stock LED row 0), 1-5 = smk LED rows 0-4.
#define WALK_ROWS   6
#define WALK_COLORS 3
#define WALK_COLS   MATRIX_COLS

// 25 % of the PWM period (0x0100, user_init.c). With MOD = 0 and DUTY1 = 0 the
// column goes high at the start of each period and low after DUTY2 counts
// (SH68F90 datasheet 8.2, note 6); the LED is lit while its column is high.
#define WALK_DUTY (uint16_t)0x0040

uint8_t walk_row;   // 0 = row X, 1-5 = smk LED rows 0-4
uint8_t walk_color; // 0 R, 1 G, 2 B
uint8_t walk_col;   // 0-13
uint8_t walk_all;   // 0 = one LED, 1 = every LED of all rows in walk_color

static uint8_t led_row; // row lit in this subframe (walk_row, or the all-mode row)

void indicators_init()
{
    walk_row   = 0;
    walk_color = 0;
    walk_col   = 0;
    walk_all   = 0;
    led_row    = 0;
}

void indicators_start()
{
    led_row = 0;
}

// Space: column, then colour, then row; wraps from the last position to the first.
void walk_next(void)
{
    if (++walk_col < WALK_COLS) {
        return;
    }
    walk_col = 0;
    if (++walk_color < WALK_COLORS) {
        return;
    }
    walk_color = 0;
    if (++walk_row >= WALK_ROWS) {
        walk_row = 0;
    }
}

// Bsp: the reverse of walk_next(), wrapping from the first position to the last.
void walk_prev(void)
{
    if (walk_col) {
        walk_col--;
        return;
    }
    walk_col = WALK_COLS - 1;
    if (walk_color) {
        walk_color--;
        return;
    }
    walk_color = WALK_COLORS - 1;
    walk_row   = walk_row ? (uint8_t)(walk_row - 1) : (uint8_t)(WALK_ROWS - 1);
}

// 1/2/3: the whole matrix in R/G/B. The same key again goes back to one LED
// (in that colour); another colour key switches the colour.
void walk_toggle_all(uint8_t color)
{
    if (walk_all && walk_color == color) {
        walk_all = 0;
    } else {
        walk_all   = 1;
        walk_color = color;
    }
}

// Raises the one sink of (led_row, walk_color). Every sink must already be low.
void led_enable_sink(void)
{
    const uint8_t color = walk_color;

    switch (led_row) {
        case 0:
            if (color == 0)
                RGB_RXR = 1;
            else if (color == 1)
                RGB_RXG = 1;
            else
                RGB_RXB = 1;
            break;
        case 1:
            if (color == 0)
                RGB_R0R = 1;
            else if (color == 1)
                RGB_R0G = 1;
            else
                RGB_R0B = 1;
            break;
        case 2:
            if (color == 0)
                RGB_R1R = 1;
            else if (color == 1)
                RGB_R1G = 1;
            else
                RGB_R1B = 1;
            break;
        case 3:
            if (color == 0)
                RGB_R2R = 1;
            else if (color == 1)
                RGB_R2G = 1;
            else
                RGB_R2B = 1;
            break;
        case 4:
            if (color == 0)
                RGB_R3R = 1;
            else if (color == 1)
                RGB_R3G = 1;
            else
                RGB_R3B = 1;
            break;
        case 5:
            if (color == 0)
                RGB_R4R = 1;
            else if (color == 1)
                RGB_R4G = 1;
            else
                RGB_R4B = 1;
            break;
    }
}

#define COL_DUTY(n) SET_PWM_DUTY_2(LED_PWM_C##n, (all || col == (n)) ? WALK_DUTY : (uint16_t)0)

static void led_set_columns(void)
{
    const bool    all = walk_all;
    const uint8_t col = walk_col;

    COL_DUTY(0);
    COL_DUTY(1);
    COL_DUTY(2);
    COL_DUTY(3);
    COL_DUTY(4);
    COL_DUTY(5);
    COL_DUTY(6);
    COL_DUTY(7);
    COL_DUTY(8);
    COL_DUTY(9);
    COL_DUTY(10);
    COL_DUTY(11);
    COL_DUTY(12);
    COL_DUTY(13);
}

bool indicators_update_step(keyboard_state_t *keyboard, uint8_t current_step)
{
    keyboard;
    current_step;

    indicators_pwm_disable();
    user_matrix_sinks_off(); // the last subframe's sink goes off before the next one

    bool frame_wrapped = true;
    if (walk_all) {
        if (++led_row >= WALK_ROWS) {
            led_row = 0;
        } else {
            frame_wrapped = false;
        }
    } else {
        led_row = walk_row;
    }

    led_set_columns();
    led_enable_sink();
    indicators_pwm_enable();

    return frame_wrapped;
}

// PWM output only on the LED columns: PWM00-05, PWM11-15, PWM40-42. PWM10
// (P2.0) runs bank 1 without driving its pin; bank 2 stays off.
void indicators_pwm_enable()
{
    PWM00CON = (uint8_t)(PWM_MODE_ENABLE | PWM_SS | PWM_CLK_DIV_4);
    PWM01CON = PWM_SS;
    PWM02CON = PWM_SS;
    PWM03CON = PWM_SS;
    PWM04CON = PWM_SS;
    PWM05CON = PWM_SS;

    PWM10CON = (uint8_t)(PWM_MODE_ENABLE | PWM_CLK_DIV_4);
    PWM11CON = PWM_SS;
    PWM12CON = PWM_SS;
    PWM13CON = PWM_SS;
    PWM14CON = PWM_SS;
    PWM15CON = PWM_SS;

    PWM40CON = (uint8_t)(PWM_MODE_ENABLE | PWM_SS | PWM_CLK_DIV_4);
    PWM41CON = PWM_SS;
    PWM42CON = PWM_SS;
}

void indicators_pwm_disable()
{
    PWM00CON = PWM_CON_PARKED;
    PWM01CON = PWM_CON_PARKED;
    PWM02CON = PWM_CON_PARKED;
    PWM03CON = PWM_CON_PARKED;
    PWM04CON = PWM_CON_PARKED;
    PWM05CON = PWM_CON_PARKED;
    PWM10CON = PWM_CON_PARKED;
    PWM11CON = PWM_CON_PARKED;
    PWM12CON = PWM_CON_PARKED;
    PWM13CON = PWM_CON_PARKED;
    PWM14CON = PWM_CON_PARKED;
    PWM15CON = PWM_CON_PARKED;
    PWM40CON = PWM_CON_PARKED;
    PWM41CON = PWM_CON_PARKED;
    PWM42CON = PWM_CON_PARKED;
}

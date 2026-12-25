#include "indicators.h"
#include "k656_walk_leds.h"
#include <stdint.h>
#include <stdbool.h>

// LED walk test image: one LED position (column, row, colour) lit, nothing
// else, so the LED wiring can be learned on the board one position at a time.
//
// The Timer2 tick (smk/tick.c) runs one key scan and one LED slot in turn:
//   matrix_scan_full() -> indicators_pwm_disable(): the LEDs go off, then the scan
//   indicators_update_step(): one column on, and it stays on until the next scan
//
// indicators_pwm_enable(), which the scan calls at its end, must start nothing:
// the LED slot comes a few us later, and two PWM starts must be at least one
// period (180 us) apart, because each start begins a new pulse (k656_walk_leds.c).
// So this file does not define it: the default in src/user/ is empty.

// The main loop changes these (layout.c), the tick interrupt reads them: a
// change is made with the interrupts off, so a slot never sees half of it.
uint8_t walk_col;   // 0-20
uint8_t walk_row;   // 0-5
uint8_t walk_color; // 0 R, 1 G, 2 B
uint8_t walk_all;   // 0 = one LED, 1 = every LED in walk_color

static uint8_t all_col; // column of this slot while walk_all is set

void indicators_init()
{
    walk_col   = 0;
    walk_row   = 0;
    walk_color = 0;
    walk_all   = 0;
    all_col    = 0;

    walk_leds_init();
}

// Space: column, then colour, then row; wraps from the last position to the first.
void walk_next(void)
{
    __critical
    {
        if (++walk_col >= WALK_COLS) {
            walk_col = 0;
            if (++walk_color >= WALK_COLORS) {
                walk_color = 0;
                if (++walk_row >= WALK_ROWS) {
                    walk_row = 0;
                }
            }
        }
    }
}

// Backspace: the reverse of walk_next().
void walk_prev(void)
{
    __critical
    {
        if (walk_col) {
            walk_col--;
        } else {
            walk_col = WALK_COLS - 1;
            if (walk_color) {
                walk_color--;
            } else {
                walk_color = WALK_COLORS - 1;
                walk_row   = walk_row ? (uint8_t)(walk_row - 1) : (uint8_t)(WALK_ROWS - 1);
            }
        }
    }
}

// 1/2/3: every LED in R/G/B. The same key again goes back to one LED (in that
// colour); another colour key switches the colour.
void walk_toggle_all(uint8_t color)
{
    __critical
    {
        if (walk_all && walk_color == color) {
            walk_all = 0;
        } else {
            walk_all   = 1;
            walk_color = color;
        }
    }
}

// All-LEDs mode takes one column per slot, with the same pulse as one LED, so
// each LED is on 1/21 of the time of the walk LED: dim.
bool indicators_update_step(keyboard_state_t *keyboard, uint8_t current_step)
{
    keyboard;
    current_step;

    if (!walk_all) {
        walk_leds_show(walk_col, walk_row, walk_color);
        return true;
    }

    if (++all_col >= WALK_COLS) {
        all_col = 0;
    }
    walk_leds_show(all_col, WALK_ROW_ALL, walk_color);
    return all_col == WALK_COLS - 1;
}

void indicators_pwm_disable()
{
    walk_leds_off();
}

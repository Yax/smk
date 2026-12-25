#include "kbdef.h"
#include "k656_keymap.h"
#include "layout.h"
#include "user_layout.h"
#include "report.h"
#include <stdint.h>
#include <stdbool.h>

// LED walk test image (indicators.c), with the keymap of `minimal`:
//   Space      next LED position (column, then colour, then row; wraps)
//   Backspace  previous LED position (wraps)
//   Enter      type the position, then Enter: "c07r3G" = column 7, row 3, green
//   1/2/3      every LED in R/G/B; the same key again goes back to one LED
// These are the keys of the main block; the number pad types as usual, as does
// every other key. Nothing here writes the settings flash.

extern uint8_t walk_col;
extern uint8_t walk_row;
extern uint8_t walk_color;

void walk_next(void);
void walk_prev(void);
void walk_toggle_all(uint8_t color);

const uint16_t keymaps[][MATRIX_ROWS][MATRIX_COLS] = {
    [0] = K656_BASE_LAYER(KC_NO),
};

static void tap_key(uint8_t mods, uint8_t key)
{
    add_mods(mods);
    add_key(key);
    send_keyboard_report();
    del_key(key);
    del_mods(mods);
    send_keyboard_report();
}

static uint8_t digit_key(uint8_t d)
{
    return d ? (uint8_t)(KC_1 + d - 1) : (uint8_t)KC_0;
}

static void type_position(void)
{
    // The walk only changes in this (main-loop) context, so the copy is stable.
    const uint8_t col   = walk_col;
    const uint8_t row   = walk_row;
    const uint8_t color = walk_color;

    tap_key(0, KC_C);
    tap_key(0, digit_key((uint8_t)(col / 10)));
    tap_key(0, digit_key((uint8_t)(col % 10)));

    tap_key(0, KC_R);
    tap_key(0, digit_key(row));

    tap_key(MOD_BIT(KC_LSFT), color == 0 ? KC_R : (color == 1 ? KC_G : KC_B));

    tap_key(0, KC_ENT);
}

// The walk keys never reach the host themselves (press and release).
bool layout_process_record(uint16_t keycode, bool key_pressed)
{
    switch (keycode) {
        case KC_SPC:
            if (key_pressed) {
                walk_next();
            }
            return false;

        case KC_BSPC:
            if (key_pressed) {
                walk_prev();
            }
            return false;

        case KC_ENT:
            if (key_pressed) {
                type_position();
            }
            return false;

        case KC_1:
        case KC_2:
        case KC_3:
            if (key_pressed) {
                walk_toggle_all((uint8_t)(keycode - KC_1));
            }
            return false;

        default:
            return true;
    }
}

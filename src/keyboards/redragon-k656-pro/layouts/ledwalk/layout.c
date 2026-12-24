#include "kbdef.h"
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

// clang-format off

const uint16_t keymaps[][MATRIX_ROWS][MATRIX_COLS] = {
    [0] = LAYOUT_100_ANSI(
        KC_ESC,  KC_F1,   KC_F2,   KC_F3,   KC_F4,   KC_F5,   KC_F6,   KC_F7,   KC_F8,   KC_F9,   KC_F10,  KC_F11,  KC_F12,  KC_INS,  KC_DEL,  KC_HOME, KC_END,  KC_PGUP, KC_PGDN,
        KC_GRV,  KC_1,    KC_2,    KC_3,    KC_4,    KC_5,    KC_6,    KC_7,    KC_8,    KC_9,    KC_0,    KC_MINS, KC_EQL,  KC_BSPC,          KC_NUM,  KC_PSLS, KC_PAST, KC_PMNS,
        KC_TAB,  KC_Q,    KC_W,    KC_E,    KC_R,    KC_T,    KC_Y,    KC_U,    KC_I,    KC_O,    KC_P,    KC_LBRC, KC_RBRC, KC_BSLS,          KC_P7,   KC_P8,   KC_P9,   KC_PPLS,
        KC_CAPS, KC_A,    KC_S,    KC_D,    KC_F,    KC_G,    KC_H,    KC_J,    KC_K,    KC_L,    KC_SCLN, KC_QUOT,          KC_ENT,           KC_P4,   KC_P5,   KC_P6,
        KC_LSFT, KC_Z,    KC_X,    KC_C,    KC_V,    KC_B,    KC_N,    KC_M,    KC_COMM, KC_DOT,  KC_SLSH,                   KC_RSFT, KC_UP,   KC_P1,   KC_P2,   KC_P3,   KC_PENT,
        KC_LCTL, KC_LGUI, KC_LALT,                   KC_SPC,                    KC_RALT, KC_NO,   KC_RCTL,                   KC_LEFT, KC_DOWN, KC_RGHT, KC_P0,   KC_PDOT
    ),
};

// clang-format on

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

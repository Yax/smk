#include "kbdef.h"
#include "layout.h"
#include "user_layout.h"
#include "report.h"
#include <stdint.h>
#include <stdbool.h>

// LED walk test image (indicators.c). Plain ANSI base layer, no Fn layers:
//   Space  next LED position (column, then colour, then row; wraps)
//   Bsp    previous LED position (wraps)
//   Enter  type the position: "x0R00" for row X, "r3G07" for smk LED row 3,
//          then Enter (colour letter R/G/B, two-digit column)
//   1/2/3  whole matrix in R/G/B; the same key again goes back to one LED
// Every other key types as usual. Nothing here writes the settings flash.

extern uint8_t walk_row;
extern uint8_t walk_color;
extern uint8_t walk_col;

void walk_next(void);
void walk_prev(void);
void walk_toggle_all(uint8_t color);

// clang-format off

// 61-key ANSI, as layouts/default. Kcc_r = column cc, smk row r. Positions
// without a switch are KC_NO.
#define LAYOUT_61_ANSI( \
                   K00_0, K01_0, K02_0, K03_0, K04_0, K05_0, K06_0, K07_0, K08_0, K09_0, K10_0, K11_0, K12_0, K13_0, \
                   K00_1, K01_1, K02_1, K03_1, K04_1, K05_1, K06_1, K07_1, K08_1, K09_1, K10_1, K11_1, K12_1, K13_1, \
                   K00_2, K01_2, K02_2, K03_2, K04_2, K05_2, K06_2, K07_2, K08_2, K09_2, K10_2, K11_2,        K13_2, \
                   K00_3, K01_3, K02_3, K03_3, K04_3, K05_3, K06_3, K07_3, K08_3, K09_3, K10_3,               K13_3, \
                   K00_4, K01_4, K02_4,                      K05_4,               K08_4, K09_4,        K12_4, K13_4  \
                 ) { \
    { K00_0, K01_0, K02_0, K03_0, K04_0, K05_0, K06_0, K07_0, K08_0, K09_0, K10_0, K11_0, K12_0, K13_0 }, \
    { K00_1, K01_1, K02_1, K03_1, K04_1, K05_1, K06_1, K07_1, K08_1, K09_1, K10_1, K11_1, K12_1, K13_1 }, \
    { K00_2, K01_2, K02_2, K03_2, K04_2, K05_2, K06_2, K07_2, K08_2, K09_2, K10_2, K11_2, KC_NO, K13_2 }, \
    { K00_3, K01_3, K02_3, K03_3, K04_3, K05_3, K06_3, K07_3, K08_3, K09_3, K10_3, KC_NO, KC_NO, K13_3 }, \
    { K00_4, K01_4, K02_4, KC_NO, KC_NO, K05_4, KC_NO, KC_NO, K08_4, K09_4, KC_NO, KC_NO, K12_4, K13_4 }  \
}

const uint16_t keymaps[][MATRIX_ROWS][MATRIX_COLS] = {
    /* Keymap 0: the only layer. Fn1 and Fn2 do nothing in this image.
     * ,-----------------------------------------------------------.
     * |Esc|  1|  2|  3|  4|  5|  6|  7|  8|  9|  0|  -|  =| Bspc  |
     * |-----------------------------------------------------------|
     * |Tab  |  Q|  W|  E|  R|  T|  Y|  U|  I|  O|  P|  [|  ]|    \|
     * |-----------------------------------------------------------|
     * |Caps  |  A|  S|  D|  F|  G|  H|  J|  K|  L|  ;|  '| Return |
     * |-----------------------------------------------------------|
     * |Shift   |  Z|  X|  C|  V|  B|  N|  M|  ,|  .|  /|     Shift|
     * |-----------------------------------------------------------|
     * |Ctrl|Gui |Alt |         Space          |Alt |    |    |Ctrl|
     * `-----------------------------------------------------------'
     */
    [0] = LAYOUT_61_ANSI(
        KC_ESC,  KC_1,    KC_2,    KC_3,    KC_4,    KC_5,    KC_6,    KC_7,    KC_8,    KC_9,    KC_0,    KC_MINS, KC_EQL,  KC_BSPC,
        KC_TAB,  KC_Q,    KC_W,    KC_E,    KC_R,    KC_T,    KC_Y,    KC_U,    KC_I,    KC_O,    KC_P,    KC_LBRC, KC_RBRC, KC_BSLS,
        KC_CAPS, KC_A,    KC_S,    KC_D,    KC_F,    KC_G,    KC_H,    KC_J,    KC_K,    KC_L,    KC_SCLN, KC_QUOT,          KC_ENT,
        KC_LSFT, KC_Z,    KC_X,    KC_C,    KC_V,    KC_B,    KC_N,    KC_M,    KC_COMM, KC_DOT,  KC_SLSH,                   KC_RSFT,
        KC_LCTL, KC_LGUI, KC_LALT,                            KC_SPC,                    KC_RALT, KC_NO,            KC_NO,   KC_RCTL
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
    const uint8_t row   = walk_row;
    const uint8_t color = walk_color;
    const uint8_t col   = walk_col;

    if (row == 0) {
        tap_key(0, KC_X);
        tap_key(0, KC_0);
    } else {
        tap_key(0, KC_R);
        tap_key(0, digit_key((uint8_t)(row - 1)));
    }

    tap_key(MOD_BIT(KC_LSFT), color == 0 ? KC_R : (color == 1 ? KC_G : KC_B));

    tap_key(0, digit_key((uint8_t)(col / 10)));
    tap_key(0, digit_key((uint8_t)(col % 10)));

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

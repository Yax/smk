#include "kbdef.h"
#include "layout.h"
#include "user_layout.h"
#include "report.h"
#include <stdint.h>
#include <stdbool.h>

// K530_LED_KEYS: the Fn2 LED keys and their handlers (1, the default). The
// `minimal` layout includes this file with it set to 0: the same keymap and
// layer logic, with KC_NO at the LED key positions and no call into the RGB
// matrix (indicators.c), so nothing can mark the settings dirty or write flash.
#ifndef K530_LED_KEYS
#    define K530_LED_KEYS 1
#endif

#if K530_LED_KEYS
#    define LED_KEY(kc) kc
#else
#    define LED_KEY(kc) KC_NO
#endif

// K530_WIRELESS (layout `default` only, meson.build): the wireless transport
// (wireless.c) and its pairing key. Without it the key is KC_NO.
#ifdef K530_WIRELESS
#    include "k530_wireless.h"
#    define WL_KEY(kc) kc
#else
#    define WL_KEY(kc) KC_NO
#endif

// clang-format off

// 61-key ANSI. Kcc_r = column cc, smk row r. Positions without a switch are KC_NO.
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

// Layers, bottom to top. _FN2 is on top so that its LED keys on the number
// row stay reachable while _FROW is on. _FNUM is on while _FROW and _FN1 both
// are (layout_layer_state_set() below).
#define _BL   0 // base
#define _FROW 1 // toggled with Fn2 + F: the number row sends F1-F12
#define _FN1  2 // Fn1 held
#define _FNUM 3 // _FROW + _FN1: the number row sends the digits again
#define _FN2  4 // Fn2 held

#define FN1 MO(_FN1)

const uint16_t keymaps[][MATRIX_ROWS][MATRIX_COLS] = {
    /* Keymap _BL: (Base Layer) Default Layer
     * ,-----------------------------------------------------------.
     * |Esc|  1|  2|  3|  4|  5|  6|  7|  8|  9|  0|  -|  =| Bspc  |
     * |-----------------------------------------------------------|
     * |Tab  |  Q|  W|  E|  R|  T|  Y|  U|  I|  O|  P|  [|  ]|    \|
     * |-----------------------------------------------------------|
     * |Caps  |  A|  S|  D|  F|  G|  H|  J|  K|  L|  ;|  '| Return |
     * |-----------------------------------------------------------|
     * |Shift   |  Z|  X|  C|  V|  B|  N|  M|  ,|  .|  /|     Shift|
     * |-----------------------------------------------------------|
     * |Ctrl|Gui |Alt |         Space          |Alt |Fn1 |Fn2 |Ctrl|
     * `-----------------------------------------------------------'
     * Fn2 = Menu when tapped alone.
     */
    [_BL] = LAYOUT_61_ANSI(
        KC_ESC,  KC_1,    KC_2,    KC_3,    KC_4,    KC_5,    KC_6,    KC_7,    KC_8,    KC_9,    KC_0,    KC_MINS, KC_EQL,  KC_BSPC,
        KC_TAB,  KC_Q,    KC_W,    KC_E,    KC_R,    KC_T,    KC_Y,    KC_U,    KC_I,    KC_O,    KC_P,    KC_LBRC, KC_RBRC, KC_BSLS,
        KC_CAPS, KC_A,    KC_S,    KC_D,    KC_F,    KC_G,    KC_H,    KC_J,    KC_K,    KC_L,    KC_SCLN, KC_QUOT,          KC_ENT,
        KC_LSFT, KC_Z,    KC_X,    KC_C,    KC_V,    KC_B,    KC_N,    KC_M,    KC_COMM, KC_DOT,  KC_SLSH,                   KC_RSFT,
        KC_LCTL, KC_LGUI, KC_LALT,                            KC_SPC,                    KC_RALT, FN1,              FN2_MNU, KC_RCTL
    ),

    /* Keymap _FROW: toggled with Fn2 + F (RAM only: off after power-on)
     * ,-----------------------------------------------------------.
     * |   | F1| F2| F3| F4| F5| F6| F7| F8| F9|F10|F11|F12|       |
     * `-----------------------------------------------------------'
     * Every other key is transparent.
     */
    [_FROW] = LAYOUT_61_ANSI(
        _______, KC_F1,   KC_F2,   KC_F3,   KC_F4,   KC_F5,   KC_F6,   KC_F7,   KC_F8,   KC_F9,   KC_F10,  KC_F11,  KC_F12,  _______,
        _______, _______, _______, _______, _______, _______, _______, _______, _______, _______, _______, _______, _______, _______,
        _______, _______, _______, _______, _______, _______, _______, _______, _______, _______, _______, _______,          _______,
        _______, _______, _______, _______, _______, _______, _______, _______, _______, _______, _______,                   _______,
        _______, _______, _______,                            _______,                   _______, _______,          _______, _______
    ),

    /* Keymap _FN1: hold Fn1 (stock F-keys / navigation layer)
     * ,-----------------------------------------------------------.
     * |  `| F1| F2| F3| F4| F5| F6| F7| F8| F9|F10|F11|F12|       |
     * |-----------------------------------------------------------|
     * |     |   | Up|   |   |   |   |   |   |   |PSc|Hom|End|     |
     * |-----------------------------------------------------------|
     * |      |Lft|Dwn|Rgt|   |   |   |   |   |   |PgU|PgD|        |
     * |-----------------------------------------------------------|
     * |        |   |   |   |   |   |   |   |   |Ins|Del|          |
     * |-----------------------------------------------------------|
     * |    |    |    |                        |    |    |    |    |
     * `-----------------------------------------------------------'
     * Unmapped keys send nothing (stock); only the modifiers pass through.
     */
    [_FN1] = LAYOUT_61_ANSI(
        KC_GRV,  KC_F1,   KC_F2,   KC_F3,   KC_F4,   KC_F5,   KC_F6,   KC_F7,   KC_F8,   KC_F9,   KC_F10,  KC_F11,  KC_F12,  KC_NO,
        KC_NO,   KC_NO,   KC_UP,   KC_NO,   KC_NO,   KC_NO,   KC_NO,   KC_NO,   KC_NO,   KC_NO,   KC_PSCR, KC_HOME, KC_END,  KC_NO,
        KC_NO,   KC_LEFT, KC_DOWN, KC_RGHT, KC_NO,   KC_NO,   KC_NO,   KC_NO,   KC_NO,   KC_NO,   KC_PGUP, KC_PGDN,          KC_NO,
        _______, KC_NO,   KC_NO,   KC_NO,   KC_NO,   KC_NO,   KC_NO,   KC_NO,   KC_NO,   KC_INS,  KC_DEL,                    _______,
        _______, _______, _______,                            KC_NO,                     _______, _______,          KC_NO,   _______
    ),

    /* Keymap _FNUM: _FROW and _FN1 both on (tri-layer): Fn1 + number row
     * sends the digits while the F row is swapped.
     * ,-----------------------------------------------------------.
     * |   |  1|  2|  3|  4|  5|  6|  7|  8|  9|  0|  -|  =|       |
     * `-----------------------------------------------------------'
     * Every other key is transparent (the _FN1 key below it).
     */
    [_FNUM] = LAYOUT_61_ANSI(
        _______, KC_1,    KC_2,    KC_3,    KC_4,    KC_5,    KC_6,    KC_7,    KC_8,    KC_9,    KC_0,    KC_MINS, KC_EQL,  _______,
        _______, _______, _______, _______, _______, _______, _______, _______, _______, _______, _______, _______, _______, _______,
        _______, _______, _______, _______, _______, _______, _______, _______, _______, _______, _______, _______,          _______,
        _______, _______, _______, _______, _______, _______, _______, _______, _______, _______, _______,                   _______,
        _______, _______, _______,                            _______,                   _______, _______,          _______, _______
    ),

    /* Keymap _FN2: hold Fn2 (stock LED layer)
     * ,-----------------------------------------------------------.
     * |Pai|   |   |   |   |   |   |   |FX-|FX+|Tog|Br-|Br+|       |
     * |-----------------------------------------------------------|
     * |     |   |   |   |   |   |   |   |   |   |   |Sp-|Sp+|     |
     * |-----------------------------------------------------------|
     * |      |   |   |   |FRw|   |   |   |   |   |   |   |        |
     * |-----------------------------------------------------------|
     * |        |   |   |   |   |   |   |   |   |   |   |          |
     * |-----------------------------------------------------------|
     * |    |    |    |                        |    |    |    |    |
     * `-----------------------------------------------------------'
     * FRw = toggle _FROW (F-row swap; in `minimal` too).
     * Pai = wireless pairing for the K1 link (wireless only; KC_NO in `minimal`).
     * FX+/FX- = next/previous effect, Tog = LEDs off/on, Br = brightness,
     * Sp = animation speed. Unmapped keys send nothing; the modifiers pass.
     * With K530_LED_KEYS 0 (layout `minimal`) the LED keys are KC_NO too.
     */
    [_FN2] = LAYOUT_61_ANSI(
        WL_KEY(RF_PAIR), KC_NO,   KC_NO,   KC_NO,   KC_NO,   KC_NO,   KC_NO,   KC_NO,   LED_KEY(FX_PREV), LED_KEY(FX_NEXT), LED_KEY(LED_TOG), LED_KEY(BRI_DN), LED_KEY(BRI_UP), KC_NO,
        KC_NO,   KC_NO,   KC_NO,   KC_NO,   KC_NO,   KC_NO,   KC_NO,   KC_NO,   KC_NO,   KC_NO,   KC_NO,   LED_KEY(SPD_DN),  LED_KEY(SPD_UP),  KC_NO,
        KC_NO,   KC_NO,   KC_NO,   KC_NO,   TG(_FROW), KC_NO,  KC_NO,  KC_NO,   KC_NO,   KC_NO,   KC_NO,   KC_NO,            KC_NO,
        _______, KC_NO,   KC_NO,   KC_NO,   KC_NO,   KC_NO,   KC_NO,   KC_NO,   KC_NO,   KC_NO,   KC_NO,                     _______,
        _______, _______, _______,                            KC_NO,                     _______, _______,          _______, _______
    ),
};

// clang-format on

#if K530_LED_KEYS
// Layer indication (indicators.c): R, G, B of each layer of keymaps[], shown
// while the layer is on in layer_state. {0, 0, 0} = the layer shows nothing.
// The colour is scaled by the LED brightness, but never below
// LAYER_LED_MIN_BRIGHTNESS (indicators.c), so it stays visible at brightness 0.
const uint8_t layer_led_color[][3] = {
    [_BL]   = {0, 0, 0},
    [_FROW] = {255, 80, 0},  // orange
    [_FN1]  = {0, 200, 255}, // cyan
    [_FNUM] = {0, 255, 0},   // green
    [_FN2]  = {255, 0, 200}, // magenta
};
_Static_assert(sizeof(layer_led_color) / sizeof(layer_led_color[0]) == sizeof(keymaps) / sizeof(keymaps[0]),
               "layer_led_color needs one entry per layer of keymaps");
_Static_assert(sizeof(keymaps) / sizeof(keymaps[0]) <= MAX_LAYER, "at most MAX_LAYER layers");

const uint8_t layer_led_layers = sizeof(keymaps) / sizeof(keymaps[0]);
#endif

// _FNUM follows _FROW + _FN1 (replaces the no-op default of user.lib).
uint8_t layout_layer_state_set(uint8_t state)
{
    return update_tri_layer_state(state, _FROW, _FN1, _FNUM);
}

// Fn2 (stock "Menu/Fn2"): layer _FN2 is on while the key is held. On release,
// Menu is tapped only if no other key was pressed during the hold (no timing);
// an Fn1 press counts as "used" too. The release finds FN2_MNU through the
// per-key layer table (the layer of the press), whatever layers are on then.
// Pressed while Fn1 is held it is KC_NO and does nothing.
static bool fn2_held;
static bool fn2_used;

#if K530_LED_KEYS
// RGB matrix (indicators.c). Each one marks the settings dirty: an LED key press
// is the only thing that writes the settings sector.
extern void indicators_next_effect();
extern void indicators_prev_effect();
extern void indicators_toggle();
extern void indicators_brightness_up();
extern void indicators_brightness_down();
extern void indicators_speed_up();
extern void indicators_speed_down();
#endif

// The LED keys act on press. They are handled here, not in kb_process_record():
// the core calls that first, so a key eaten there would never reach the Fn2
// "used" check below and the Fn2 release would still send Menu.

bool layout_process_record(uint16_t keycode, bool key_pressed)
{
    if (keycode != FN2_MNU && key_pressed && fn2_held) {
        fn2_used = true;
    }

    switch (keycode) {
        case FN2_MNU:
            if (key_pressed) {
                fn2_held = true;
                fn2_used = false;
                layer_on(_FN2);
            } else if (fn2_held) {
                fn2_held = false;
                layer_off(_FN2);
                if (!fn2_used) {
                    add_key(KC_APP);
                    send_keyboard_report();
                    del_key(KC_APP);
                    send_keyboard_report();
                }
            }
            return false;

#ifdef K530_WIRELESS
        case RF_PAIR:
            if (key_pressed) {
                k530_wireless_pair();
            }
            return false;
#endif

#if K530_LED_KEYS
        case FX_NEXT:
            if (key_pressed) {
                indicators_next_effect();
            }
            return false;
        case FX_PREV:
            if (key_pressed) {
                indicators_prev_effect();
            }
            return false;
        case LED_TOG:
            if (key_pressed) {
                indicators_toggle();
            }
            return false;
        case BRI_UP:
            if (key_pressed) {
                indicators_brightness_up();
            }
            return false;
        case BRI_DN:
            if (key_pressed) {
                indicators_brightness_down();
            }
            return false;
        case SPD_UP:
            if (key_pressed) {
                indicators_speed_up();
            }
            return false;
        case SPD_DN:
            if (key_pressed) {
                indicators_speed_down();
            }
            return false;
#endif

        default:
            return true;
    }
}

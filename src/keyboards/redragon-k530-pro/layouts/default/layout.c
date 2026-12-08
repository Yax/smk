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
#    include "dump.h"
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
#define FN2 MO(_FN2)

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
     * Fn2 = Menu when tapped alone (`default` only; fn2_tap_event() below).
     */
    [_BL] = LAYOUT_61_ANSI(
        KC_ESC,  KC_1,    KC_2,    KC_3,    KC_4,    KC_5,    KC_6,    KC_7,    KC_8,    KC_9,    KC_0,    KC_MINS, KC_EQL,  KC_BSPC,
        KC_TAB,  KC_Q,    KC_W,    KC_E,    KC_R,    KC_T,    KC_Y,    KC_U,    KC_I,    KC_O,    KC_P,    KC_LBRC, KC_RBRC, KC_BSLS,
        KC_CAPS, KC_A,    KC_S,    KC_D,    KC_F,    KC_G,    KC_H,    KC_J,    KC_K,    KC_L,    KC_SCLN, KC_QUOT,          KC_ENT,
        KC_LSFT, KC_Z,    KC_X,    KC_C,    KC_V,    KC_B,    KC_N,    KC_M,    KC_COMM, KC_DOT,  KC_SLSH,                   KC_RSFT,
        KC_LCTL, KC_LGUI, KC_LALT,                            KC_SPC,                    KC_RALT, FN1,              FN2,     KC_RCTL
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
     * |     |   |   |   |   |   |   |   |   |Ply|Sp-|Sp+|     |
     * |-----------------------------------------------------------|
     * |      |   |   |Dmp|FRw|   |   |   |   |   |Hu-|Hu+|        |
     * |-----------------------------------------------------------|
     * |        |   |   |   |   |Bat|   |Mut|Vo-|Vo+|   |          |
     * |-----------------------------------------------------------|
     * |    |    |    |                        |    |    |    |    |
     * `-----------------------------------------------------------'
     * FRw = toggle _FROW (F-row swap; in `minimal` too).
     * Dmp = type the keyboard's state as text (dump.c; `default` only).
     * Bat = battery level on the number row for about 3 s (indicators.c).
     * Pai = wireless pairing for the K1 link (wireless only; KC_NO in `minimal`).
     * FX+/FX- = next/previous effect, Tog = LEDs off/on, Br = brightness,
     * Sp = animation speed, Hu = colour of the Solid effect (16 hues + white,
     * wrapping). Ply = play/pause, Mut = mute, Vo-/Vo+ = volume (consumer
     * usages, USB and wireless). Unmapped keys send nothing; the modifiers pass.
     * With K530_LED_KEYS 0 (layout `minimal`) the LED keys are KC_NO too.
     */
    [_FN2] = LAYOUT_61_ANSI(
        WL_KEY(RF_PAIR), KC_NO,   KC_NO,   KC_NO,   KC_NO,   KC_NO,   KC_NO,   KC_NO,   LED_KEY(FX_PREV), LED_KEY(FX_NEXT), LED_KEY(LED_TOG), LED_KEY(BRI_DN), LED_KEY(BRI_UP), KC_NO,
        KC_NO,   KC_NO,   KC_NO,   KC_NO,   KC_NO,   KC_NO,   KC_NO,   KC_NO,   KC_NO,   KC_NO,   KC_MPLY, LED_KEY(SPD_DN),  LED_KEY(SPD_UP),  KC_NO,
        KC_NO,   KC_NO,   KC_NO,   WL_KEY(ST_DUMP), TG(_FROW), KC_NO,  KC_NO,  KC_NO,   KC_NO,   KC_NO,   LED_KEY(HUE_DN),  LED_KEY(HUE_UP),  KC_NO,
        _______, KC_NO,   KC_NO,   KC_NO,   KC_NO,   LED_KEY(BAT_LVL), KC_NO, KC_MUTE, KC_VOLD, KC_VOLU, KC_NO,                   _______,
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

// Keys with their own colour on a shown layer (indicators.c): the keycode, then
// R, G, B in place of the layer colour, scaled the same way.
const uint16_t key_led_keycode[] = {KC_MUTE, KC_VOLD, KC_VOLU, KC_MPLY};
const uint8_t  key_led_color[][3] = {
    {255, 0, 0}, // Mute: red
    {0, 255, 0}, // Vol-: green
    {0, 255, 0}, // Vol+: green
    {0, 0, 255}, // Play/pause: blue
};
_Static_assert(sizeof(key_led_keycode) / sizeof(key_led_keycode[0]) == sizeof(key_led_color) / sizeof(key_led_color[0]),
               "key_led_color needs one entry per key_led_keycode");
const uint8_t key_led_count = sizeof(key_led_keycode) / sizeof(key_led_keycode[0]);
#endif

// _FNUM follows _FROW + _FN1 (replaces the no-op default of user.lib).
uint8_t layout_layer_state_set(uint8_t state)
{
    return update_tri_layer_state(state, _FROW, _FN1, _FNUM);
}

#if K530_LED_KEYS
// RGB matrix (indicators.c). Each one but indicators_battery_show() marks the
// settings dirty: an LED key press is the only thing that writes the settings
// sector.
extern void indicators_next_effect();
extern void indicators_prev_effect();
extern void indicators_toggle();
extern void indicators_brightness_up();
extern void indicators_brightness_down();
extern void indicators_speed_up();
extern void indicators_speed_down();
extern void indicators_hue_up();
extern void indicators_hue_down();
extern void indicators_battery_show();
#endif

#ifdef K530_WIRELESS
// Fn2 tap = Menu (`default` only: the time base is k530_scan_count). Fn2 is
// MO(_FN2) and the core switches the layer as before. A release sends Menu
// (press and release reports) if no key was pressed since the Fn2 press and
// the hold was shorter than FN2_TAP_MS. Pressed under Fn1 the position is
// KC_NO: no tap.
#    define FN2_TAP_MS    200
#    define FN2_TAP_SCANS (FN2_TAP_MS * 1000UL / MATRIX_SCAN_PERIOD_US)
_Static_assert(FN2_TAP_SCANS <= 240, "FN2_TAP_SCANS must stay well inside the 8-bit scan count");

static bool    fn2_tap;  // Fn2 is down and its release still sends Menu
static uint8_t fn2_mark; // k530_scan_count at the Fn2 press

// Main loop (kb_update()): the tap term ends. The scan count is a byte, so
// this must run before it wraps: the main loop passes many times in the
// scans left after FN2_TAP_SCANS.
void k530_fn2_task(void)
{
    if (fn2_tap && (uint8_t)(k530_scan_count - fn2_mark) >= FN2_TAP_SCANS) {
        fn2_tap = false;
    }
}

static void fn2_tap_event(uint16_t keycode, bool key_pressed)
{
    if (key_pressed) {
        fn2_tap  = (keycode == FN2); // any other press: Fn2 is used as a layer key
        fn2_mark = k530_scan_count;
    } else if (keycode == FN2 && fn2_tap) {
        fn2_tap = false;
        add_key(KC_APP);
        send_keyboard_report();
        del_key(KC_APP);
        send_keyboard_report();
    }
}
#endif

// The press-only keys (pairing, LED keys) act on press and send no keycode.
// Their release goes on to the core, which sends nothing for a custom keycode.
bool layout_process_record(uint16_t keycode, bool key_pressed)
{
#ifdef K530_WIRELESS
    if (k530_dump_key(key_pressed)) {
        return false; // the key press that stops a dump does nothing else
    }
    fn2_tap_event(keycode, key_pressed);
#endif

    if (!key_pressed) {
        return true;
    }

    switch (keycode) {
#ifdef K530_WIRELESS
        case RF_PAIR:
            k530_wireless_pair();
            return false;
        case ST_DUMP:
            k530_dump_start();
            return false;
#endif

#if K530_LED_KEYS
        case FX_NEXT:
            indicators_next_effect();
            return false;
        case FX_PREV:
            indicators_prev_effect();
            return false;
        case LED_TOG:
            indicators_toggle();
            return false;
        case BRI_UP:
            indicators_brightness_up();
            return false;
        case BRI_DN:
            indicators_brightness_down();
            return false;
        case SPD_UP:
            indicators_speed_up();
            return false;
        case SPD_DN:
            indicators_speed_down();
            return false;
        case HUE_UP:
            indicators_hue_up();
            return false;
        case HUE_DN:
            indicators_hue_down();
            return false;
        case BAT_LVL:
            indicators_battery_show();
            return false;
#endif

        default:
            return true;
    }
}

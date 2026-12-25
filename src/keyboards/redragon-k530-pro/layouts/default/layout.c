#include "kbdef.h"
#include "layout.h"
#include "user_layout.h"
#include "report.h"
#include "k530_wireless.h"
#include "bk3632_frame.h" // BK3632_LINK_*
#include "dump.h"
#include "battery.h"
#include "k530_backlight.h"
#include <stdint.h>
#include <stdbool.h>

enum {
    K530_LINK_24G = QK_KB_0, // use this link until K1 moves
    K530_LINK_BT1,
    K530_LINK_BT2,
    K530_PAIR, // BK3632 pairing for the active link
    // LED keys (k530_backlight.h).
    LED_FX_NEXT,
    LED_FX_PREV,
    LED_TOGGLE, // off / back on
    LED_BRI_UP,
    LED_BRI_DN,
    LED_SPD_UP,
    LED_SPD_DN,
    LED_HUE_UP,
    LED_HUE_DN,
    BAT_LVL, // battery level on the number row for about 3 s
    ST_DUMP, // type the keyboard's state as text (dump.c)
};

// clang-format off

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
     * Fn2 = Menu when tapped alone (fn2_tap_event() below).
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
     * |        |2.4|BT1|BT2|   |Bat|   |Mut|Vo-|Vo+|   |          |
     * |-----------------------------------------------------------|
     * |    |    |    |          Ply           |    |    |    |    |
     * `-----------------------------------------------------------'
     * FRw = toggle _FROW (F-row swap).
     * Dmp = type the keyboard's state as text (dump.c).
     * Bat = battery level on the number row for about 3 s (indicators.c).
     * Pai = wireless pairing for the active link (wireless only).
     * 2.4/BT1/BT2 = use this wireless link until the K1 switch moves (RAM
     * only: after a power loss K1 decides). Lit blue = active link, green = not.
     * FX+/FX- = next/previous effect, Tog = LEDs off/on, Br = brightness,
     * Sp = animation speed, Hu = colour of the Solid effect (16 hues + white,
     * wrapping). Ply = play/pause, Mut = mute, Vo-/Vo+ = volume (consumer
     * usages, USB and wireless). Unmapped keys send nothing; the modifiers pass.
     */
    [_FN2] = LAYOUT_61_ANSI(
        K530_PAIR, KC_NO, KC_NO,   KC_NO,   KC_NO,   KC_NO,   KC_NO,   KC_NO,   LED_FX_PREV, LED_FX_NEXT, LED_TOGGLE, LED_BRI_DN, LED_BRI_UP, KC_NO,
        KC_NO,   KC_NO,   KC_NO,   KC_NO,   KC_NO,   KC_NO,   KC_NO,   KC_NO,   KC_NO,   KC_NO,   KC_MPLY, LED_SPD_DN, LED_SPD_UP, KC_NO,
        KC_NO,   KC_NO,   KC_NO,   ST_DUMP, TG(_FROW), KC_NO, KC_NO,   KC_NO,   KC_NO,   KC_NO,   LED_HUE_DN, LED_HUE_UP,          KC_NO,
        _______, K530_LINK_24G, K530_LINK_BT1, K530_LINK_BT2, KC_NO, BAT_LVL, KC_NO, KC_MUTE, KC_VOLD, KC_VOLU, KC_NO,             _______,
        _______, _______, _______,                            KC_MPLY,                   _______, _______,          _______, _______
    ),
};

// clang-format on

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

static uint8_t link_color(uint8_t link)
{
    return k530_wireless_link() == link ? FN_LED_LINK_ACTIVE : FN_LED_LINK;
}

// The colour that shows the function of a key on a shown layer.
uint8_t k530_fn_key_color(uint16_t keycode)
{
    switch (keycode) {
        case KC_NO:
            return FN_LED_DARK;
        case K530_LINK_24G:
            return link_color(BK3632_LINK_24G);
        case K530_LINK_BT1:
            return link_color(BK3632_LINK_BT1);
        case K530_LINK_BT2:
            return link_color(BK3632_LINK_BT2);
        case KC_MUTE:
            return FN_LED_RED;
        case KC_VOLD:
        case KC_VOLU:
            return FN_LED_GREEN;
        case KC_MPLY:
            return FN_LED_BLUE;
        default:
            return FN_LED_NONE;
    }
}

// _FNUM follows _FROW + _FN1 (replaces the no-op default of user.lib).
uint8_t layout_layer_state_set(uint8_t state)
{
    return update_tri_layer_state(state, _FROW, _FN1, _FNUM);
}

// Not an LED key: it does not mark the settings dirty (indicators.c).
extern void indicators_battery_show();

// Fn2 tap = Menu. Fn2 is MO(_FN2) and the core switches the layer. A release
// sends Menu (press and release reports) if no key was pressed since the Fn2
// press and the hold was shorter than the tap term. Pressed under Fn1 the
// position is KC_NO: no tap. The tap term is 229 scans: FN2_TAP_MS at the
// 870 us lower bound of the scan period, ~215 ms at the typical ~0.94 ms.
#define FN2_TAP_MS    200
#define FN2_TAP_SCANS (FN2_TAP_MS * 1000UL / MATRIX_SCAN_PERIOD_US)
_Static_assert(FN2_TAP_SCANS <= 240, "FN2_TAP_SCANS must stay well inside the 8-bit scan count");

static bool    fn2_tap;  // Fn2 is down and its release still sends Menu
static uint8_t fn2_mark; // k530_scan_count at the Fn2 press

// Main loop: the tap term ends. The scan count is a byte, so this must run
// before it wraps: the main loop passes many times in the scans left after
// FN2_TAP_SCANS.
static void fn2_task(void)
{
    if (fn2_tap && K530_SCANS_SINCE(fn2_mark) >= FN2_TAP_SCANS) {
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

// Main loop (kb_update()).
void layout_task(void)
{
    k530_dump_task(); // types a state dump, one step per call at most
    fn2_task();       // Fn2 tap = Menu: the tap term
    battery_task();
}

// The press-only keys (pairing, LED keys) act on press and send no keycode.
// Their release goes on to the core, which sends nothing for a custom keycode.
bool layout_process_record(uint16_t keycode, bool key_pressed)
{
    if (k530_dump_key(key_pressed)) {
        return false; // the key press that stops a dump does nothing else
    }
    fn2_tap_event(keycode, key_pressed);

    if (!key_pressed) {
        return true;
    }

    switch (keycode) {
        case K530_PAIR:
            k530_wireless_pair();
            return false;
        case K530_LINK_24G:
            k530_wireless_select(BK3632_LINK_24G);
            return false;
        case K530_LINK_BT1:
            k530_wireless_select(BK3632_LINK_BT1);
            return false;
        case K530_LINK_BT2:
            k530_wireless_select(BK3632_LINK_BT2);
            return false;
        case ST_DUMP:
            k530_dump_start();
            return false;
        case LED_FX_NEXT:
        case LED_FX_PREV:
            k530_backlight_effect_step(keycode == LED_FX_NEXT);
            return false;
        case LED_TOGGLE:
            k530_backlight_toggle();
            return false;
        case LED_BRI_UP:
        case LED_BRI_DN:
            k530_backlight_level(keycode == LED_BRI_UP);
            return false;
        case LED_SPD_UP:
        case LED_SPD_DN:
            k530_backlight_speed(keycode == LED_SPD_UP);
            return false;
        case LED_HUE_UP:
        case LED_HUE_DN:
            k530_backlight_hue(keycode == LED_HUE_UP);
            return false;
        case BAT_LVL:
            indicators_battery_show();
            return false;

        default:
            return true;
    }
}

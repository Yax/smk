// The full image: the stock Windows base layer and a small Fn layer.
// Wireless by the mode switch (wireless.c). Backlight effects and the indicators
// (indicators.c, k656_leds.c). Idle sleep on battery (user_sleep.c).
#include "kbdef.h"
#include "layout.h"
#include "report.h"
#include "user_layout.h"
#ifdef K656_WIRELESS
#    include "k656_wireless.h"
#endif
#include "k656_leds.h"
#include "led_effect.h"

// Link keys (wireless.c): Fn + F1-F3 = Bluetooth slot 1-3, Fn + F4 = 2.4G,
// Fn + Esc = USB, until the switch moves. Fn + F1-F4 held 3 s: pairing on that
// link. Fn + Esc held 10 s: factory reset of the saved settings.
enum {
    K656_LINK_BT  = QK_KB_0,
    K656_LINK_24G = QK_KB_1,
    K656_LINK_USB = QK_KB_2,
    // Fn + numpad: LED keys (k656_leds.h).
    LED_SOLID  = QK_KB_3,  // 1
    LED_HORIZ  = QK_KB_4,  // 2
    LED_VERT   = QK_KB_5,  // 3
    LED_RADIAL = QK_KB_6,  // 4
    LED_TOGGLE = QK_KB_7,  // 0: off / back on
    LED_BRI_DN = QK_KB_8,  // -
    LED_BRI_UP = QK_KB_9,  // +
    LED_HUE_DN = QK_KB_10, // /
    LED_HUE_UP = QK_KB_11, // *
    LED_SPD_DN = QK_KB_12, // .
    LED_SPD_UP = QK_KB_13, // Enter
    K656_LINK_BT2 = QK_KB_14,
    K656_LINK_BT3 = QK_KB_15,
};

#define FN MO(1)

// clang-format off

const uint16_t keymaps[][MATRIX_ROWS][MATRIX_COLS] = {
    [0] = LAYOUT_100_ANSI(
        KC_ESC,  KC_F1,   KC_F2,   KC_F3,   KC_F4,   KC_F5,   KC_F6,   KC_F7,   KC_F8,   KC_F9,   KC_F10,  KC_F11,  KC_F12,  KC_INS,  KC_DEL,  KC_HOME, KC_END,  KC_PGUP, KC_PGDN,
        KC_GRV,  KC_1,    KC_2,    KC_3,    KC_4,    KC_5,    KC_6,    KC_7,    KC_8,    KC_9,    KC_0,    KC_MINS, KC_EQL,  KC_BSPC,          KC_NUM,  KC_PSLS, KC_PAST, KC_PMNS,
        KC_TAB,  KC_Q,    KC_W,    KC_E,    KC_R,    KC_T,    KC_Y,    KC_U,    KC_I,    KC_O,    KC_P,    KC_LBRC, KC_RBRC, KC_BSLS,          KC_P7,   KC_P8,   KC_P9,   KC_PPLS,
        KC_CAPS, KC_A,    KC_S,    KC_D,    KC_F,    KC_G,    KC_H,    KC_J,    KC_K,    KC_L,    KC_SCLN, KC_QUOT,          KC_ENT,           KC_P4,   KC_P5,   KC_P6,
        KC_LSFT, KC_Z,    KC_X,    KC_C,    KC_V,    KC_B,    KC_N,    KC_M,    KC_COMM, KC_DOT,  KC_SLSH,                   KC_RSFT, KC_UP,   KC_P1,   KC_P2,   KC_P3,   KC_PENT,
        KC_LCTL, KC_LGUI, KC_LALT,                   KC_SPC,                    KC_RALT, FN,      KC_RCTL,                   KC_LEFT, KC_DOWN, KC_RGHT, KC_P0,   KC_PDOT
    ),
    // Fn: only these keys. Fn tapped alone = Menu (layout_process_record()).
    // While Fn is held each of them shows a colour (k656_fn_led()); KC_NO = dark.
    [1] = LAYOUT_100_ANSI(
        K656_LINK_USB, K656_LINK_BT, K656_LINK_BT2, K656_LINK_BT3, K656_LINK_24G, _______, _______, _______, _______, _______, _______, _______, _______, _______, _______, _______, _______, _______, _______,
        _______, _______, _______, _______, _______, _______, _______, _______, _______, _______, _______, _______, _______, _______,          KC_CALC, LED_HUE_DN, LED_HUE_UP, LED_BRI_DN,
        _______, _______, _______, _______, _______, _______, _______, _______, _______, _______, _______, _______, _______, _______,          KC_NO,   KC_NO,   KC_NO,   LED_BRI_UP,
        _______, _______, _______, _______, _______, _______, _______, _______, _______, _______, _______, _______,          _______,          LED_RADIAL, KC_NO, KC_NO,
        _______, _______, _______, _______, _______, _______, _______, KC_MUTE, _______, _______, _______,                   _______, KC_VOLU, LED_SOLID, LED_HORIZ, LED_VERT, LED_SPD_UP,
        _______, _______, _______,                   KC_MPLY,                   _______, _______, _______,                   KC_MPRV, KC_VOLD, KC_MNXT, LED_TOGGLE, LED_SPD_DN
    ),
};

// clang-format on

// Fn tapped alone: Menu, pressed here and released by layout_task() once the
// press has gone out (wireless: its key frame got an ACK or was dropped).
static bool fn_alone, menu_down;

// Fn held: the colour that shows the Fn function of the key at this position.
uint8_t k656_fn_led(uint8_t col, uint8_t row)
{
    switch (keymaps[1][row][col]) {
        case KC_NO:
            return FN_LED_DARK;
        // The link keys: the colour of the connection LED on that link.
        case K656_LINK_USB:
        case KC_MPLY:
            return FN_LED_GREEN;
        case K656_LINK_BT:
        case KC_VOLU:
        case KC_VOLD:
            return FN_LED_BLUE;
        case K656_LINK_BT2:
            return FN_LED_CYAN;
        case K656_LINK_BT3:
            return FN_LED_MAGENTA;
        case K656_LINK_24G:
            return FN_LED_YELLOW;
        case LED_TOGGLE:
            return FN_LED_WHITE;
        case KC_MUTE:
            return FN_LED_RED;
        case KC_MPRV:
        case KC_MNXT:
        case LED_SPD_DN:
        case LED_SPD_UP:
            return FN_LED_MAGENTA;
        case KC_CALC:
            return FN_LED_ORANGE;
        case LED_SOLID:
        case LED_HORIZ:
        case LED_VERT:
        case LED_RADIAL:
            return FN_LED_CYAN;
        case LED_BRI_DN:
        case LED_BRI_UP:
            return FN_LED_YELLOW;
        case LED_HUE_DN:
            return FN_LED_HUE_DN;
        case LED_HUE_UP:
            return FN_LED_HUE_UP;
        default:
            return FN_LED_NONE;
    }
}

static void led_key(uint16_t keycode)
{
    switch (keycode) {
        case LED_SOLID:
            k656_led_effect(FX_SOLID);
            break;
        case LED_HORIZ:
            k656_led_effect(FX_HORIZONTAL);
            break;
        case LED_VERT:
            k656_led_effect(FX_VERTICAL);
            break;
        case LED_RADIAL:
            k656_led_effect(FX_RADIAL);
            break;
        case LED_TOGGLE:
            k656_led_toggle();
            break;
        case LED_BRI_DN:
        case LED_BRI_UP:
            k656_led_level(keycode == LED_BRI_UP);
            break;
        case LED_HUE_DN:
        case LED_HUE_UP:
            k656_led_hue(keycode == LED_HUE_UP);
            break;
        case LED_SPD_DN:
        case LED_SPD_UP:
            k656_led_speed(keycode == LED_SPD_UP);
            break;
    }
}

bool layout_process_record(uint16_t keycode, bool key_pressed)
{
    if (keycode == FN) {
        k656_led_fn(key_pressed);
        if (key_pressed) {
            fn_alone = true;
        } else if (fn_alone) {
            fn_alone = false;
            add_key(KC_APP);
            send_keyboard_report();
            menu_down = true;
        }
        return true; // the layer key itself
    }
    if (key_pressed) {
        fn_alone = false;
    }

    switch (keycode) {
        case K656_LINK_BT:
        case K656_LINK_BT2:
        case K656_LINK_BT3:
        case K656_LINK_24G:
        case K656_LINK_USB:
#ifdef K656_WIRELESS
        {
            const uint8_t slot = keycode == K656_LINK_BT ? 1 : keycode == K656_LINK_BT2 ? 2 : keycode == K656_LINK_BT3 ? 3 : 0;
            const uint8_t mode = slot ? K656_MODE_BT : keycode == K656_LINK_24G ? K656_MODE_24G : K656_MODE_USB;
            if (key_pressed) {
                k656_wireless_link_press(mode, slot);
            } else {
                k656_wireless_link_release(mode, slot);
            }
        }
#else
            (void)key_pressed;
#endif
            return false;
        case LED_SOLID:
        case LED_HORIZ:
        case LED_VERT:
        case LED_RADIAL:
        case LED_TOGGLE:
        case LED_BRI_DN:
        case LED_BRI_UP:
        case LED_HUE_DN:
        case LED_HUE_UP:
        case LED_SPD_DN:
        case LED_SPD_UP:
            if (key_pressed) {
                led_key(keycode);
            }
            return false;
        default:
            return true;
    }
}

void layout_task(void)
{
#ifdef K656_WIRELESS
    if (menu_down && !k656_wireless_keys_pending()) {
#else
    if (menu_down) {
#endif
        menu_down = false;
        del_key(KC_APP);
        send_keyboard_report();
    }
}

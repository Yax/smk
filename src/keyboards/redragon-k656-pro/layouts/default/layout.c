// The full image: the stock Windows base layer and a small Fn layer.
// Wireless by the mode switch (wireless.c). Backlight in one colour and the
// indicators (indicators.c, k656_leds.c). No sleep, no settings write.
#include "kbdef.h"
#include "layout.h"
#include "report.h"
#include "user_layout.h"
#ifdef K656_WIRELESS
#    include "k656_wireless.h"
#endif
#include "k656_leds.h"

// Link keys (wireless.c): Fn + 1 = Bluetooth slot 1, Fn + 4 = 2.4G, Fn + ` =
// USB, until the switch moves. Fn + 1 / Fn + 4 held 3 s: pairing on that link.
enum {
    K656_LINK_BT  = QK_KB_0,
    K656_LINK_24G = QK_KB_1,
    K656_LINK_USB = QK_KB_2,
    // Fn + numpad 1-9: backlight colour; Fn + numpad + / -: brightness.
    K656_BL_1     = QK_KB_3, // ... K656_BL_1 + 8 = QK_KB_11
    K656_BL_UP    = QK_KB_12,
    K656_BL_DOWN  = QK_KB_13,
};

#define BL1 K656_BL_1
#define BL2 (K656_BL_1 + 1)
#define BL3 (K656_BL_1 + 2)
#define BL4 (K656_BL_1 + 3)
#define BL5 (K656_BL_1 + 4)
#define BL6 (K656_BL_1 + 5)
#define BL7 (K656_BL_1 + 6)
#define BL8 (K656_BL_1 + 7)
#define BL9 (K656_BL_1 + 8)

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
    [1] = LAYOUT_100_ANSI(
        _______, _______, _______, _______, _______, _______, _______, _______, _______, _______, _______, _______, _______, _______, _______, _______, _______, _______, _______,
        K656_LINK_USB, K656_LINK_BT, _______, _______, K656_LINK_24G, _______, _______, _______, _______, _______, _______, _______, _______, _______,          KC_CALC, _______, _______, K656_BL_DOWN,
        _______, _______, _______, _______, _______, _______, _______, _______, _______, _______, _______, _______, _______, _______,          BL7,     BL8,     BL9,     K656_BL_UP,
        _______, _______, _______, _______, _______, _______, _______, _______, _______, _______, _______, _______,          _______,          BL4,     BL5,     BL6,
        _______, _______, _______, _______, _______, _______, _______, KC_MUTE, _______, _______, _______,                   _______, _______, BL1,     BL2,     BL3,     _______,
        _______, _______, _______,                   KC_MPLY,                   _______, _______, _______,                   _______, _______, _______, _______, _______
    ),
};

// clang-format on

// Fn tapped alone: Menu, pressed here and released by layout_task() once the
// press has gone out (wireless: its key frame got an ACK or was dropped).
static bool fn_alone, menu_down;

bool layout_process_record(uint16_t keycode, bool key_pressed)
{
    if (keycode == FN) {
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
        case K656_LINK_24G:
        case K656_LINK_USB:
#ifdef K656_WIRELESS
        {
            const uint8_t mode = keycode == K656_LINK_BT ? K656_MODE_BT : keycode == K656_LINK_24G ? K656_MODE_24G : K656_MODE_USB;
            if (key_pressed) {
                k656_wireless_link_press(mode);
            } else {
                k656_wireless_link_release(mode);
            }
        }
#else
            (void)key_pressed;
#endif
            return false;
        case K656_BL_UP:
        case K656_BL_DOWN:
            if (key_pressed) {
                k656_backlight_step(keycode == K656_BL_UP);
            }
            return false;
        default:
            if (keycode >= K656_BL_1 && keycode <= K656_BL_1 + 8) {
                if (key_pressed) {
                    k656_backlight_colour((uint8_t)(keycode - K656_BL_1));
                }
                return false;
            }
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

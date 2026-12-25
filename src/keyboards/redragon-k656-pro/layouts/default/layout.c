// The full image, stage 1: the stock Windows base layer and a small Fn layer.
// Wireless by the mode switch (wireless.c). No LED, no sleep, no settings write.
#include "kbdef.h"
#include "layout.h"
#include "user_layout.h"
#ifdef K656_WIRELESS
#    include "k656_wireless.h"
#endif

// Fn + 1 held 3 s (Bluetooth position): pair BT1. Fn + 4 held 3 s (2.4G
// position): pair 2.4G. In any other position they do nothing.
enum {
    K656_PAIR_BT  = QK_KB_0,
    K656_PAIR_24G = QK_KB_1,
};

// clang-format off

const uint16_t keymaps[][MATRIX_ROWS][MATRIX_COLS] = {
    [0] = LAYOUT_100_ANSI(
        KC_ESC,  KC_F1,   KC_F2,   KC_F3,   KC_F4,   KC_F5,   KC_F6,   KC_F7,   KC_F8,   KC_F9,   KC_F10,  KC_F11,  KC_F12,  KC_INS,  KC_DEL,  KC_HOME, KC_END,  KC_PGUP, KC_PGDN,
        KC_GRV,  KC_1,    KC_2,    KC_3,    KC_4,    KC_5,    KC_6,    KC_7,    KC_8,    KC_9,    KC_0,    KC_MINS, KC_EQL,  KC_BSPC,          KC_NUM,  KC_PSLS, KC_PAST, KC_PMNS,
        KC_TAB,  KC_Q,    KC_W,    KC_E,    KC_R,    KC_T,    KC_Y,    KC_U,    KC_I,    KC_O,    KC_P,    KC_LBRC, KC_RBRC, KC_BSLS,          KC_P7,   KC_P8,   KC_P9,   KC_PPLS,
        KC_CAPS, KC_A,    KC_S,    KC_D,    KC_F,    KC_G,    KC_H,    KC_J,    KC_K,    KC_L,    KC_SCLN, KC_QUOT,          KC_ENT,           KC_P4,   KC_P5,   KC_P6,
        KC_LSFT, KC_Z,    KC_X,    KC_C,    KC_V,    KC_B,    KC_N,    KC_M,    KC_COMM, KC_DOT,  KC_SLSH,                   KC_RSFT, KC_UP,   KC_P1,   KC_P2,   KC_P3,   KC_PENT,
        KC_LCTL, KC_LGUI, KC_LALT,                   KC_SPC,                    KC_RALT, MO(1),   KC_RCTL,                   KC_LEFT, KC_DOWN, KC_RGHT, KC_P0,   KC_PDOT
    ),
    // Fn: only these keys. The rest (numpad included) is free for later.
    [1] = LAYOUT_100_ANSI(
        _______, _______, _______, _______, _______, _______, _______, _______, _______, _______, _______, _______, _______, _______, _______, _______, _______, _______, _______,
        _______, K656_PAIR_BT, _______, _______, K656_PAIR_24G, _______, _______, _______, _______, _______, _______, _______, _______, _______,          _______, _______, _______, _______,
        _______, _______, _______, _______, _______, _______, _______, _______, _______, _______, _______, _______, _______, _______,          _______, _______, _______, _______,
        _______, _______, _______, _______, _______, _______, _______, _______, _______, _______, _______, _______,          _______,          _______, _______, _______,
        _______, _______, _______, _______, _______, _______, _______, KC_MUTE, _______, _______, _______,                   _______, _______, _______, _______, _______, _______,
        _______, _______, _______,                   KC_MPLY,                   _______, _______, _______,                   _______, _______, _______, _______, _______
    ),
};

// clang-format on

bool layout_process_record(uint16_t keycode, bool key_pressed)
{
    switch (keycode) {
        case K656_PAIR_BT:
        case K656_PAIR_24G:
#ifdef K656_WIRELESS
            if (key_pressed) {
                k656_wireless_pair_press(keycode == K656_PAIR_BT ? K656_LINK_BT1 : K656_LINK_24G);
            } else {
                k656_wireless_pair_release();
            }
#else
            (void)key_pressed;
#endif
            return false;
        default:
            return true;
    }
}

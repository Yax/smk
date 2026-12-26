// The full image: the stock Windows base layer and a small Fn layer.
// Wireless by the mode switch (k656_wireless.c). Backlight effects
// (k656_backlight.c) and status LEDs (k656_status_leds.c). Idle sleep on battery
// (user_sleep.c).
#include "kbdef.h"
#include "k656_keymap.h"
#include "layout.h"
#include "report.h"
#include "user_layout.h"
#include "k656_wireless.h"
#include "k656_backlight.h"
#include "k656_settings.h"
#include "led_effect.h"
#include "timer.h"

// Link keys (k656_wireless.c): Fn + F1-F3 = Bluetooth slot 1-3, Fn + F4 = 2.4G,
// Fn + Esc = USB, until the switch moves. Fn + F1-F4 held 3 s: pairing on that
// link. Fn + Esc held 10 s: factory reset of the saved settings (layout_task()).
enum {
    K656_LINK_BT1 = QK_KB_0, // BT1-BT3 in a row: link_key() counts the slot from BT1
    K656_LINK_BT2,
    K656_LINK_BT3,
    K656_LINK_24G,
    K656_LINK_USB,
    // Fn + numpad: LED keys (k656_backlight.h).
    LED_SOLID,   // 1: solid, colour from the hue wheel
    LED_HORIZ,   // 2
    LED_VERT,    // 3
    LED_RADIAL,  // 4
    LED_PALETTE, // 5: solid, colour from the chosen list
    LED_TOGGLE,  // 0: off / back on
    LED_BRI_DN,  // -
    LED_BRI_UP,  // +
    LED_HUE_DN,  // /
    LED_HUE_UP,  // *
    LED_SPD_DN,  // .
    LED_SPD_UP,  // Enter
};

#define FN MO(1)

// clang-format off

const uint16_t keymaps[][MATRIX_ROWS][MATRIX_COLS] = {
    [0] = K656_BASE_LAYER(FN),
    // Fn: only these keys. Fn tapped alone = Menu (layout_process_record()).
    // While Fn is held each of them shows a colour (k656_fn_key_color()); KC_NO = dark.
    [1] = LAYOUT_100_ANSI(
        K656_LINK_USB, K656_LINK_BT1, K656_LINK_BT2, K656_LINK_BT3, K656_LINK_24G, _______, _______, _______, _______, _______, _______, _______, _______, _______, _______, _______, _______, _______, _______,
        _______, _______, _______, _______, _______, _______, _______, _______, _______, _______, _______, _______, _______, _______,          KC_CALC, LED_HUE_DN, LED_HUE_UP, LED_BRI_DN,
        _______, _______, _______, _______, _______, _______, _______, _______, _______, _______, _______, _______, _______, _______,          KC_NO,   KC_NO,   KC_NO,   LED_BRI_UP,
        _______, _______, _______, _______, _______, _______, _______, _______, _______, _______, _______, _______,          _______,          LED_RADIAL, LED_PALETTE, KC_NO,
        _______, _______, _______, _______, _______, _______, _______, KC_MUTE, _______, _______, _______,                   _______, KC_VOLU, LED_SOLID, LED_HORIZ, LED_VERT, LED_SPD_UP,
        _______, _______, _______,                   KC_MPLY,                   _______, _______, _______,                   KC_MPRV, KC_VOLD, KC_MNXT, LED_TOGGLE, LED_SPD_DN
    ),
};

// clang-format on

// Fn tapped alone, shorter than the tap term: Menu, pressed here and released
// by layout_task() once the press has gone out (wireless: its key frame got an
// ACK or was dropped). A longer hold or any other key: Fn is only the layer key.
#define TICKS_FN_TAP TIMER_TICKS(200)

static bool     fn_alone, menu_down;
static uint16_t fn_mark; // timer at the Fn press

// Fn + Esc held this long: the saved settings go back to the defaults.
#define TICKS_RESET_HOLD TIMER_TICKS(10000)

static bool     reset_hold; // Fn + Esc is down
static uint16_t reset_mark;

// Fn held: the colour that shows the Fn function of the key at this position.
uint8_t k656_fn_key_color(uint8_t col, uint8_t row)
{
    switch (keymaps[1][row][col]) {
        case KC_NO:
            return FN_LED_DARK;
        // The link keys: the colour of the connection LED on that link.
        case K656_LINK_USB:
        case KC_MPLY:
            return FN_LED_GREEN;
        case K656_LINK_BT1:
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
        case LED_PALETTE:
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

static void link_key(uint16_t keycode, bool key_pressed)
{
    uint8_t mode;
    uint8_t slot = 0;

    if (keycode == K656_LINK_USB) {
        reset_hold = key_pressed;
        if (key_pressed) {
            reset_mark = timer_read();
            k656_wireless_link_press(K656_MODE_USB, 0);
        }
        return;
    }
    if (keycode == K656_LINK_24G) {
        mode = K656_MODE_24G;
    } else {
        mode = K656_MODE_BT;
        slot = (uint8_t)(keycode - K656_LINK_BT1 + 1);
    }

    if (key_pressed) {
        k656_wireless_link_press(mode, slot);
    } else {
        k656_wireless_link_release(mode, slot);
    }
}

static void led_key(uint16_t keycode)
{
    switch (keycode) {
        case LED_SOLID:
        case LED_PALETTE:
            k656_backlight_solid(keycode == LED_PALETTE);
            break;
        case LED_HORIZ:
            k656_backlight_effect(FX_HORIZONTAL);
            break;
        case LED_VERT:
            k656_backlight_effect(FX_VERTICAL);
            break;
        case LED_RADIAL:
            k656_backlight_effect(FX_RADIAL);
            break;
        case LED_TOGGLE:
            k656_backlight_toggle();
            break;
        case LED_BRI_DN:
        case LED_BRI_UP:
            k656_backlight_level(keycode == LED_BRI_UP);
            break;
        case LED_HUE_DN:
        case LED_HUE_UP:
            k656_backlight_hue(keycode == LED_HUE_UP);
            break;
        case LED_SPD_DN:
        case LED_SPD_UP:
            k656_backlight_speed(keycode == LED_SPD_UP);
            break;
    }
}

bool layout_process_record(uint16_t keycode, bool key_pressed)
{
    if (keycode == FN) {
        k656_backlight_fn(key_pressed);
        if (key_pressed) {
            fn_alone = true;
            fn_mark  = timer_read();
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
        case K656_LINK_BT1:
        case K656_LINK_BT2:
        case K656_LINK_BT3:
        case K656_LINK_24G:
        case K656_LINK_USB:
            link_key(keycode, key_pressed);
            return false;
        case LED_SOLID:
        case LED_HORIZ:
        case LED_VERT:
        case LED_RADIAL:
        case LED_PALETTE:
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
    if (fn_alone && timer_elapsed(fn_mark) >= TICKS_FN_TAP) {
        fn_alone = false; // the tap term is over
    }
    if (menu_down && !k656_wireless_keys_pending()) {
        menu_down = false;
        del_key(KC_APP);
        send_keyboard_report();
    }
    if (reset_hold && timer_elapsed(reset_mark) >= TICKS_RESET_HOLD) {
        reset_hold = false;
        k656_settings_factory_reset();
    }
}

#pragma once

// Backlight of the `default` image: the effects on the key LEDs, the LED keys and
// the colours shown while Fn is held.

#include <stdint.h>
#include <stdbool.h>

// Ranges of the settings (user_settings, from 0): led_brightness, led_speed and
// led_color (below K656_HUE_WHITE a hue, K656_HUE_WHITE = white).
#define K656_LEVEL_MAX 4
#define K656_SPEED_MAX 4
#define K656_HUE_WHITE 15

void k656_backlight_init(void); // from indicators_init()
void k656_backlight_task(void); // main loop (indicators_render()): paints a few keys

// Paints a new frame with the settings of now, in the next main loop passes.
void k656_backlight_repaint(void);

// The whole frame at once. At boot: the main loop, which paints the later ones,
// starts only after the wait for the USB host.
void k656_backlight_paint_now(void);

// Sets the effect that Fn + numpad 0 turns back on to the one in user_settings
// (solid if that is off). After the settings were loaded or reset.
void k656_backlight_set_toggle_effect(void);

// true = off whatever the settings say (low battery). The Fn colours stay.
void k656_backlight_force_off(bool off);

// LED keys (Fn + numpad, layout.c). Each one is saved to flash after 5 s.
void k656_led_effect(uint8_t fx); // led_effect_t; also turns the backlight on
void k656_led_toggle(void);       // off / back to the last effect
void k656_led_level(bool up);     // brightness 0-4
void k656_led_hue(bool up);       // solid colour: 15 hues and white, wrapping
void k656_led_speed(bool up);     // animation speed 0-4

// Fn held (layout.c): the keys with an Fn function show a fixed colour, the
// other keys go on with the effect. Not saved.
void k656_led_fn(bool held);

// Colour of one position while Fn is held (layout.c, from the Fn layer).
enum {
    FN_LED_NONE = 0, // no Fn function: the effect
    FN_LED_DARK,     // off
    FN_LED_RED,
    FN_LED_GREEN,
    FN_LED_BLUE,
    FN_LED_YELLOW,
    FN_LED_CYAN,
    FN_LED_MAGENTA,
    FN_LED_WHITE,
    FN_LED_ORANGE,
    FN_LED_HUE_DN, // the solid colour one hue step down / up
    FN_LED_HUE_UP,
};
uint8_t k656_fn_key_color(uint8_t col, uint8_t row);

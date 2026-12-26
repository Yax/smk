#pragma once

// Backlight of the `default` image: the effects on the key LEDs, the LED keys and
// the colours shown while Fn is held.

#include <stdint.h>
#include <stdbool.h>

// Ranges of the settings (user_settings, from 0): led_brightness, led_speed and
// led_color. led_color is the solid colour: bits 0-3 the position, bit 4 the set.
// Set 0 = the hue wheel: 0-14 a colour, K656_HUE_WHITE = white. Set
// K656_COLOR_PALETTE = the chosen list (k656_backlight.c): it is shorter, and a
// position past its end shows its last colour (white).
#define K656_LEVEL_MAX     4
#define K656_SPEED_MAX     4
#define K656_HUE_WHITE     15
#define K656_COLOR_PALETTE 0x10
#define K656_COLOR_MAX     (K656_COLOR_PALETTE | K656_HUE_WHITE)

void k656_backlight_task(void); // main loop (indicators_render()): paints a few keys

// Paints a new frame with the settings of now, in the next main loop passes.
void k656_backlight_repaint(void);

// The whole frame at once. At boot: the main loop, which paints the later ones,
// starts only after the wait for the USB host.
void k656_backlight_paint_now(void);

// true = off whatever the settings say (low battery). The Fn colours stay.
void k656_backlight_force_off(bool off);

// LED keys (Fn + numpad, layout.c). Each one is saved to flash after 5 s.
void k656_backlight_effect(uint8_t fx); // led_effect_t; also turns the backlight on
void k656_backlight_solid(bool palette); // solid, colour from the hue wheel or from the list
void k656_backlight_toggle(void);       // off / back to the last effect
void k656_backlight_level(bool up);     // brightness 0-4
void k656_backlight_hue(bool up);       // solid colour: one position in its set, wrapping
void k656_backlight_speed(bool up);     // animation speed 0-4

// Fn held (layout.c): the keys with an Fn function show a fixed colour, the
// other keys go on with the effect. Not saved.
void k656_backlight_fn(bool held);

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
    FN_LED_HUE_DN, // the solid colour one step down / up
    FN_LED_HUE_UP,
};
uint8_t k656_fn_key_color(uint8_t col, uint8_t row);

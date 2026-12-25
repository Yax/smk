#pragma once

// Backlight of the `default` image (indicators.c): the LED keys and
// the colours of single keys on a shown layer.

#include <stdint.h>
#include <stdbool.h>

// LED keys (Fn2 layer, layout.c). Each one marks the settings dirty: an LED key
// press is the only thing that writes the settings sector.
void k530_backlight_effect_step(bool up); // next / previous effect, wrapping
void k530_backlight_toggle(void);         // off / back to the last effect
void k530_backlight_level(bool up);       // brightness
void k530_backlight_speed(bool up);       // animation speed
void k530_backlight_hue(bool up);         // colour of the Solid effect: 16 hues and white, wrapping

// Colour of a key on a shown layer (layout.c, from its keycode there).
enum {
    FN_LED_NONE = 0, // no colour of its own: the layer colour
    FN_LED_DARK,     // off
    FN_LED_RED,
    FN_LED_GREEN,
    FN_LED_BLUE,
    FN_LED_LINK,        // a link key: green
    FN_LED_LINK_ACTIVE, // the key of the active link: blue
};
uint8_t k530_fn_key_color(uint16_t keycode);

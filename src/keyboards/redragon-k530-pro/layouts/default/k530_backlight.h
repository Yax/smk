#pragma once

// Backlight of the `default` image (indicators.c): the LED keys.

#include <stdbool.h>

// LED keys (Fn2 layer, layout.c). Each one marks the settings dirty: an LED key
// press is the only thing that writes the settings sector.
void k530_backlight_effect_step(bool up); // next / previous effect, wrapping
void k530_backlight_toggle(void);         // off / back to the last effect
void k530_backlight_level(bool up);       // brightness
void k530_backlight_speed(bool up);       // animation speed
void k530_backlight_hue(bool up);         // colour of the Solid effect: 16 hues and white, wrapping

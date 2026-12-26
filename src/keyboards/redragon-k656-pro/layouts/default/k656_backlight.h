#pragma once

// Backlight of the `default` image: the effects on the key LEDs, the LED keys and
// the colours shown while Fn is held.

#include <stdint.h>
#include <stdbool.h>

// Ranges of the settings led_brightness and led_speed (user_settings, from 0).
#define K656_LEVEL_MAX 4
#define K656_SPEED_MAX 4

// The setting led_color, the solid colour: a position in one of two sets.
// Position 0 is the white of its set.
#define K656_COLOR_POS_MASK 0x0F // the position in the set
#define K656_COLOR_PALETTE  0x10 // the set: 0 = the hue wheel, this bit = the chosen list
#define K656_HUE_COUNT      16   // the wheel: position 0 white, 1-15 a colour
#define K656_PALETTE_COUNT  12   // the chosen list: positions 0-11 (k656_backlight.c)
#define K656_COLOR_DEFAULT  0    // the wheel's white

// true: led_color is a position that its set has (a saved record is checked with it).
bool k656_backlight_color_valid(uint8_t colour);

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
// Solid with the white (position 0) of the hue wheel or of the list.
void k656_backlight_solid(bool palette);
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

#pragma once

#include <stdint.h>

typedef enum {
    FX_RADIAL = 0, // rings radiating from the centre
    FX_HORIZONTAL, // wave across columns
    FX_VERTICAL,   // wave across rows
    FX_SOLID,      // static (no animation)
    FX_COUNT
} led_effect_t;

#define FX_OFF FX_COUNT

uint8_t led_effect_index(led_effect_t fx, uint8_t row, uint8_t col, uint8_t phase);

void led_color_wheel(uint8_t index, uint8_t out[3]);

// solid_hue: the FX_SOLID colour. 0..15 = wheel index solid_hue * 16 (0 = red),
// scaled by brightness; LED_SOLID_WHITE (16) or more = white. Other effects ignore it.
#define LED_SOLID_WHITE 16

bool led_effect_rgb(led_effect_t fx, uint8_t row, uint8_t col, uint8_t phase, uint8_t brightness, uint8_t solid_hue, uint8_t out[3]);
bool led_effect_mono(led_effect_t fx, uint8_t row, uint8_t col, uint8_t phase, uint8_t *out);

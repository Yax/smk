#include "k656_leds.h"
#include <stdint.h>

// Backlight: all key LEDs in one colour. Value = colour byte x level (0-4),
// as stock (at most 255 x 4 = 1020). After reset: white, level 2.

#define LEVEL_MAX 4

static uint8_t level;

static void backlight_apply(uint8_t r, uint8_t g, uint8_t b)
{
    const uint16_t vr = (uint16_t)r * level;
    const uint16_t vg = (uint16_t)g * level;
    const uint16_t vb = (uint16_t)b * level;

    __critical
    {
        k656_key_val[0] = vr;
        k656_key_val[1] = vg;
        k656_key_val[2] = vb;
    }
}

void k656_leds_init(void)
{
    level = 2;
    backlight_apply(255, 255, 255);
}

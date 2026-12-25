#pragma once

#include <stdint.h>

// The LED frame of the `default` image. k656_tick.c shows it, one column per PWM
// period; the files in layouts/default/ write the key LEDs and the status LEDs.

// Longest pulse in PWM counts (1/6 us), for keys at full level and for the status
// LEDs: 796 / (19 x 1440) = 2.91 % on-time, stock's maximum.
#define LED_VALUE_MAX 796

// PWM counts R, G, B of one LED position (clamped to LED_VALUE_MAX). Main loop only.
void k656_led_write(uint8_t col, uint8_t row, const __xdata uint16_t *val);

// LEDs off (columns high, then the PWM) and the whole frame dark. At boot, before
// tick_init().
void k656_leds_clear(void);

#pragma once

#include <stdint.h>

// The LED frame of the `default` image. k656_tick.c shows it, one column per PWM
// period; k656_backlight.c writes the key LEDs, k656_status_leds.c the status LEDs.

// Longest pulse in PWM counts (1/6 us), for keys at full level and for the status
// LEDs: 796 / (19 x 1440) = 2.91 % on-time, stock's maximum.
#define LED_VALUE_MAX 796

// PWM counts R, G, B of one LED position (clamped to LED_VALUE_MAX). Main loop only.
void k656_led_write(uint8_t col, uint8_t row, const __xdata uint16_t *val);

#pragma once

// LEDs of the `default` image: the multiplex (indicators.c) and the backlight
// colour, brightness and indicators (k656_leds.c). Nothing is saved.

#include <stdint.h>
#include <stdbool.h>

// Longest pulse in PWM counts (1/6 us), for keys at full level and for the
// indicators: 796 / (19 x 1440) = 2.91 % on-time, stock's maximum.
#define LED_VALUE_MAX 796

// Values for the multiplex: keys R, G, B (0-LED_VALUE_MAX); indicators, bit 0 R,
// 1 G, 2 B. Write only with the interrupts off.
extern volatile __xdata uint16_t k656_key_val[3];
extern volatile uint8_t          k656_ind_c4r5;  // R Caps, G Num, B battery 4
extern volatile uint8_t          k656_ind_c14r2; // connection R, G, B
extern volatile uint8_t          k656_ind_c14r3; // R battery 2, G battery 3, B battery 1

void k656_leds_init(void); // from indicators_init()
void k656_leds_task(void); // main loop (kb_update())

// Fn + numpad: colour 0-8 (numpad 1-9), brightness one level up / down (0-4).
void k656_backlight_colour(uint8_t n);
void k656_backlight_step(bool up);

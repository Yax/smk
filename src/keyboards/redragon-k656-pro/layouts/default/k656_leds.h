#pragma once

// LEDs of the `default` image: the multiplex (indicators.c), and the backlight
// effects and indicators (k656_leds.c).

#include <stdint.h>
#include <stdbool.h>

// Longest pulse in PWM counts (1/6 us), for keys at full level and for the
// indicators: 796 / (19 x 1440) = 2.91 % on-time, stock's maximum.
#define LED_VALUE_MAX 796

// PWM counts R, G, B of one LED position (clamped to LED_VALUE_MAX). Main loop only.
void k656_led_write(uint8_t col, uint8_t row, const __xdata uint16_t *val);

void k656_leds_init(void); // from indicators_init()
void k656_leds_task(void); // main loop (kb_update())

// LED keys (Fn + numpad, layout.c). Each one is saved to flash after 5 s.
void k656_led_effect(uint8_t fx); // led_effect_t; also turns the LEDs on
void k656_led_toggle(void);       // off / back to the last effect
void k656_led_level(bool up);     // brightness 0-4
void k656_led_hue(bool up);       // solid colour: 15 hues and white, wrapping
void k656_led_speed(bool up);     // animation speed 0-4

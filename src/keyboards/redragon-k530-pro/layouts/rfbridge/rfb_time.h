#pragma once

#include <stdint.h>

// RF bridge time base: the PWM2 bank as a 16-bit timer (no pin output,
// datasheet 8.2.1 note 2), one interrupt every 10 ms: 24 MHz / 64 / 3750.
// It runs whatever the main loop, the LED tick (timer 2) or the link do: a
// burst with interrupts off (at most a few ms) only delays the interrupt,
// its flag stays pending, so no 10 ms step is lost.

#define RFB_TIME_STEP_MS 10

// Counter of 10 ms steps since rfb_time_init(); wraps every 655.36 s.
extern volatile __data uint16_t rfb_time_10ms;

void rfb_time_init(void);

// rfb_time_10ms, read consistently (both bytes of the same value).
uint16_t rfb_time_now(void);

// 32-bit time base: rfb_time_10ms plus a high word the ISR increments when
// rfb_time_10ms wraps (about 497 days of awake time).
uint32_t rfb_time_now32(void);

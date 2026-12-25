#pragma once

#include "kbdef.h"
#include <stdint.h>

// Clock of the board, one count per tick of its realtime interrupt.
//
// Built only for a board that sets TIMER_TICK_US in kbdef.h: the time from one
// timer_tick() to the next in us. Main loop only, but for timer_tick().
//
// The count has 16 bits and wraps (after about 63 s with a tick of 960 us), and
// it stands still while the tick is paused. For a longer time, latch the first
// timeout or count steps (sleep.c).

#ifdef TIMER_TICK_US

extern volatile uint16_t timer_ticks; // read it with timer_read()

// In the tick interrupt. A macro: no call from an interrupt.
#    define timer_tick() (timer_ticks++)

uint16_t timer_read(void);

// Ticks since `mark`, an earlier timer_read().
#    define timer_elapsed(mark) ((uint16_t)(timer_read() - (mark)))

// ms to ticks, rounded; for constants. At most half the range of the count.
#    define TIMER_TICKS(ms) ((uint16_t)(((ms) * 1000UL + TIMER_TICK_US / 2) / TIMER_TICK_US))

#else

#    define timer_tick() ((void)0)

#endif

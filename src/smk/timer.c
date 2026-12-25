#include "timer.h"

#ifndef TIMER_TICK_US
typedef int timer_disabled_placeholder_t;
#else

volatile uint16_t timer_ticks;

// The interrupt may come between the two byte reads.
uint16_t timer_read(void)
{
    uint16_t t;
    __critical
    {
        t = timer_ticks;
    }
    return t;
}

#endif // TIMER_TICK_US

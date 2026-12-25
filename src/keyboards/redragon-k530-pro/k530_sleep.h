#pragma once

#include <stdint.h>

// Wake record of the wireless idle sleep (user_sleep.c), read by the state dump.
typedef struct {
    uint8_t count; // sleeps since boot, wraps; written last after a wake
    uint8_t wake;  // power_last_wake() of the last sleep
} k530_sleep_state_t;

#ifdef K530_FULL_IMAGE
extern __xdata k530_sleep_state_t k530_sleep_state;
#endif

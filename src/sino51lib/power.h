#pragma once

#include <stdint.h>

typedef enum {
    POWERDOWN_KEEP_USB_ALIVE,
    POWERDOWN_RELEASE_USB,
} powerdown_mode_t;

// power_last_wake() bit.
#define POWER_WAKE_INT4 0x01

// the caller must arm a wake source first or the core never comes back.
void power_enter_powerdown(powerdown_mode_t mode);

// what woke the last power_enter_powerdown(); 0 when it was not INT4.
uint8_t power_last_wake(void);

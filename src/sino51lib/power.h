#pragma once

#include <stdbool.h>
#include <stdint.h>

typedef enum {
    POWERDOWN_KEEP_USB_ALIVE,
    POWERDOWN_RELEASE_USB,
} powerdown_mode_t;

// power_last_wake() bits. usb.c reports the USB ones in usb_wake_events.
#define POWER_WAKE_INT4       0x01
#define POWER_WAKE_USB_RESUME 0x02
#define POWER_WAKE_USB_RESET  0x04
#define POWER_WAKE_USB_PLUG   0x08

// the caller must arm a wake source first or the core never comes back.
void power_enter_powerdown(powerdown_mode_t mode);

// what woke the last power_enter_powerdown(); 0 when no known source did (a D+/D- glitch).
uint8_t power_last_wake(void);

// keep the 24 MHz RC (CLKCON.HFON) running through a USB-alive sleep, as the stock firmware does. Default off.
void power_set_usb_sleep_hfon(bool keep);

// drive D+/D- low through a USB-released sleep, as the stock firmware does. Default off.
void power_set_release_usb_pins_low(bool low);

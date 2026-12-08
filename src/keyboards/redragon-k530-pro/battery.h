#pragma once

#include <stdbool.h>
#include <stdint.h>

// Battery level (battery.c, `default` image). The LPD measures VUSB, and with
// the boost off VUSB is the battery through a bypass. A reading takes about
// 4 ms and needs the LEDs dark; with cable power VUSB is the cable, so there
// is no reading.

extern uint8_t bat_last_k; // the last reading (LPD level); 0xFF = none since power-on

// One reading, on battery only, with the LEDs already dark. Returns the LPD
// level k: VUSB is in 2.40 V + 0.15 V x k .. + 0.15 V.
uint8_t battery_read(void);

// A reading as soon as the LEDs are free (after a wake from sleep).
void battery_read_request(void);

// Low-battery mode: on after a reading at or below BAT_LOW_K on battery, off
// only on cable power.
bool battery_low(void);

// Main loop: low-battery mode off on cable power; a reading at the start on
// battery, when the cable power goes away, and on request.
void battery_task(void);

// LED side (indicators.c).
bool indicators_battery_busy(void);       // the bar or a dark reading owns the LEDs
void indicators_battery_dark(void);       // LEDs dark until the boost has settled after a reading
void indicators_battery_low(bool low);    // show low-battery mode

#pragma once

#include <stdint.h>
#include <stdbool.h>
#include "rfbridge_proto.h"

// RF bridge: LED drain (rfbridge_proto.h LEDS), on the default layout's
// RGB matrix driver. Off at boot (no tick, PWMs not started).
//
// Power gate (safety rule): on battery (cable bit P7.5 = 0) the LEDs may be
// lit only while P7.6 = 1 (boost on) and has been 1 for at least
// BOOST_SETTLE_MS. The LEDs are sourced from MCU pins at VUSB: with P7.6 = 0
// on battery VUSB is the bare battery (bypass), and a starting boost sags.
// With cable power (P7.5 = 1) VUSB is USB 5 V: no gate.

#ifndef BOOST_SETTLE_MS
#define BOOST_SETTLE_MS 50
#endif

// Gate states (rfb_leds_pwr)
#define RFB_PWR_DOWN     0 // battery, P7.6 = 0 (also the boot state): dark
#define RFB_PWR_SETTLING 1 // battery, P7.6 = 1 for less than BOOST_SETTLE_MS: dark
#define RFB_PWR_OK       2 // battery, P7.6 = 1 settled: may light
#define RFB_PWR_CABLE    3 // cable power: may light

// Written by the main loop (in rfb_leds_power, interrupts off) and by the
// 10 ms time base ISR guard (rfb_time.c), which forces DOWN and dark if the
// cable bit is 0 while P7.6 is 0 (cable pulled during a long op).
extern volatile __data uint8_t rfb_leds_pwr;
extern volatile __data uint8_t rfb_leds_p76; // P7.6 level last driven

bool rfb_leds_on(void);

// After a K530 sleep on battery (k530_sleep_state.count changed): gate DOWN
// and dark. Call with interrupts off; the tick ISR runs the same check.
void rfb_leds_sleep_check(void);

// Called once from rfbridge_task's first pass: LED effect off in RAM (the
// settings sector may hold another image's effect; nothing is written).
void rfb_leds_init(void);

// LEDS op; p = params p0..p4. Writes RFB_LEDS_LEN bytes to out on OK.
// ON while on battery with P76 mode LOW gives RFB_ST_POWER (nothing changes).
uint8_t rfb_leds_op(const __xdata uint8_t *p, __xdata uint8_t *out);

// TLOG probe: LEDs dark (true) or back (false) while the drain is on; the
// tick and the frame buffer keep running. Does nothing while off. Back means
// back once the power gate allows it.
void rfb_leds_blank(bool blank);

// Power gate input. rfb_p76_apply() calls it with interrupts off, with the
// cable bit and the P7.6 level it is about to drive, BEFORE it writes the
// pin: going dark happens before P7.6 drops.
void rfb_leds_power(bool cable, uint8_t p76);

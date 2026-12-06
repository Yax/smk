#pragma once

#include <stdint.h>

// K530 Pro sleep settings and wake record (user_sleep.c). Both live in XRAM at
// fixed .map symbols so a test bench (the rfbridge image) can set the options
// and read what happened. Only built with K530_SLEEP_USB or K530_SLEEP_RF.

#define K530_SLEEP_ALLOW_USB 0x01
#define K530_SLEEP_ALLOW_RF  0x02
#define K530_SLEEP_FORCE_RF  0x04 // RF sleep whatever the cable (needs K530_SLEEP_RF)

#define K530_RF_BEFORE_NONE   0
#define K530_RF_BEFORE_0B     1
#define K530_RF_AFTER_NONE    0
#define K530_RF_AFTER_MOT_LOW 1
#define K530_RF_AFTER_0B      2
#define K530_RF_AFTER_0C      3

typedef struct {
    uint8_t allow;           // K530_SLEEP_ALLOW_* | FORCE_RF
    uint8_t usb_hfon;        // 1: 24 MHz RC stays on in USB sleep (stock)
    uint8_t int4_trig_usb;   // EXTINT4_TRIG_*
    uint8_t int4_trig_rf;    // EXTINT4_TRIG_*
    uint8_t int4_p70;        // 1: IENC 0xF3 (rows + P7.0, stock); 0: 0xF2
    uint8_t rf_before;       // K530_RF_BEFORE_*
    uint8_t rf_after;        // K530_RF_AFTER_* (after RF sleep only)
    uint8_t rf_usb_pins_low; // 1: D+/D- driven low in RF sleep (stock)
    uint8_t k1a_pullup_off;  // 1: P1.0 pull-up off in sleep (stock leaves it on)
} k530_sleep_cfg_t;

typedef struct {
    uint8_t count; // sleeps since boot, wraps; written last after a wake
    uint8_t mode;  // USER_SLEEP_USB or USER_SLEEP_RF of the last sleep
    uint8_t wake;  // power_last_wake() of the last sleep
    uint8_t rows;  // read first in user_sleep_wake: bit r = smk row r level (0 = a key on that row)
    uint8_t pins;  // after wake: bit0 P7.5, bit1 P7.6, bit2 K1a P1.0, bit3 K1b P5.6
} k530_sleep_state_t;

#if defined(K530_SLEEP_USB) || defined(K530_SLEEP_RF)
extern __xdata k530_sleep_cfg_t   k530_sleep_cfg;
extern __xdata k530_sleep_state_t k530_sleep_state;
#endif

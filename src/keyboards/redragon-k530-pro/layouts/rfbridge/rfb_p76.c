#include "rfb_p76.h"
#include "rfb_leds.h"
#include "rfbridge.h"
#include "kbdef.h"

// P7.6 control. kb_update_switches() calls rfb_p76_apply() at the top of
// every main loop pass, so the pin is written in one place only (no glitch
// between a mirror write and an override).
//
// Safety: PULSE ends by itself (firmware ticks, no host needed). A reset of
// any kind (brown-out included) restarts in MIRROR: user_init sets the P7.6
// latch high, then the first main loop pass mirrors !P7.5.

static __xdata struct {
    uint8_t  mode;
    uint8_t  low, period, count_left, tick;
    uint16_t done;
    uint8_t  level;
} p76 = {RFB_P76_MIRROR, 0, 0, 0, 0, 0, 1};

static uint8_t mirror_level(void)
{
    // P7 read as a byte, as kb.c (the simulator models P7.5 for byte reads only)
    return (P7 & CABLE_DETECT_P7_5) ? 0 : 1;
}

static __xdata bool force_low;

void rfb_p76_force_low(bool on)
{
    force_low = on;
    rfb_p76_apply();
}

void rfb_p76_apply(void)
{
    uint8_t lvl;

    // One P7 read, the gate and the pin write with interrupts off: the time
    // base ISR guard (rfb_time.c) never sees a half-updated state. The gate
    // goes dark before P7.6 drops.
    __critical
    {
        uint8_t cable = (P7 & CABLE_DETECT_P7_5) ? 1 : 0;

        rfb_leds_sleep_check(); // a sleep since the last pass restarts the settle wait

        if (force_low || p76.mode == RFB_P76_LOW) {
            lvl = 0;
        } else if (p76.mode == RFB_P76_HIGH) {
            lvl = 1;
        } else if (p76.mode == RFB_P76_PULSE && p76.tick < p76.low) {
            lvl = 0;
        } else {
            lvl = !cable;
        }
        rfb_leds_power(cable, lvl);
        LDO_CTRL  = lvl;
        p76.level = lvl;
    }
}

uint8_t rfb_p76_mode(void)
{
    return p76.mode;
}

uint8_t rfb_p76_level(void)
{
    return p76.level;
}

bool rfb_p76_timed(void)
{
    return p76.mode == RFB_P76_PULSE;
}

void rfb_p76_tick(void)
{
    if (p76.mode != RFB_P76_PULSE) {
        return;
    }
    // A single pulse (period 0) ends with its low phase.
    uint8_t end = p76.period ? p76.period : p76.low;
    if (++p76.tick >= end) {
        p76.tick = 0;
        if (p76.done != 0xFFFF) {
            p76.done++;
        }
        if (p76.count_left != 0 && --p76.count_left == 0) {
            p76.mode = RFB_P76_MIRROR;
        }
    }
    rfb_p76_apply();
}

uint8_t rfb_p76_op(const __xdata uint8_t *p, __xdata uint8_t *out)
{
    uint8_t mode = p[0];

    if (mode == RFB_P76_PULSE) {
        uint8_t low = p[1], period = p[2], count = p[3];
        if (low == 0 || (period != 0 && period <= low) || (period == 0 && count != 1)) {
            return RFB_ST_BAD_ARG;
        }
        p76.low        = low;
        p76.period     = period;
        p76.count_left = count;
        p76.tick       = 0;
        p76.done       = 0;
        rfb_pace_reset(); // the first low phase is a whole tick
    } else if (mode > RFB_P76_MIRROR && mode != RFB_P76_READ) {
        return RFB_ST_BAD_ARG;
    }
    if (mode != RFB_P76_READ) {
        p76.mode = mode;
        rfb_p76_apply();
    }
    out[0] = p76.mode;
    out[1] = p76.level;
    out[2] = mirror_level() ? 0 : 1; // cable (P7.5)
    out[3] = p76.low;
    out[4] = p76.period;
    out[5] = p76.count_left;
    out[6] = (uint8_t)p76.done;
    out[7] = (uint8_t)(p76.done >> 8);
    out[8] = p76.tick;
    return RFB_ST_OK;
}

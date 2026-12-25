#include "k656_leds.h"
#include "k656_wireless.h"
#include "kbdef.h"
#include "keyboard.h"
#include <stdint.h>
#include <stdbool.h>

// Backlight: all key LEDs in one colour. Value = colour byte x level (0-4), as
// stock, scaled so that 255 x 4 gives LED_VALUE_MAX. After reset: white, level 4.
// Nothing is saved.
//
// Indicators as stock (re/k656/NOTES.md 13), one pass each 10 ms. Left out:
// the start animation, the Caps / Num acknowledge blinks, record mode, BT2 /
// BT3, and the "level 0 for 2 s" sleep rule (no sleep here: low battery stays
// in the low-battery state).

#define LEVEL_MAX     4
#define LEVEL_DEFAULT 4

#define TICKS_PER_PASS K656_TICKS(10) // one pass: 10 counts = 9.6 ms

// Byte x level (at most 1020) to PWM counts, in 16 bits: 1020 -> 796.
#define VALUE_FULL 1020
#define VALUE_CUT  56 // of 255
#define VALUE(x)   (uint16_t)((x) - (uint16_t)((x) * VALUE_CUT) / 255)
_Static_assert(VALUE_FULL * (unsigned long)VALUE_CUT <= 65535UL, "VALUE() overflows 16 bits");
_Static_assert(VALUE_FULL - VALUE_FULL * (unsigned long)VALUE_CUT / 255 == LED_VALUE_MAX, "full level is not LED_VALUE_MAX");

#define CABLE_EQUAL   20 // passes: 200 ms (stock 0x0181)
#define CHARGE_EQUAL  30 // passes: 300 ms (stock 0x01CC)
#define LOW_PASSES    16 // level < 3 for 160 ms: battery_low (stock 0x22D8)
#define LOW_TOGGLE    16 // red blink, toggle each 160 ms
#define FILL_STEP     20 // charging fill, one step each 200 ms
#define BLINK_STATE_1 10 // link state 1: toggle each 100 ms
#define BLINK_STATE_2 25 // link state 2: toggle each 250 ms

#define R 1
#define G 2
#define B 4

// Fn + numpad 1-9 (stock-like palette plus orange and purple).
static const uint8_t __code palette[9][3] = {
    {255, 0, 0},     // 1 red
    {0, 255, 0},     // 2 green
    {0, 0, 255},     // 3 blue
    {255, 255, 0},   // 4 yellow
    {0, 255, 255},   // 5 cyan
    {255, 0, 255},   // 6 magenta
    {255, 255, 255}, // 7 white
    {255, 128, 0},   // 8 orange
    {128, 0, 255},   // 9 purple
};

static uint8_t level, colour;
static bool    dark; // backlight forced off (low battery)

static uint16_t pass_mark;
static bool     cable, charging;
static uint8_t  cable_equal, charge_equal;
static bool     battery_low;
static uint8_t  low_count;
static uint8_t  fill_n, fill_count;
static bool     fill_hold;
static uint8_t  blink_count;
static bool     blink_on;
static uint8_t  conn_bits;

static uint16_t ticks_now(void)
{
    uint16_t t;
    __critical
    {
        t = k656_ticks;
    }
    return t;
}

static void backlight_apply(void)
{
    uint16_t v[3];

    for (uint8_t c = 0; c < 3; c++) {
        const uint16_t x = (uint16_t)palette[colour][c] * level;
        v[c]             = dark ? 0 : VALUE(x);
    }
    __critical
    {
        k656_key_val[0] = v[0];
        k656_key_val[1] = v[1];
        k656_key_val[2] = v[2];
    }
}

void k656_backlight_colour(uint8_t n)
{
    if (n < 9) {
        colour = n;
        backlight_apply();
    }
}

void k656_backlight_step(bool up)
{
    if (up) {
        if (level < LEVEL_MAX) {
            level++;
        }
    } else if (level) {
        level--;
    }
    backlight_apply();
}

void k656_leds_init(void)
{
    level        = LEVEL_DEFAULT;
    colour       = 6; // white
    dark         = false;
    pass_mark    = 0;
    cable        = P4 & CABLE_DETECT_P4_4;
    charging     = !(P7 & CHARGE_STATUS_P7_7);
    cable_equal  = 0;
    charge_equal = 0;
    battery_low  = false;
    low_count    = 0;
    fill_n       = 1;
    fill_count   = 0;
    fill_hold    = false;
    blink_count  = 0;
    blink_on     = false;
    conn_bits    = 0;
    backlight_apply();
}

// A new level after `equal` equal passes (both directions).
static bool filter(bool now, bool *state, uint8_t *count, uint8_t equal)
{
    if (now == *state) {
        *count = 0;
        return false;
    }
    if (++*count < equal) {
        return false;
    }
    *count = 0;
    *state = now;
    return true;
}

static uint8_t fill_start(uint8_t lvl)
{
    return lvl < 3 ? 1 : lvl < 6 ? 2 : lvl < 9 ? 3 : 4;
}

// Battery LEDs 1-4: c14 R3 B, c14 R3 R, c14 R3 G, c4 R5 B.
static void battery_show(uint8_t n, uint8_t *c14r3, uint8_t *c4r5)
{
    *c14r3 = (n >= 1 ? B : 0) | (n >= 2 ? R : 0) | (n >= 3 ? G : 0);
    *c4r5  = n >= 4 ? B : 0;
}

static uint8_t blink(uint8_t toggle)
{
    if (++blink_count >= toggle) {
        blink_count = 0;
        blink_on    = !blink_on;
    }
    return blink_on;
}

static void pass(void)
{
    const uint8_t lvl  = k656_wireless_battery();
    const uint8_t mode = k656_wireless_mode();
    uint8_t       n    = 0;
    uint8_t       c14r3, c4r5;

    if (filter(P4 & CABLE_DETECT_P4_4, &cable, &cable_equal, CABLE_EQUAL) && cable) {
        fill_n     = 1; // stock: the first cycle starts at one LED
        fill_count = 0;
        fill_hold  = false;
    }
    filter(!(P7 & CHARGE_STATUS_P7_7), &charging, &charge_equal, CHARGE_EQUAL);

    // Battery LEDs.
    if (cable && charging) {
        if (++fill_count >= FILL_STEP) {
            fill_count = 0;
            if (fill_n < 4) {
                fill_n++;
            } else if (!fill_hold) {
                fill_hold = true;
            } else {
                fill_hold = false;
                fill_n    = lvl == K656_BATTERY_UNKNOWN ? 4 : fill_start(lvl);
            }
        }
        n = fill_n;
    } else if (cable) {
        n = 4;
    } else if (lvl != K656_BATTERY_UNKNOWN) {
        n = lvl < 3 ? 1 : lvl < 6 ? 2 : lvl < 8 ? 3 : 4;
    }

    // Low battery: latched until the cable is in.
    if (cable) {
        battery_low = false;
        low_count   = 0;
    } else if (!battery_low && lvl != K656_BATTERY_UNKNOWN && lvl < 3) {
        if (++low_count >= LOW_PASSES) {
            battery_low = true;
        }
    } else {
        low_count = 0;
    }
    if (dark != battery_low) {
        dark = battery_low;
        backlight_apply();
    }

    // Connection LED.
    if (battery_low) {
        conn_bits = blink(LOW_TOGGLE) ? R : 0;
    } else if (mode == K656_MODE_USB) {
        conn_bits = !cable ? 0 : charging ? R : G;
    } else {
        const uint8_t colour_bits = mode == K656_MODE_24G ? (R | G) : B;
        switch (k656_wireless_link_state()) {
            case 1:
                conn_bits = blink(BLINK_STATE_1) ? colour_bits : 0;
                break;
            case 2:
                conn_bits = blink(BLINK_STATE_2) ? colour_bits : 0;
                break;
            case 3:
                conn_bits = (cable && charging) ? R : colour_bits;
                break;
            default:
                break; // state 0: unchanged, as stock
        }
    }

    // Caps and Num: the host's state of the link in use.
    const uint8_t host = mode == K656_MODE_USB ? keyboard_state.led_state : k656_wireless_host_leds();

    battery_show(n, &c14r3, &c4r5);
    c4r5 |= (host & 2 ? R : 0) | (host & 1 ? G : 0);

    __critical
    {
        k656_ind_c4r5  = c4r5;
        k656_ind_c14r2 = conn_bits;
        k656_ind_c14r3 = c14r3;
    }
}

void k656_leds_task(void)
{
    const uint16_t t = ticks_now();

    if ((uint16_t)(t - pass_mark) >= TICKS_PER_PASS) {
        pass_mark = t;
        pass();
    }
}

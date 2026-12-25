#include "k656_status_leds.h"
#include "k656_backlight.h"
#include "k656_tick.h"
#include "k656_wireless.h"
#include "kbdef.h"
#include "indicators.h"
#include "keyboard.h"
#include "timer.h"
#include <stdint.h>
#include <stdbool.h>

// Status LEDs as stock (re/k656/NOTES.md 13), one pass each 10 ms. Left out:
// the start animation, the Caps / Num acknowledge blinks, record mode, and the
// "level 0 for 2 s" sleep rule (low battery stays in the low-battery state).

#define TICKS_PER_PASS TIMER_TICKS(10) // one pass: 10 counts = 9.6 ms

#define CABLE_EQUAL   20 // passes: 200 ms (stock 0x0181)
#define CHARGE_EQUAL  30 // passes: 300 ms (stock 0x01CC)
#define LOW_PASSES    16 // level < 3 for 160 ms: battery_low (stock 0x22D8)
#define LOW_TOGGLE    16 // red blink, toggle each 160 ms
#define FILL_STEP     20 // charging fill, one step each 200 ms
#define BLINK_PAIRING 10 // pairing started by key: toggle each 100 ms (stock's rate for link state 1)
#define BLINK_SEARCH  25 // not connected: toggle each 250 ms (stock's rate for link state 2)

#define R 1
#define G 2
#define B 4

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

// A status LED position: each colour off or at the full value.
static void status_led_write(uint8_t col, uint8_t row, uint8_t bits)
{
    static __xdata uint16_t v[3];

    v[0] = bits & R ? LED_VALUE_MAX : 0;
    v[1] = bits & G ? LED_VALUE_MAX : 0;
    v[2] = bits & B ? LED_VALUE_MAX : 0;
    k656_led_write(col, row, v);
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

// Battery level (0-15) to LEDs 1-4. Stock has two tables that differ in the limit
// of the third LED (NOTES 13), kept here as they are.

// Without the cable: the LEDs that show the level (stock 0x2315-0x238F, 0x234E).
static uint8_t level_leds(uint8_t lvl)
{
    return lvl < 3 ? 1 : lvl < 6 ? 2 : lvl < 8 ? 3 : 4;
}

// While charging: the first step of a fill cycle (stock 0x2227-0x225C, 0x2249).
static uint8_t fill_start(uint8_t lvl)
{
    return lvl < 3 ? 1 : lvl < 6 ? 2 : lvl < 9 ? 3 : 4;
}

// `n` battery LEDs on: B, R, G of the battery position, B of the lock position.
static void battery_bits(uint8_t n, uint8_t *batt_bits, uint8_t *lock_bits)
{
    *batt_bits = (n >= 1 ? B : 0) | (n >= 2 ? R : 0) | (n >= 3 ? G : 0);
    *lock_bits = n >= 4 ? B : 0;
}

static uint8_t blink(uint8_t toggle)
{
    if (++blink_count >= toggle) {
        blink_count = 0;
        blink_on    = !blink_on;
    }
    return blink_on;
}

// Cable and charger, filtered.
static void cable_charge_update(void)
{
    if (filter(P4 & CABLE_DETECT_P4_4, &cable, &cable_equal, CABLE_EQUAL) && cable) {
        fill_n     = 1; // stock: the first cycle starts at one LED
        fill_count = 0;
        fill_hold  = false;
    }
    filter(!(P7 & CHARGE_STATUS_P7_7), &charging, &charge_equal, CHARGE_EQUAL);
}

// The number of battery LEDs that are on (0-4). Each call is one step of the
// charging fill: once per pass.
static uint8_t battery_leds(uint8_t lvl)
{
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
        return fill_n;
    }
    if (cable) {
        return 4;
    }
    return lvl == K656_BATTERY_UNKNOWN ? 0 : level_leds(lvl);
}

// Low battery: latched until the cable is in. It turns the backlight off.
static void low_battery_update(uint8_t lvl)
{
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
    k656_backlight_force_off(battery_low);
}

// Connection LED: low battery, then the cable (USB mode), then the radio link.
static void conn_led_update(uint8_t mode)
{
    if (battery_low) {
        conn_bits = blink(LOW_TOGGLE) ? R : 0;
    } else if (mode == K656_MODE_USB) {
        conn_bits = !cable ? 0 : charging ? R : G;
    } else {
        // Link colours as stock: 2.4G yellow, BT1 blue, BT2 cyan, BT3 pink.
        const uint8_t slot        = k656_wireless_bt_slot();
        const uint8_t colour_bits = mode == K656_MODE_24G ? (R | G) : slot == 2 ? (G | B) : slot == 3 ? (R | B) : B;
        switch (k656_wireless_link_state()) {
            case K656_LINK_STATE_PAIRING_OR_SEARCH:
            case K656_LINK_STATE_SEARCHING:
                // Not as stock (fast in state 1, slow in state 2): the module reports state 1
                // both while it looks for its host and while it pairs.
                conn_bits = blink(k656_wireless_pairing() ? BLINK_PAIRING : BLINK_SEARCH) ? colour_bits : 0;
                break;
            case K656_LINK_STATE_CONNECTED:
                conn_bits = (cable && charging) ? R : colour_bits;
                break;
            default:
                break; // K656_LINK_STATE_NONE: unchanged, as stock
        }
    }
}

// Caps and Num: the host's state of the link in use.
static uint8_t lock_led_bits(uint8_t mode)
{
    const uint8_t host = mode == K656_MODE_USB ? keyboard_state.led_state : k656_wireless_host_leds();

    return (host & HOST_LED_CAPS ? R : 0) | (host & HOST_LED_NUM ? G : 0);
}

// One pass. The order matters: the later parts use what the earlier ones set.
static void status_pass(void)
{
    const uint8_t lvl  = k656_wireless_battery();
    const uint8_t mode = k656_wireless_mode();
    uint8_t       batt_bits, lock_bits;

    cable_charge_update();
    battery_bits(battery_leds(lvl), &batt_bits, &lock_bits);
    low_battery_update(lvl);
    conn_led_update(mode);
    lock_bits |= lock_led_bits(mode);

    status_led_write(LED_LOCK_COL, LED_LOCK_ROW, lock_bits);
    status_led_write(LED_CONN_COL, LED_CONN_ROW, conn_bits);
    status_led_write(LED_BATT_COL, LED_BATT_ROW, batt_bits);
}

void k656_status_leds_task(void)
{
    const uint16_t t = timer_read();

    if ((uint16_t)(t - pass_mark) >= TICKS_PER_PASS) {
        pass_mark = t;
        status_pass();
    }
}

static void status_leds_init(void)
{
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
}

// main.c, once at boot, before the tick starts: the LEDs of the whole image.
void indicators_init()
{
    k656_leds_clear();
    k656_backlight_init();
    status_leds_init();
}

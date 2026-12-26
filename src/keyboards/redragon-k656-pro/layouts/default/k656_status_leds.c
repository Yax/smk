#include "k656_status_leds.h"
#include "k656_backlight.h"
#include "k656_led_frame.h"
#include "k656_wireless.h"
#include "kbdef.h"
#include "keyboard.h"
#include "timer.h"
#include <stdint.h>
#include <stdbool.h>

// Status LEDs as stock (re/k656/NOTES.md 13), one pass each 10 ms. Left out:
// the start animation, the Caps / Num acknowledge blinks, record mode, and the
// "level 0 for 2 s" sleep rule (low battery stays in the low-battery state).
// Not as stock: charging shows on the battery LEDs (the top one breathes; stock
// runs a fill that stands still from level 9 up), and the connection LED never
// turns red for it, so it always shows the link.

#define TICKS_PER_PASS TIMER_TICKS(10) // one pass: 10 counts = 9.6 ms

#define CABLE_EQUAL   20 // passes: 200 ms (stock 0x0181)
#define CHARGE_EQUAL  30 // passes: 300 ms (stock 0x01CC)
#define LOW_PASSES    16 // level < 3 for 160 ms: battery_low (stock 0x22D8)
#define LOW_TOGGLE    16 // red blink, toggle each 160 ms
#define BREATH_HALF   100 // charging: the top battery LED rises for 1 s and falls for 1 s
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
static uint8_t  batt_n;   // battery LEDs shown (0-4)
static uint16_t batt_top; // value of the highest one; the ones below it are full
static uint8_t  breath_step;
static uint8_t  blink_count;
static bool     blink_on;
static uint8_t  conn_bits;

static __xdata uint16_t led_val[3]; // R, G, B of the position that is written

#define ON(c) ((c) ? LED_VALUE_MAX : 0)

// A new level after `equal` equal passes (both directions).
static void filter(bool now, bool *state, uint8_t *count, uint8_t equal)
{
    if (now == *state) {
        *count = 0;
    } else if (++*count >= equal) {
        *count = 0;
        *state = now;
    }
}

// Battery level (0-15) to LEDs 1-4. Stock has two tables that differ in the limit
// of the third LED (NOTES 13), kept here as they are.

// Without the cable: the LEDs that show the level (stock 0x2315-0x238F, 0x234E).
static uint8_t level_leds(uint8_t lvl)
{
    return lvl < 3 ? 1 : lvl < 6 ? 2 : lvl < 8 ? 3 : 4;
}

// While charging (stock: the first step of its fill, 0x2227-0x225C, 0x2249).
static uint8_t charging_leds(uint8_t lvl)
{
    return lvl < 3 ? 1 : lvl < 6 ? 2 : lvl < 9 ? 3 : 4;
}

// One step of the breath, once per pass: 0 to LED_VALUE_MAX and back. The square
// makes the rise look even.
static uint16_t breath_value(void)
{
    uint8_t p;

    if (++breath_step >= 2 * BREATH_HALF) {
        breath_step = 0;
    }
    p = breath_step < BREATH_HALF ? breath_step : 2 * BREATH_HALF - breath_step;
    return (uint16_t)((uint32_t)p * p * LED_VALUE_MAX / (BREATH_HALF * BREATH_HALF));
}

// Battery LED `led` (1-4).
static uint16_t battery_led_value(uint8_t led)
{
    return led < batt_n ? LED_VALUE_MAX : led == batt_n ? batt_top : 0;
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
    filter(CABLE_DETECT, &cable, &cable_equal, CABLE_EQUAL);
    filter(!CHARGE_STATUS, &charging, &charge_equal, CHARGE_EQUAL);
}

// The battery LEDs. Charging: the level, and its top LED breathes. Cable in and
// full: all four. No cable: the level.
static void battery_update(uint8_t lvl)
{
    batt_top = LED_VALUE_MAX;
    if (cable && charging) {
        batt_n   = lvl == K656_BATTERY_UNKNOWN ? 4 : charging_leds(lvl);
        batt_top = breath_value();
    } else if (cable) {
        batt_n = 4;
    } else {
        batt_n = lvl == K656_BATTERY_UNKNOWN ? 0 : level_leds(lvl);
    }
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

// Connection LED: low battery, then the cable (USB mode: green), then the radio link.
static void conn_led_update(uint8_t mode)
{
    if (battery_low) {
        conn_bits = blink(LOW_TOGGLE) ? R : 0;
    } else if (mode == K656_MODE_USB) {
        conn_bits = cable ? G : 0;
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
                conn_bits = colour_bits;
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
    uint8_t       lock_bits;

    cable_charge_update();
    battery_update(lvl);
    low_battery_update(lvl);
    conn_led_update(mode);
    lock_bits = lock_led_bits(mode);

    // Lock position: R Caps, G Num, B battery 4.
    led_val[0] = ON(lock_bits & R);
    led_val[1] = ON(lock_bits & G);
    led_val[2] = battery_led_value(4);
    k656_led_write(LED_LOCK_COL, LED_LOCK_ROW, led_val);

    led_val[0] = ON(conn_bits & R);
    led_val[1] = ON(conn_bits & G);
    led_val[2] = ON(conn_bits & B);
    k656_led_write(LED_CONN_COL, LED_CONN_ROW, led_val);

    // Battery position: R battery 2, G battery 3, B battery 1.
    led_val[0] = battery_led_value(2);
    led_val[1] = battery_led_value(3);
    led_val[2] = battery_led_value(1);
    k656_led_write(LED_BATT_COL, LED_BATT_ROW, led_val);
}

void k656_status_leds_task(void)
{
    const uint16_t t = timer_read();

    if ((uint16_t)(t - pass_mark) >= TICKS_PER_PASS) {
        pass_mark = t;
        status_pass();
    }
}

void k656_status_leds_init(void)
{
    cable    = CABLE_DETECT;
    charging = !CHARGE_STATUS;
}

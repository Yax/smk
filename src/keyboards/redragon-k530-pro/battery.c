#include "battery.h"
#include "kbdef.h"
#include "delay.h"

#define BAT_BLANK_MS      2   // boost off before the first LPD read
#define BAT_LPD_LEVELS    16
#define BAT_LPD_SETTLE_US 100 // datasheet 8.6: 20 us after enable, 2 us after a level switch, 30-60 us debounce

// 3.45-3.60 V. With all LEDs at full this level first showed when the BK3632
// reported about 75 %, with about 65 % of the discharge time left. (Level 6,
// 3.15-3.30 V, was about the last quarter of the time.) The voltage comes back
// up when the LEDs go dark, so only cable power ends low-battery mode.
#define BAT_LOW_K 8

uint8_t bat_last_k = 0xFF;

static bool low;
static bool read_due;
static bool cable_seen = true; // true, so a start on battery reads at once

// Test hook: the tests patch it to force LPDF (the simulator has no detector).
bool battery_lpd_below(void)
{
    return (LPDCON & _LPDF) != 0;
}

// The lowest LPD level VUSB is below; BAT_LPD_LEVELS if above them all.
static uint8_t battery_lpd_k(void)
{
    uint8_t k;

    ELPD   = 0;      // polled, never an interrupt
    LPDCON = _LPDEN; // enable; LPDIF cleared
    for (k = 0; k < BAT_LPD_LEVELS; k++) {
        LPDSEL = k;
        delay_us(BAT_LPD_SETTLE_US);
        if (battery_lpd_below()) {
            break;
        }
        LPDCON = _LPDEN;
    }
    LPDCON = 0; // off again, as stock
    LPDSEL = 0;
    return k;
}

uint8_t battery_read(void)
{
    BOOST_EN = 0; // boost off: VUSB = battery through the bypass
    delay_ms(BAT_BLANK_MS);
    const uint8_t k = battery_lpd_k();
    K530_BOOST_UPDATE();

    bat_last_k = k;
    if (k <= BAT_LOW_K && !low) {
        low = true;
        indicators_battery_low(true);
    }
    return k;
}

void battery_read_request(void)
{
    read_due = true;
}

bool battery_low(void)
{
    return low;
}

void battery_task(void)
{
    const bool cable = K530_CABLE_POWER();

    if (low && cable) {
        low = false;
        indicators_battery_low(false);
    }
    if (cable != cable_seen) {
        cable_seen = cable;
        read_due   = true;
    }
    // A reading that is due waits for the bar or an earlier reading to end.
    if (read_due && !indicators_battery_busy()) {
        read_due = false;
        if (!cable) {
            indicators_battery_dark();
            battery_read();
        }
    }
}

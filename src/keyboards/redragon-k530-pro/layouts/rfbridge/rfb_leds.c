#include "rfb_leds.h"
#include "rfb_link.h"
#include "rfb_time.h"
#include "rfb_p76.h"
#include "indicators.h"
#include "settings.h"
#include "led_effect.h"
#include "tick.h"
#include "user_matrix.h"
#include "kbdef.h"
#include "k530_sleep.h"

// The driver is layouts/default/indicators.c, unchanged (verified on the
// board: PWM polarity, colour planes, row-5 swap): FX_SOLID = white at
// led_brightness on every LED position, multiplexed one sink at a time by
// the timer 2 tick (smk tick.c, which also sweeps the key matrix; the bridge
// never reads it). main.c does not call indicators_start() in this image, so
// nothing runs until ON.

_Static_assert(RFB_LEDS_BRIGHTNESS_MAX <= 255, "brightness is 8-bit");

// Time base steps P7.6 must stay 1 on battery before the LEDs may light.
// +1: the first step may start just before the next 10 ms interrupt.
#define SETTLE_STEPS ((BOOST_SETTLE_MS + RFB_TIME_STEP_MS - 1) / RFB_TIME_STEP_MS + 1)

static __xdata bool     on, host_blank;
static __xdata uint16_t settle_t0;
// k530_sleep_state.count the gate has seen. A K530 sleep (user_sleep.c) sets
// P7.6 = 0 and then = !P7.5 at the wake, inside sleep_task(), so the gate never
// sees the boost go off. A new count on battery means "boost just restarted":
// dark and DOWN, so the next rfb_leds_power() starts the settle wait over.
static __xdata uint8_t sleep_seen;

volatile __data uint8_t rfb_leds_pwr = RFB_PWR_DOWN;
volatile __data uint8_t rfb_leds_p76 = 1;

bool rfb_leds_on(void)
{
    return on;
}

void rfb_leds_init(void)
{
    on                       = false;
    host_blank               = false;
    user_settings.led_effect = FX_OFF;
    // Called right after rfb_time_init(): the gate starts over on the new
    // time base (a settle_t0 taken before it would be meaningless). The next
    // main loop pass starts the settle time on battery.
    rfb_leds_pwr = RFB_PWR_DOWN;
    sleep_seen   = k530_sleep_state.count;
}

// Tick ISR (indicators_pre_update, before each subframe) and rfb_p76_apply
// (interrupts off). sleep_task() resumes the tick before the next bridge
// pass, so the ISR side is the one that closes the window. No locals: it
// runs in both contexts.
static void sleep_check(void)
{
    if (k530_sleep_state.count != sleep_seen) {
        sleep_seen = k530_sleep_state.count;
        if (!(P7 & CABLE_DETECT_P7_5)) {
            rfb_leds_pwr             = RFB_PWR_DOWN;
            user_settings.led_effect = FX_OFF; // this subframe raises no sink
        }
    }
}

void rfb_leds_sleep_check(void)
{
    sleep_check();
}

// Overrides the empty default of src/user (user.lib): runs in the tick ISR
// right before indicators_update_step().
void indicators_pre_update(void)
{
    sleep_check();
}

static bool power_ok(void)
{
    return rfb_leds_pwr == RFB_PWR_OK || rfb_leds_pwr == RFB_PWR_CABLE;
}

// Lit or dark per the drain, the TLOG blank and the gate. Dark is at once:
// the current subframe's sink and PWMs go off here, and the tick ISR raises
// no sink while the effect is FX_OFF (the frame buffer is kept). Lit: the
// next subframe lights the same frame again.
static void refresh(void)
{
    if (!on) {
        return;
    }
    __critical
    {
        if (host_blank || !power_ok()) {
            user_settings.led_effect = FX_OFF;
            indicators_pwm_disable();
            user_matrix_sinks_off();
        } else if (user_settings.led_effect != FX_SOLID) {
            user_settings.led_effect = FX_SOLID;
            // The driver clears the frame while the effect is off: repaint now
            // (PWMs on, no sink yet), or the LEDs stay dark until the next
            // animation wrap, up to ~140 ms.
            indicators_start();
        }
    }
}

void rfb_leds_power(bool cable, uint8_t p76)
{
    uint8_t pwr = rfb_leds_pwr;

    if (cable) {
        pwr = RFB_PWR_CABLE;
    } else if (!p76) {
        pwr = RFB_PWR_DOWN;
    } else if (pwr == RFB_PWR_DOWN || pwr == RFB_PWR_CABLE) {
        pwr       = RFB_PWR_SETTLING; // boost just enabled, or cable just pulled
        settle_t0 = rfb_time_10ms;    // callers hold interrupts off
    } else if (pwr == RFB_PWR_SETTLING && (uint16_t)(rfb_time_10ms - settle_t0) >= SETTLE_STEPS) {
        pwr = RFB_PWR_OK;
    }
    rfb_leds_p76 = p76;
    if (pwr != rfb_leds_pwr) {
        rfb_leds_pwr = pwr;
        refresh();
    }
}

static void leds_stop(void)
{
    tick_pause(); // ET2 = 0: no subframe runs after this
    TR2 = 0;
    indicators_pwm_disable();
    user_matrix_sinks_off();
}

uint8_t rfb_leds_op(const __xdata uint8_t *p, __xdata uint8_t *out)
{
    if (p[0] > RFB_LEDS_ON) {
        return RFB_ST_BAD_ARG;
    }
    // On battery P7.6 is 1 in every mode but LOW (PULSE and a TLOG probe
    // drop it for a while: the gate keeps the LEDs dark then). LOW is the
    // host's choice: refuse rather than override it.
    if (p[0] == RFB_LEDS_ON && rfb_leds_pwr != RFB_PWR_CABLE && rfb_p76_mode() == RFB_P76_LOW) {
        return RFB_ST_POWER;
    }
    if (on) {
        leds_stop();
    }
    if (p[0] == RFB_LEDS_ON) {
        uint8_t b = p[1];
#if RFB_LEDS_BRIGHTNESS_MAX < 255 // (at 255 SDCC rejects the always-false compare)
        if (b > RFB_LEDS_BRIGHTNESS_MAX) {
            b = RFB_LEDS_BRIGHTNESS_MAX;
        }
#endif
        user_settings.led_effect     = FX_SOLID;
        user_settings.led_color      = LED_SOLID_WHITE; // Solid's hue (default line): white here
        user_settings.led_brightness = b;
        indicators_start(); // repaint, PWMs on; no sink yet (only the tick raises one)
        rfb_link_noirq = true;
        on             = true;
        refresh();          // dark until the gate allows (boost settled)
        tick_init();
    } else {
        user_settings.led_effect = FX_OFF;
        rfb_link_noirq           = false;
        on                       = false;
    }
    out[0] = on;
    out[1] = user_settings.led_brightness;
    out[2] = (ET2 && TR2) ? 1 : 0;
    return RFB_ST_OK;
}

void rfb_leds_blank(bool blank)
{
    host_blank = blank;
    refresh();
}

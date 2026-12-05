#include "rfb_leds.h"
#include "rfb_link.h"
#include "indicators.h"
#include "settings.h"
#include "led_effect.h"
#include "tick.h"
#include "user_matrix.h"
#include "kbdef.h"

// The driver is layouts/default/indicators.c, unchanged (verified on the
// board: PWM polarity, colour planes, row-5 swap): FX_SOLID = white at
// led_brightness on every LED position, multiplexed one sink at a time by
// the timer 2 tick (smk tick.c, which also sweeps the key matrix; the bridge
// never reads it). main.c does not call indicators_start() in this image, so
// nothing runs until ON.

_Static_assert(RFB_LEDS_BRIGHTNESS_MAX <= 255, "brightness is 8-bit");

static __xdata bool on;

bool rfb_leds_on(void)
{
    return on;
}

void rfb_leds_init(void)
{
    on                       = false;
    user_settings.led_effect = FX_OFF;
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
        user_settings.led_brightness = b;
        indicators_start(); // repaint, PWMs on
        rfb_link_noirq = true;
        on             = true;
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
    if (on) {
        // FX_OFF: indicators_update_step() raises no sink (and renders nothing:
        // the frame buffer is kept), so the next subframe is dark; FX_SOLID
        // lights the same frame again.
        user_settings.led_effect = blank ? FX_OFF : FX_SOLID;
    }
}

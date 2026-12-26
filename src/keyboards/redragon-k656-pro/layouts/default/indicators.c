#include "indicators.h"
#include "k656_backlight.h"
#include "k656_status_leds.h"
#include "k656_led_frame.h"
#include "kbdef.h"
#include "led_effect.h"
#include "settings.h"
#include "tick.h"
#include "watchdog.h"
#include <string.h>

// The hooks of the `default` image that the core calls for the LEDs and the saved
// settings (user/indicators.h, main.c, smk/settings.c).

#define K656_LEVEL_DEFAULT 4
#define K656_SPEED_DEFAULT 2
#define K656_SLOT_DEFAULT  1 // Bluetooth slot, 1-3

// main.c, once at boot, before the tick starts: the LEDs of the whole image.
void indicators_init()
{
    k656_leds_clear();
    k656_status_leds_init();
}

// main.c, once at boot, when flash has no valid settings record, and the factory
// reset (k656_settings.c).
void indicators_apply_defaults()
{
    memset(&user_settings, 0, sizeof(user_settings));
    user_settings.led_effect     = FX_SOLID;
    user_settings.led_brightness = K656_LEVEL_DEFAULT;
    user_settings.led_speed      = K656_SPEED_DEFAULT;
    user_settings.led_color      = K656_COLOR_DEFAULT;
    user_settings.rf_link        = K656_SLOT_DEFAULT;
}

// main.c, once at boot, always. This is the first point where the settings are
// known, so it also lights the backlight (k656_backlight_paint_now()).
void indicators_validate_settings()
{
    if (user_settings.led_effect > FX_OFF) {
        user_settings.led_effect = FX_SOLID;
    }
    if (user_settings.led_brightness > K656_LEVEL_MAX) {
        user_settings.led_brightness = K656_LEVEL_MAX;
    }
    if (user_settings.led_speed > K656_SPEED_MAX) {
        user_settings.led_speed = K656_SPEED_MAX;
    }
    if (!k656_backlight_color_valid(user_settings.led_color)) {
        user_settings.led_color = K656_COLOR_DEFAULT;
    }
    if (user_settings.rf_link < 1 || user_settings.rf_link > 3) {
        user_settings.rf_link = K656_SLOT_DEFAULT;
    }

    k656_backlight_paint_now();
}

// Main loop, each pass.
void indicators_render()
{
    k656_status_leds_task();
    k656_backlight_task();
}

// Around the flash write (settings_save(), main loop; interrupts off in the
// erase, about 5 ms): all columns high, PWM and tick interrupt off.
void settings_save_pre(void)
{
    watchdog_kick(); // 64 ms in this image
    tick_pause();
}

void settings_save_post(void)
{
    tick_resume();
}

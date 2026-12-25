#include "k656_settings.h"
#include "k656_backlight.h"
#include "kbdef.h"
#include "indicators.h"
#include "led_effect.h"
#include "settings.h"
#include "tick.h"
#include "watchdog.h"
#include <string.h>

// Saved settings of the `default` image: start values, limits, reset, and what the
// save needs from the board. The save itself is in smk/settings.c: 5 s after the
// last change (settings_changed(), smk/settings.h). Nothing else writes flash.

#define K656_LEVEL_DEFAULT 4
#define K656_SPEED_DEFAULT 2

// The record: sector 0x76, below the app marker sector of the bootloader.
_Static_assert(FLASH_CFG_ADDR == 0xEC00 && FLASH_CFG_SIZE == 0x200 && FLASH_MARKER_ADDR == 0xEE00, "settings sector moved");

// Each LED key ends here, and a new Bluetooth slot (wireless.c).
void k656_settings_changed(void)
{
    k656_backlight_repaint();
    settings_changed();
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

// main.c, once at boot, when flash has no valid settings record.
void indicators_apply_defaults()
{
    memset(&user_settings, 0, sizeof(user_settings));
    user_settings.led_effect     = FX_SOLID;
    user_settings.led_brightness = K656_LEVEL_DEFAULT;
    user_settings.led_speed      = K656_SPEED_DEFAULT;
    user_settings.led_color      = K656_HUE_WHITE;
}

void k656_settings_factory_reset(void)
{
    indicators_apply_defaults();
    k656_backlight_set_toggle_effect();
    k656_settings_changed();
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
    if (user_settings.led_color > K656_HUE_WHITE) {
        user_settings.led_color = K656_HUE_WHITE;
    }
    k656_backlight_set_toggle_effect();

    k656_backlight_paint_now();
}

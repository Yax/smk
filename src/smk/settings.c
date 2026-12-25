#include "settings.h"
#include "kbdef.h"
#include "nvm.h"
#include "timer.h"
#include <string.h>
#if DEBUG == 1
#    include "debug.h"
#endif

_Static_assert(sizeof(user_settings_t) <= NVM_CAPACITY, "user_settings_t too large for the settings record");

user_settings_t user_settings;

static bool settings_dirty;

#ifdef SETTINGS_SAVE_DELAY_MS

#    ifndef TIMER_TICK_US
#        error "SETTINGS_SAVE_DELAY_MS needs the clock (TIMER_TICK_US in kbdef.h)"
#    endif
_Static_assert(SETTINGS_SAVE_DELAY_MS * 1000UL / TIMER_TICK_US < 0x8000, "the save wait must stay well inside the 16-bit clock");

static user_settings_t saved_settings; // as the flash record holds them (or the boot defaults)
static bool            save_wait;
static uint16_t        save_mark;

void settings_changed(void)
{
    save_mark = timer_read();
    save_wait = true;
}

bool settings_saved(void)
{
    return memcmp(&user_settings, &saved_settings, sizeof(saved_settings)) == 0;
}

void settings_restored(void)
{
    memcpy(&saved_settings, &user_settings, sizeof(saved_settings));
    save_wait = false;
}

static void save_wait_task(void)
{
    if (save_wait && timer_elapsed(save_mark) >= TIMER_TICKS(SETTINGS_SAVE_DELAY_MS)) {
        save_wait = false;
        if (!settings_saved()) {
            memcpy(&saved_settings, &user_settings, sizeof(saved_settings));
            settings_dirty = true;
        }
    }
}

#endif // SETTINGS_SAVE_DELAY_MS

bool settings_load(void)
{
    return nvm_load((__xdata uint8_t *)&user_settings, (uint8_t)sizeof(user_settings));
}

#if DEBUG == 1
void settings_dump(void)
{
    dprintf("settings le=%02x lb=%02x ls=%02x lc=%02x ue=%02x ub=%02x us=%02x bat=%02x rf=%02x\r\n", user_settings.led_effect, user_settings.led_brightness, user_settings.led_speed, user_settings.led_color, user_settings.ul_effect, user_settings.ul_brightness, user_settings.ul_speed, user_settings.battery_indicator_on, user_settings.rf_link);
}
#endif

void settings_save(void)
{
    settings_dirty = false; // clear first: a mark during the write is not lost

#if DEBUG == 1
    settings_dump();
#endif

    settings_save_pre();
    nvm_save((const __xdata uint8_t *)&user_settings, (uint8_t)sizeof(user_settings));
    settings_save_post();
}

void settings_mark_dirty(void)
{
    settings_dirty = true;
}

void settings_task(void)
{
#ifdef SETTINGS_SAVE_DELAY_MS
    save_wait_task();
#endif
    if (settings_dirty) {
        settings_save();
    }
}

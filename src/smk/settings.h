#pragma once

#include "kbdef.h"
#include "user_settings.h"
#include <stdint.h>
#include <stdbool.h>

typedef struct {
    uint8_t led_effect;
    uint8_t led_brightness;
    uint8_t led_speed;
    uint8_t led_color;
    uint8_t ul_effect;
    uint8_t ul_brightness;
    uint8_t ul_speed;
    uint8_t battery_indicator_on;
    uint8_t rf_link;
} user_settings_t;

extern user_settings_t user_settings;

bool settings_load(void);

void settings_save(void);

void settings_mark_dirty(void);

void settings_task(void);

// Delayed save, for a board that sets SETTINGS_SAVE_DELAY_MS in kbdef.h (it needs
// the clock, timer.h). A change of user_settings starts a wait, and each later
// change starts it again. At its end settings_task() saves (one erase and write
// of the settings sector), only if the settings differ from the record in flash.
// So a run of changes costs one flash write, and a change taken back costs none.
// A power loss in the wait loses the change. Main loop only. Other boards call
// settings_mark_dirty().
#ifdef SETTINGS_SAVE_DELAY_MS

// After any change of user_settings.
void settings_changed(void);

// The settings in RAM are the ones in flash (or the boot defaults).
bool settings_saved(void);

// main.c, once at boot: from here on user_settings counts as saved.
void settings_restored(void);

#else

#    define settings_restored() ((void)0)

#endif

#if DEBUG == 1
void settings_dump(void);
#endif

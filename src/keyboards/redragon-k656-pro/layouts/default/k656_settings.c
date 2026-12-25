#include "k656_settings.h"
#include "k656_backlight.h"
#include "kbdef.h"
#include "indicators.h"
#include "settings.h"

// Changes of the saved settings of the `default` image. The start values, the
// limits and the hooks around the save are in indicators.c. The save itself is in
// smk/settings.c: 5 s after the last change (settings_changed(), smk/settings.h).
// Nothing else writes flash.

// The record: sector 0x76, below the app marker sector of the bootloader.
_Static_assert(FLASH_CFG_ADDR == 0xEC00 && FLASH_CFG_SIZE == 0x200 && FLASH_MARKER_ADDR == 0xEE00, "settings sector moved");

// Each LED key ends here, and a new Bluetooth slot (wireless.c).
void k656_settings_changed(void)
{
    k656_backlight_repaint();
    settings_changed();
}

void k656_settings_factory_reset(void)
{
    indicators_apply_defaults();
    k656_backlight_set_toggle_effect();
    k656_settings_changed();
}

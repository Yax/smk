#pragma once

// Saved settings of the `default` image (user_settings): the delayed save and
// the factory reset (layouts/default/k656_leds.c). Main loop only.

// After any change of user_settings: starts the wait of 5 s before the save, or
// starts it again, and paints the backlight with the new settings.
void k656_settings_changed(void);

// Fn + Esc held 10 s: all saved settings back to the defaults (white, solid,
// level 4, Bluetooth slot 1), saved after the usual wait.
void k656_settings_factory_reset(void);

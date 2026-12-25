#pragma once

// Changes of the saved settings (user_settings) of the `default` image
// (layouts/default/k656_settings.c). Main loop only.

// After any change of user_settings: settings_changed() (the save after 5 s,
// smk/settings.h), and paints the backlight with the new settings.
void k656_settings_changed(void);

// Fn + Esc held 10 s: all saved settings back to the defaults (white, solid,
// level 4, Bluetooth slot 1), saved after the usual wait.
void k656_settings_factory_reset(void);

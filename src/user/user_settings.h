#pragma once

// Around the flash write of settings_save() (smk/settings.c). The defaults do
// nothing.
void settings_save_pre(void);
void settings_save_post(void);

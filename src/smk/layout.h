#pragma once

#include "kbdef.h"
#include <stdbool.h>

extern const uint16_t keymaps[][MATRIX_ROWS][MATRIX_COLS];

void set_default_layer(uint8_t layer);

// Sets the active overlay layer, as a held MO() key does (0 = none).
void set_action_layer(uint8_t layer);

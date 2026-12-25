// First image for this board: the stock Windows base layer over USB. No Fn
// layer, no LED, no settings write.
#include "kbdef.h"
#include "k656_keymap.h"
#include "layout.h"

const uint16_t keymaps[][MATRIX_ROWS][MATRIX_COLS] = {
    [0] = K656_BASE_LAYER(KC_NO),
};

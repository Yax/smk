/*
Copyright 2013 Jun Wako <wakojun@gmail.com>

This program is free software: you can redistribute it and/or modify
it under the terms of the GNU General Public License as published by
the Free Software Foundation, either version 2 of the License, or
(at your option) any later version.

This program is distributed in the hope that it will be useful,
but WITHOUT ANY WARRANTY; without even the implied warranty of
MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.  See the
GNU General Public License for more details.

You should have received a copy of the GNU General Public License
along with this program.  If not, see <http://www.gnu.org/licenses/>.
*/

// Layer stack, after QMK quantum/action_layer.c (layer_state_t = uint8_t:
// 8 layers; no debug prints, no STRICT_LAYER_RELEASE). The hooks run in the
// smk order: board hook, then layout hook with its result.

#include "layer.h"
#include "layout.h"
#include "kb.h"
#include "user_layout.h"
#include "keycodes.h"

uint8_t layer_state;
uint8_t default_layer_state;

// The layer that each key used at its last press, so that its release sends
// the keycode of its press whatever the active layers are then (QMK
// store_or_get_action()).
static uint8_t key_layer[MATRIX_COLS][MATRIX_ROWS];

void layer_init(void)
{
    layer_state         = 0;
    default_layer_state = 1;
    for (uint8_t col = 0; col < MATRIX_COLS; col++) {
        for (uint8_t row = 0; row < MATRIX_ROWS; row++) {
            key_layer[col][row] = 0;
        }
    }
}

void default_layer_set(uint8_t state)
{
    state               = kb_default_layer_state_set(state);
    state               = layout_default_layer_state_set(state);
    default_layer_state = state;
}

void layer_state_set(uint8_t state)
{
    state       = kb_layer_state_set(state);
    state       = layout_layer_state_set(state);
    layer_state = state;
}

void layer_clear(void)
{
    layer_state_set(0);
}

static bool layer_state_cmp(uint8_t cmp_layer_state, uint8_t layer)
{
    if (!cmp_layer_state) {
        return layer == 0;
    }
    return (cmp_layer_state & ((uint8_t)1 << layer)) != 0;
}

bool layer_state_is(uint8_t layer)
{
    return layer_state_cmp(layer_state, layer);
}

void layer_move(uint8_t layer)
{
    layer_state_set((uint8_t)1 << layer);
}

void layer_on(uint8_t layer)
{
    layer_state_set(layer_state | ((uint8_t)1 << layer));
}

void layer_off(uint8_t layer)
{
    layer_state_set(layer_state & ~((uint8_t)1 << layer));
}

void layer_invert(uint8_t layer)
{
    layer_state_set(layer_state ^ ((uint8_t)1 << layer));
}

uint8_t get_highest_layer(uint8_t state)
{
    uint8_t layer = 0;
    while (state >>= 1) {
        layer++;
    }
    return layer;
}

uint8_t update_tri_layer_state(uint8_t state, uint8_t layer1, uint8_t layer2, uint8_t layer3)
{
    uint8_t mask12 = ((uint8_t)1 << layer1) | ((uint8_t)1 << layer2);
    uint8_t mask3  = (uint8_t)1 << layer3;
    return (state & mask12) == mask12 ? (state | mask3) : (state & ~mask3);
}

// QMK layer_switch_get_layer(): the highest active layer that is not
// transparent at this position; layer 0 if every active layer is.
// Unlike QMK, which returns KC_TRNS for a layer above the keymap's layer
// count, an active bit above that count reads past keymaps[]: a layout error
// the core does not detect.
static uint8_t layer_switch_get_layer(uint8_t row, uint8_t col)
{
    uint8_t layers = layer_state | default_layer_state;
    /* check top layer first */
    for (int8_t i = MAX_LAYER - 1; i >= 0; i--) {
        if (layers & ((uint8_t)1 << i)) {
            if (keymaps[i][row][col] != KC_TRANSPARENT) {
                return i;
            }
        }
    }
    /* fall back to layer 0 */
    return 0;
}

uint16_t layer_get_keycode(uint8_t row, uint8_t col, bool pressed)
{
    if (pressed) {
        key_layer[col][row] = layer_switch_get_layer(row, col);
    }
    return keymaps[key_layer[col][row]][row][col];
}

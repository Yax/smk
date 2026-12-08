// Layer stack test layout, for the simulator only (tests/test_k530_layers.py);
// never flashed. No indicators.c: no LED is driven and the settings are never
// written. Six layers; every position not used by the tests is KC_NO on
// layer 0 and transparent on layers 1 to 5. Positions are (column, row):
//
//   (1,2) A / B / trns / trns / trns / H     fall-through
//   (2,2) S / KC_NO / trns ...               KC_NO stops the lookup
//   (3,2) D / E / F / J / K / trns           a key on every layer
//   (4,2) G / trns ...                       a second held key
//   (9,4) MO(1), (12,4) MO(2), (8,4) KC_NO / MO(2) on layer 1
//   (0,0) TG(4), (1,0) KC_1 / TG(4) on layer 1, (5,0) TG(4) (hook can block it)
//   (2,0) TO(5) / ... / TO(0) on layer 5, (4,0) DF(5) / ... / DF(0) on layer 5
//   (6,0) MO(9), (3,0) DF(9): layer above 7, ignored
//   (7,0) DF(3): the default layer hook turns it into layer 5
//   (8,0) BLK_ARM: while held, the layout hook blocks TG(4)
//
// Hooks: tri-layer (layers 1 + 2 -> 3); default layer 3 -> 5.
#include "kbdef.h"
#include "layout.h"
#include "user_layout.h"
#include <stdint.h>
#include <stdbool.h>

// clang-format off

enum layertest_keycodes {
    BLK_ARM = KB_SAFE_RANGE, // held: layout_process_record() blocks TG(4)
};

#define XXX KC_NO
#define ___ _______

const uint16_t keymaps[][MATRIX_ROWS][MATRIX_COLS] = {
    [0] = LAYOUT_61_ANSI(
        TG(4),   KC_1,    TO(5),   DF(9),   DF(5),   TG(4),   MO(9),   DF(3),   BLK_ARM, XXX,     XXX,     XXX,     XXX,     XXX,
        XXX,     XXX,     XXX,     XXX,     XXX,     XXX,     XXX,     XXX,     XXX,     XXX,     XXX,     XXX,     XXX,     XXX,
        XXX,     KC_A,    KC_S,    KC_D,    KC_G,    XXX,     XXX,     XXX,     XXX,     XXX,     XXX,     XXX,              XXX,
        XXX,     XXX,     XXX,     XXX,     XXX,     XXX,     XXX,     XXX,     XXX,     XXX,     XXX,                       XXX,
        XXX,     XXX,     XXX,                                XXX,                       XXX,     MO(1),            MO(2),   XXX
    ),
    [1] = LAYOUT_61_ANSI(
        ___,     TG(4),   ___,     ___,     ___,     ___,     ___,     ___,     ___,     ___,     ___,     ___,     ___,     ___,
        ___,     ___,     ___,     ___,     ___,     ___,     ___,     ___,     ___,     ___,     ___,     ___,     ___,     ___,
        ___,     KC_B,    KC_NO,   KC_E,    ___,     ___,     ___,     ___,     ___,     ___,     ___,     ___,              ___,
        ___,     ___,     ___,     ___,     ___,     ___,     ___,     ___,     ___,     ___,     ___,                       ___,
        ___,     ___,     ___,                                ___,                       MO(2),   ___,              ___,     ___
    ),
    [2] = LAYOUT_61_ANSI(
        ___,     ___,     ___,     ___,     ___,     ___,     ___,     ___,     ___,     ___,     ___,     ___,     ___,     ___,
        ___,     ___,     ___,     ___,     ___,     ___,     ___,     ___,     ___,     ___,     ___,     ___,     ___,     ___,
        ___,     ___,     ___,     KC_F,    ___,     ___,     ___,     ___,     ___,     ___,     ___,     ___,              ___,
        ___,     ___,     ___,     ___,     ___,     ___,     ___,     ___,     ___,     ___,     ___,                       ___,
        ___,     ___,     ___,                                ___,                       ___,     ___,              ___,     ___
    ),
    [3] = LAYOUT_61_ANSI(
        ___,     ___,     ___,     ___,     ___,     ___,     ___,     ___,     ___,     ___,     ___,     ___,     ___,     ___,
        ___,     ___,     ___,     ___,     ___,     ___,     ___,     ___,     ___,     ___,     ___,     ___,     ___,     ___,
        ___,     ___,     ___,     KC_J,    ___,     ___,     ___,     ___,     ___,     ___,     ___,     ___,              ___,
        ___,     ___,     ___,     ___,     ___,     ___,     ___,     ___,     ___,     ___,     ___,                       ___,
        ___,     ___,     ___,                                ___,                       ___,     ___,              ___,     ___
    ),
    [4] = LAYOUT_61_ANSI(
        ___,     ___,     ___,     ___,     ___,     ___,     ___,     ___,     ___,     ___,     ___,     ___,     ___,     ___,
        ___,     ___,     ___,     ___,     ___,     ___,     ___,     ___,     ___,     ___,     ___,     ___,     ___,     ___,
        ___,     ___,     ___,     KC_K,    ___,     ___,     ___,     ___,     ___,     ___,     ___,     ___,              ___,
        ___,     ___,     ___,     ___,     ___,     ___,     ___,     ___,     ___,     ___,     ___,                       ___,
        ___,     ___,     ___,                                ___,                       ___,     ___,              ___,     ___
    ),
    [5] = LAYOUT_61_ANSI(
        ___,     ___,     TO(0),   ___,     DF(0),   ___,     ___,     ___,     ___,     ___,     ___,     ___,     ___,     ___,
        ___,     ___,     ___,     ___,     ___,     ___,     ___,     ___,     ___,     ___,     ___,     ___,     ___,     ___,
        ___,     KC_H,    ___,     ___,     ___,     ___,     ___,     ___,     ___,     ___,     ___,     ___,              ___,
        ___,     ___,     ___,     ___,     ___,     ___,     ___,     ___,     ___,     ___,     ___,                       ___,
        ___,     ___,     ___,                                ___,                       ___,     ___,              ___,     ___
    ),
};

// clang-format on

uint8_t layout_layer_state_set(uint8_t state)
{
    return update_tri_layer_state(state, 1, 2, 3);
}

uint8_t layout_default_layer_state_set(uint8_t state)
{
    return state == (1 << 3) ? (1 << 5) : state;
}

static bool block_tg;

bool layout_process_record(uint16_t keycode, bool key_pressed)
{
    if (keycode == BLK_ARM) {
        block_tg = key_pressed;
        return false;
    }
    if (block_tg && keycode == TG(4)) {
        return false;
    }
    return true;
}

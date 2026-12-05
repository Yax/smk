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

// Layer stack, after QMK quantum/action_layer.h: up to 8 layers, a layer is
// active if its bit is set in layer_state | default_layer_state. Call these
// functions from the main loop only (hooks, board tasks), never from an
// interrupt. See docs/smk.md, "Layers".

#pragma once

#include <stdint.h>
#include <stdbool.h>

#define MAX_LAYER 8

extern uint8_t layer_state;         // bit n = layer n on; 0 after start
extern uint8_t default_layer_state; // mask of the default layers; 1 after start

void    layer_init(void);
void    layer_state_set(uint8_t state);
void    layer_clear(void);
void    layer_move(uint8_t layer);
void    layer_on(uint8_t layer);
void    layer_off(uint8_t layer);
void    layer_invert(uint8_t layer);
bool    layer_state_is(uint8_t layer);
uint8_t get_highest_layer(uint8_t state);
void    default_layer_set(uint8_t state);
uint8_t update_tri_layer_state(uint8_t state, uint8_t layer1, uint8_t layer2, uint8_t layer3);

// Press: top-down lookup over layer_state | default_layer_state; stores the
// layer of the key. Release: reads the stored layer. Returns the keycode on
// that layer.
uint16_t layer_get_keycode(uint8_t row, uint8_t col, bool pressed);

// Temporary: layer_state_set(layer ? 1 << layer : 0). Only the K530 default
// layout calls it; it goes away when that layout uses layer_on/layer_off.
void set_action_layer(uint8_t layer);

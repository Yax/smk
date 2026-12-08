#pragma once

#include "keycodes.h"
#include <stdint.h>
#include <stdbool.h>

/*
  returns a boolean value to instruct whether further key process should continue or end here
*/
bool layout_process_record(uint16_t keycode, bool key_pressed);

/*
  called at each change of layer_state / default_layer_state; returns the mask
  to store. The defaults return state. A hook must not call
  the layer functions of layer.h: it changes the mask that it returns.
*/
uint8_t layout_layer_state_set(uint8_t state);
uint8_t layout_default_layer_state_set(uint8_t state);

/*
  called on each main loop pass, from the board's kb_update() (if it calls it)
*/
void layout_task(void);

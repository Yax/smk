#pragma once

#include "report.h"
#include <stdint.h>
#include <stdbool.h>

void kb_init();
void kb_send_report(__xdata report_keyboard_t *report);
void kb_send_nkro(__xdata report_nkro_t *report);
void kb_send_extra(__xdata report_extra_t *report);

bool kb_process_record(uint16_t keycode, bool key_pressed);

// Called at each change of layer_state / default_layer_state, before the
// layout hook (layer.c). Returns the mask to store; the default returns state.
uint8_t kb_layer_state_set(uint8_t state);
uint8_t kb_default_layer_state_set(uint8_t state);

void kb_update_switches();
void kb_update();

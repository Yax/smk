#pragma once

#include <stdint.h>
#include <stdbool.h>

void    matrix_init();
uint8_t matrix_task();

// One key event, called by matrix_task() for each key that changed.
void process_key_event(uint8_t row, uint8_t col, bool pressed);

void matrix_scan_full();

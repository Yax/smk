#pragma once

#include <stdint.h>

void    matrix_init();
uint8_t matrix_task();

void matrix_scan_full();

// Instead of matrix_scan_full() in an image with its own tick (TICK_BOARD): the
// row byte of each column in turn (as user_matrix_read_rows(): 0 = key down),
// then, after the last column, one debounce step for the whole frame. Both only
// from the tick interrupt.
void matrix_scan_feed(uint8_t col, uint8_t rows);
void matrix_scan_commit(void);

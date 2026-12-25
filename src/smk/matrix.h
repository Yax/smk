#pragma once

#include <stdint.h>

void    matrix_init();
uint8_t matrix_task();

void matrix_scan_full();

// One scan: matrix_scan_feed() takes the row byte of each column in turn (as
// user_matrix_read_rows(): 0 = key down); matrix_scan_commit(), after the last
// column, ends the scan (one debounce step). Both only from the tick interrupt.
//
// matrix_scan_full() calls them itself. With TICK_BOARD (tick.h) it is not built:
// the board reads the rows in its own interrupt and hands them in, one column at a
// time. That interrupt takes one sample per column (matrix_scan_full(): two,
// which must agree), so without MATRIX_DEBOUNCE_MS nothing filters a glitch.
void matrix_scan_feed(uint8_t col, uint8_t rows);
void matrix_scan_commit(void);

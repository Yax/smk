#pragma once

// The keyboard's realtime work, driven by the platform's periodic tick.
//
// One hardware timer has to serve two jobs that can't overlap: sweeping the key
// matrix, and emitting LED PWM subframes (LED drive current couples into the row
// sense). So ticks alternate between them, and this is where that interleave is
// decided.

// TICK_BOARD (cc_args): the image supplies these functions, and the PWM0
// interrupt handler, instead of tick.c's Timer 2 pattern. tick_dispatch() is
// still the Timer 2 handler's target; such an image never enables Timer 2. How
// its interrupt scans the keys is a separate switch: MATRIX_SCAN_FEED (matrix.h).

void tick_init(void);

void tick_dispatch(void);

void tick_pause(void);
void tick_resume(void);

#pragma once

#include "kbdef.h"
#include <stdbool.h>

// Idle sleep. The idle time before an RF sleep:
// - SLEEP_IDLE_S (kbdef.h): seconds without a key change, counted by
//   sleep_task() from the clock (timer.h);
// - without it, SLEEP_TIMEOUT (sleep.c): LED frames, counted by
//   sleep_note_frame().

#ifdef SLEEP_ENABLE

void sleep_init(void);

void sleep_note_activity(void);

void sleep_task(void);

#else

#    define sleep_init()          ((void)0)
#    define sleep_note_activity() ((void)0)
#    define sleep_task()          ((void)0)

#endif

#if defined(SLEEP_ENABLE) && !defined(SLEEP_IDLE_S)
void sleep_note_frame(bool frame_completed);
#else
#    define sleep_note_frame(done) ((void)(done))
#endif

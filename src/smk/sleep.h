#pragma once

#include "kbdef.h"
#include <stdbool.h>

// Idle sleep. The idle time before an RF sleep comes from kbdef.h:
// - SLEEP_IDLE_S: seconds without a key change, counted by sleep_task() from the
//   clock (timer.h);
// - without it, SLEEP_TIMEOUT: LED frames, counted by sleep_note_frame().

#ifdef SLEEP_ENABLE

void sleep_init(void);

#    ifdef SLEEP_IDLE_S
#        define sleep_note_frame(done) ((void)(done))
#    else
void sleep_note_frame(bool frame_completed);
#    endif

void sleep_note_activity(void);

void sleep_task(void);

#else

#    define sleep_init()           ((void)0)
#    define sleep_note_frame(done) ((void)(done))
#    define sleep_note_activity()  ((void)0)
#    define sleep_task()           ((void)0)

#endif

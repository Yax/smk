#pragma once

#include <stdbool.h>

// State dump (ST_DUMP key, Fn2 + D; layouts/default/dump.c).

// The snapshot and the typing start when every key is up.
void k530_dump_start(void);

// Every key event (layout_process_record). True: the event stopped a running
// dump and must go no further.
bool k530_dump_key(bool pressed);

// Main loop (layout_task()).
void k530_dump_task(void);

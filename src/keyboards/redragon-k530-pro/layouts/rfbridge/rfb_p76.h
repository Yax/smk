#pragma once

#include <stdint.h>
#include <stdbool.h>
#include "rfbridge_proto.h"

// RF bridge: host control of P7.6 (kbdef LDO_CTRL). Boot mode MIRROR
// (P7.6 = !P7.5, as stock and as the other images).

// Main loop hook (kb_update_switches): drives P7.6 for the current mode.
void rfb_p76_apply(void);

// The current mode (RFB_P76_*; PULSE until its schedule ends).
uint8_t rfb_p76_mode(void);

// The level last driven on P7.6 (0/1).
uint8_t rfb_p76_level(void);

// True while a PULSE schedule runs (it needs the background pacer).
bool rfb_p76_timed(void);

// One background pace step (~100 ms): advances a PULSE schedule.
void rfb_p76_tick(void);

// P76 op: mode p0 and PULSE params p1..p3 (p = rfb_req params). Checks every
// argument before it changes anything; returns an RFB_ST_* status. Writes
// RFB_P76_LEN bytes to out on OK.
uint8_t rfb_p76_op(const __xdata uint8_t *p, __xdata uint8_t *out);

// TLOG probe: hold P7.6 = 0 whatever the mode while on; off = the mode's
// level again. Applied at once.
void rfb_p76_force_low(bool on);

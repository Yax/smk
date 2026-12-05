#pragma once

#include <stdint.h>
#include "rfbridge_proto.h"

// RF bridge: SLEEP op (rfbridge_proto.h). Host control of the K530 sleep
// hooks through k530_sleep_cfg and sleep_request_now() only, a wake log in
// XRAM and an optional BT copy of each wake record.

// Called once from rfbridge_task's first pass, after rfb_time_init().
void rfb_sleep_init(void);

// Every rfbridge_task pass (background_task): NOW_RF countdown, COUNT
// stamps, and the wake record of a sleep that ended since the last pass.
void rfb_sleep_poll(void);

// SLEEP op; p = the request params p0..p4. Returns an RFB_ST_* status and
// writes *n bytes to out on OK.
uint8_t rfb_sleep_op(const __xdata uint8_t *p, __xdata uint8_t *out, uint8_t *n);

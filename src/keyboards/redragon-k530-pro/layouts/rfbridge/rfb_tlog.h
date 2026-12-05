#pragma once

#include <stdint.h>
#include <stdbool.h>
#include "rfbridge_proto.h"

// RF bridge: TLOG time series in XRAM and optional BT telemetry frames
// (rfbridge_proto.h). Runs from the background pacer; needs no host.

void rfb_tlog_init(void);

// True while TLOG runs (it needs the background pacer).
bool rfb_tlog_running(void);

// True while TLOG runs or a probe sequence is in progress (poll it).
bool rfb_tlog_active(void);

// Main loop hook while running: `now` = rfb_time_now(). Takes the record
// when its time has come (every period x 100 ms of the time base since START).
void rfb_tlog_poll(uint16_t now);

// TLOG op; p = the request params p0..p4. Returns an RFB_ST_* status and
// writes *n bytes to out on OK.
uint8_t rfb_tlog_op(const __xdata uint8_t *p, __xdata uint8_t *out, uint8_t *n);

// Builds and sends the telemetry frames of one record (3 key frames, then
// the empty one). Returns true if ACK toggled after every frame. Not static:
// the simulator tests call into it through SAMPLE.
bool rfb_tlog_send(uint16_t seq, const __xdata uint8_t *rec);

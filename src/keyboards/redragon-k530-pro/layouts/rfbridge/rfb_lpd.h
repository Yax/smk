#pragma once

#include <stdint.h>
#include <stdbool.h>
#include "rfbridge_proto.h"

// RF bridge: the SH68F90 low-voltage detector (LPD) as a VDD meter.

// Logging off, stats empty. Touches no register.
void rfb_lpd_init(void);

// One sweep over the 16 LPD levels (about 16 x 100 us). Returns the mask
// (bit n = VDD below level n); LPD is off again on return.
uint16_t rfb_lpd_sweep(void);

// k of a mask: index of its lowest set bit, 16 if none (rfbridge_proto.h).
uint8_t rfb_lpd_k(uint16_t mask);

// LPD data (RFB_LPD_LEN bytes) of one fresh sweep.
void rfb_lpd_read(__xdata uint8_t *out);

// LPDLOG action (RFB_LPDLOG_*; the caller checks the range), then the stats
// (RFB_LPDLOG_LEN bytes; BUCKETS: RFB_LPDLOG_BKT_LEN bytes) to out.
void rfb_lpd_log(uint8_t action, __xdata uint8_t *out);

// True while LPDLOG runs (it needs the background pacer).
bool rfb_lpd_logging(void);

// One background pace step (~100 ms): one sweep if LPDLOG runs.
void rfb_lpd_log_tick(void);

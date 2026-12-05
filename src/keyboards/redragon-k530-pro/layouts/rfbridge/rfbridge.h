#pragma once

#include <stdint.h>
#include <stdbool.h>
#include "rfbridge_proto.h"

// RF bridge (BK3632 test bench): host requests over a USB feature-report
// channel drive the BK3632 link lines.

// Request accepted by the USB ISR, run by rfbridge_task(). While rfb_pending
// is set the ISR drops new requests, so rfb_req stays intact for the main loop.
extern __xdata uint8_t       rfb_req[RFB_REQ_LEN];
extern volatile __xdata bool rfb_pending;

// GET_REPORT(Feature, 9) payload: [0] = report ID 9, then RFB_RESP_LEN bytes.
extern __xdata uint8_t rfb_resp[1 + RFB_RESP_LEN];

// Called from the USB ISR with the RFB_REQ_LEN bytes after the report ID.
// Ignored while a request is pending.
void rfbridge_on_request(const __xdata uint8_t *req7);

// Called from the main loop after usb_task(); does nothing unless the host has
// sent a request. Runs it, writes rfb_resp and clears rfb_pending.
void rfbridge_task(void);

// Background pacer (rfbridge.c): restart the current ~100 ms pace step.
void rfb_pace_reset(void);

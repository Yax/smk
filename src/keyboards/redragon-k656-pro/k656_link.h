#pragma once

// BK3632 wire primitives of the `default` image (k656_link.c): one frame with
// its ACK window, and the 4-byte status read. Lines and timing as the stock
// firmware (re/k656/NOTES.md 5a.1-5a.3), as proven on the board by the
// `rfbridge` image of the k656-bench branch.

#include <stdbool.h>
#include <stdint.h>
#include "bk3632_frame.h"

// The frame, and the body in it, cmd first, then the data. k656_link_frame()
// adds AA, n and the sum.
extern __xdata uint8_t k656_link_buf[BK3632_FRAME_MAX];
#define k656_link_body (&k656_link_buf[BK3632_FRAME_BODY])

// Sends AA, n, body[n], sum. True if the module answered on ACK (a level
// change of P4.1) within the window after the release.
bool k656_link_frame(uint8_t n);

// Reads the 4 status bytes (BB, sum, b2, b3) into out.
void k656_link_status(__xdata uint8_t *out);

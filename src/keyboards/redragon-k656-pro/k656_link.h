#pragma once

// BK3632 wire primitives of the `default` image (k656_link.c): one frame with
// its ACK window, and the 4-byte status read. Lines and timing as the stock
// firmware (re/k656/NOTES.md 5a.1-5a.3), as proven on the board by the
// `rfbridge` image of the k656-bench branch.

#include <stdbool.h>
#include <stdint.h>

#define K656_LINK_BODY_MAX 0x1D // n of the longest frame (cmd 02)

// The frame body: cmd, data. k656_link_frame() adds AA, n and the sum.
extern __xdata uint8_t k656_link_body[K656_LINK_BODY_MAX];

// Sends AA, n, body[n], sum. True if the module answered on ACK (a level
// change of P4.1) within the window after the release.
bool k656_link_frame(uint8_t n);

// Reads the 4 status bytes (BB, sum, b2, b3) into out.
void k656_link_status(__xdata uint8_t *out);

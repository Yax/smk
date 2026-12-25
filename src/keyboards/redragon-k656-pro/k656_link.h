#pragma once

// BK3632 wire primitives of the `default` image (k656_link.c): two-way, one
// frame with its ACK window, and the 4-byte status read. Lines and timing as the
// stock firmware (re/k656/NOTES.md 5a.1-5a.3), as proven on the board by the
// `rfbridge` image of the k656-bench branch.

#include <stdbool.h>
#include <stdint.h>
#include "bk3632_frame.h"

// The frame, and the data bytes in it, without cmd
// (k656_link_frame() writes it).
extern __xdata uint8_t k656_link_buf[BK3632_FRAME_MAX];
#define k656_link_data (&k656_link_buf[BK3632_FRAME_BODY + 1])

// Sends the frame with cmd and the first n bytes of k656_link_data (n <= 28).
// True if the module answered on ACK (a level change of P4.1) within the window
// after the release.
bool k656_link_frame(uint8_t cmd, uint8_t n);

// The same with two data bytes (overwrites k656_link_data).
bool k656_link_short(uint8_t cmd, uint8_t d0, uint8_t d1);

// Reads the 4 status bytes (BB, sum, b2, b3) into out.
void k656_link_status(__xdata uint8_t *out);

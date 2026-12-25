#pragma once

#include <stdint.h>

// Frame format and command numbers of the BK3632 radio module, for boards with
// their own pin code (k530_link.c, k656_link.c):
//
//   AA, n, body[n], sum      body = cmd, data...; sum = 0x55 - all bytes before it

#define BK3632_FRAME_BODY     2    // offset of the body in the frame
#define BK3632_FRAME_EXTRA    3    // AA, n, sum
#define BK3632_FRAME_BODY_MAX 0x1D // n of the longest frame (BK3632_CMD_KEYS)
#define BK3632_FRAME_MAX      (BK3632_FRAME_BODY_MAX + BK3632_FRAME_EXTRA)

// "K530" and "K656" below are the two Redragon boards. The Air60 driver
// (rf_controller.c) has its own copy of the numbers and also sends 07, 0A, 0B
// and 0C.

// Both Redragon boards.
#define BK3632_CMD_LINK     0x01 // [pairing, link]
#define BK3632_CMD_KEYS     0x02 // 28 bytes: modifiers, 5 keys, 0, bitmap
#define BK3632_CMD_CONSUMER 0x05 // 10 bytes, the usage in bytes 6 (low) and 7
#define BK3632_CMD_USB_MODE 0x06 // [1, 0] USB mode; [0, 0] leaves it (of the two, only the K656)

// The link in BK3632_CMD_LINK. The K530 has no BT3.
#define BK3632_LINK_24G 0
#define BK3632_LINK_BT1 1
#define BK3632_LINK_BT2 2
#define BK3632_LINK_BT3 3

// Of the two, only the K530. The K656 stock firmware uses this number for the USB idle sleep.
#define BK3632_CMD_HOST_LEDS 0x07 // [bit 0 Num, 1 Caps, 2 Scroll; 0]

// Of the two, only the K656; all with [0, 0].
#define BK3632_CMD_QUERY 0x0A // the status read follows
#define BK3632_CMD_SLEEP 0x0B
#define BK3632_CMD_NUDGE 0x0C // first frame after a sleep (any frame wakes the module)

// Completes a frame in place: the n body bytes are already at
// frame[BK3632_FRAME_BODY]; writes AA, n and the sum around them. The frame is
// n + BK3632_FRAME_EXTRA bytes long.
void bk3632_frame_finish(__xdata uint8_t *frame, uint8_t n);

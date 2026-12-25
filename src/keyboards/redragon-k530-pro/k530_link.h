#pragma once

// BK3632 wire primitives of the `default` image (k530_link.c): transmit only,
// because the module of this board never answers. Each frame is sent once in
// push-pull drive; MISO and ACK are never read. The bytes of a frame go out
// with interrupts off and the LED sinks off.

#include <stdint.h>
#include "bk3632_frame.h"

// Sends len bytes with the full MOT/CS sequence.
void k530_link_send(uint8_t *data, uint8_t len);

// The frame, and the data bytes in it, without cmd
// (k530_link_frame() writes it).
extern __xdata uint8_t k530_link_buf[BK3632_FRAME_MAX];
#define k530_link_data (&k530_link_buf[BK3632_FRAME_BODY + 1])

// Sends the frame with cmd and the first n bytes of k530_link_data (n <= 28).
void k530_link_frame(uint8_t cmd, uint8_t n);

// Sends the frame with cmd and two data bytes. It and the two functions below
// overwrite k530_link_data.
void k530_link_short(uint8_t cmd, uint8_t d0, uint8_t d1);

// BK3632_CMD_USB_MODE [1, 0].
void k530_link_usb_mode(void);

// BK3632_CMD_HOST_LEDS [leds & 7, 0]: host lock LEDs (bit 0 Num, 1 Caps, 2 Scroll).
void k530_link_host_leds(uint8_t leds);

// MOT latch 0, then output: MOT stays low until the next frame releases it.
void k530_link_mot_hold_low(void);

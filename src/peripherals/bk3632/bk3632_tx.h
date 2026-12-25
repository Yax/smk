#pragma once

#include <stdint.h>
#include "bk3632_frame.h"

// Transmit-only BK3632 link (module bk3632-tx) for boards whose BK3632 never
// answers: each frame is sent once in push-pull drive, MISO and ACK are never
// read. The whole frame runs with interrupts off, and the board's
// user_matrix_sinks_off() hook runs first, inside that section.

// Sends len bytes with the full MOT/CS sequence.
void bk3632_tx_send(uint8_t *data, uint8_t len);

// The frame, and the data bytes in it, without cmd (bk3632_tx_frame() writes
// it). bk3632_tx_usb_mode() and bk3632_tx_host_leds() overwrite the data bytes.
extern __xdata uint8_t bk3632_tx_buf[BK3632_FRAME_MAX];
#define bk3632_tx_data (&bk3632_tx_buf[BK3632_FRAME_BODY + 1])

// Sends the frame with cmd and the first n bytes of bk3632_tx_data (n <= 28).
void bk3632_tx_frame(uint8_t cmd, uint8_t n);

// BK3632_CMD_USB_MODE [1, 0].
void bk3632_tx_usb_mode(void);

// BK3632_CMD_HOST_LEDS [leds & 7, 0]: host lock LEDs (bit 0 Num, 1 Caps, 2 Scroll).
void bk3632_tx_host_leds(uint8_t leds);

// MOT latch 0, then output: MOT stays low until the next frame releases it.
void bk3632_tx_mot_hold_low(void);

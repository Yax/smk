#pragma once

#include <stdint.h>

// Transmit-only BK3632 link (module bk3632-tx) for boards whose BK3632 never
// answers: each frame is sent once in push-pull drive, MISO and ACK are never
// read. The whole frame runs with interrupts off, and the board's
// user_matrix_sinks_off() hook runs first, inside that section.

// Sends len bytes with the full MOT/CS sequence.
void bk3632_tx_send(uint8_t *data, uint8_t len);

// Sends AA, n + 1, cmd, payload[0..n-1], checksum (n <= 28).
void bk3632_tx_frame(uint8_t cmd, const uint8_t *payload, uint8_t n);

// cmd 0x06 [1, 0]: USB mode.
void bk3632_tx_usb_mode(void);

// cmd 0x07 [leds & 7, 0]: host lock LEDs (bit 0 Num, 1 Caps, 2 Scroll).
void bk3632_tx_host_leds(uint8_t leds);

// cmd 0x0B [0, 0] and cmd 0x0C [0, 0]: wake and wake nudge.
void bk3632_tx_wake(void);
void bk3632_tx_wake_nudge(void);

// MOT latch 0, then output: MOT stays low until the next frame releases it.
void bk3632_tx_mot_hold_low(void);

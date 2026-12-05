#pragma once

#include <stdbool.h>
#include <stdint.h>

bool bb_spi_xfer(uint8_t *data, int len);

void bb_spi_recv(uint8_t *data, int len);

// Sends len bytes once with the full MOT/CS sequence; never reads MISO and never
// waits on ACK. Push-pull with the proven K530 timing on boards that define
// RF_BB_SPI_PUSHPULL, else the open-drain burst of bb_spi_xfer.
void bb_spi_send(uint8_t *data, uint8_t len);

// MOT latch 0, then output: the BK3632 sees MOT held low until the next
// bb_spi_send, which releases it to its idle input as usual.
void bb_spi_mot_hold_low(void);

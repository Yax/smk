#include "bk3632_frame.h"

#define FRAME_MAGIC 0xAA
#define SUM_BASE    0x55

void bk3632_frame_finish(__xdata uint8_t *frame, uint8_t n)
{
    uint8_t sum = SUM_BASE - FRAME_MAGIC - n;

    *frame++ = FRAME_MAGIC;
    *frame++ = n;
    while (n--) {
        sum -= *frame++;
    }
    *frame = sum;
}

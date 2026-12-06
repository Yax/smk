#include "nvm.h"
#include "flash.h"
#include <stdbool.h>
#include <stdint.h>

// NVM_RECORD_VERSION (a board's cc_args): a board bumps it when its saved
// settings must be dropped once (e.g. new defaults). It changes the second
// magic byte, so a record of another version fails header_valid(): the board
// boots its defaults (RAM only) and the sector is rewritten at the next
// settings save, never at boot. 0 = the original magic 5A A5.
#ifndef NVM_RECORD_VERSION
#    define NVM_RECORD_VERSION 0
#endif
_Static_assert(NVM_RECORD_VERSION >= 0 && NVM_RECORD_VERSION <= 0xFF && (0xA5u ^ NVM_RECORD_VERSION) != 0xFFu,
               "NVM_RECORD_VERSION must fit a byte and must not make the magic look like erased flash");

#define CFG_MAGIC0 0x5Au
#define CFG_MAGIC1 (uint8_t)(0xA5u ^ (NVM_RECORD_VERSION))
#define CFG_HDR    3u

#define RECORD_AT(offset) (uint16_t)(NVM_BASE + (offset))
#define PAYLOAD_AT        RECORD_AT(CFG_HDR)

_Static_assert(NVM_CAPACITY >= 1u, "the sector is too small to hold a record");

#define NVM_LEN_CAN_OVERRUN (NVM_CAPACITY < 255u)

static uint8_t checksum(const __xdata uint8_t *src, uint8_t len)
{
    uint8_t sum = 0;
    for (uint8_t i = 0; i < len; i++) {
        sum += src[i];
    }
    return sum;
}

static __xdata uint8_t frame[CFG_HDR];

static bool header_valid(uint8_t len)
{
    flash_read_into(NVM_WINDOW, RECORD_AT(0), frame, CFG_HDR);
    return frame[0] == CFG_MAGIC0 && frame[1] == CFG_MAGIC1 && frame[2] == len;
}

bool nvm_load(__xdata uint8_t *dst, uint8_t len)
{
#if NVM_LEN_CAN_OVERRUN
    if (len > NVM_CAPACITY) {
        return false;
    }
#endif
    if (!header_valid(len)) {
        return false;
    }

    flash_read_into(NVM_WINDOW, PAYLOAD_AT, dst, len);

    flash_read_into(NVM_WINDOW, RECORD_AT(CFG_HDR + len), frame, 1);
    return frame[0] == checksum(dst, len);
}

void nvm_save(const __xdata uint8_t *src, uint8_t len)
{
#if NVM_LEN_CAN_OVERRUN
    if (len > NVM_CAPACITY) {
        return;
    }
#endif
    if (header_valid(len) && flash_matches(NVM_WINDOW, PAYLOAD_AT, src, len)) {
        return;
    }

    flash_erase(NVM_WINDOW, RECORD_AT(0));

    frame[0] = CFG_MAGIC0;
    frame[1] = CFG_MAGIC1;
    frame[2] = len;
    flash_program_from(NVM_WINDOW, RECORD_AT(0), frame, CFG_HDR);
    flash_program_from(NVM_WINDOW, PAYLOAD_AT, src, len);

    frame[0] = checksum(src, len);
    flash_program_from(NVM_WINDOW, RECORD_AT(CFG_HDR + len), frame, 1);
}

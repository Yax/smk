#pragma once

#include <stdint.h>

// EXF0 trigger encodings for INT4 and the IENC pin selection. Transcribed from
// the stock firmware's sleep entry: the datasheet does not document these two
// registers, so the values are known to work rather than known to be minimal.
#define EXTINT4_TRIG_LOW     0x00
#define EXTINT4_TRIG_FALLING 0x40
#define EXTINT4_TRIG_BOTH    0xC0
#define EXTINT4_IENC_DEFAULT 0xF3

// arms INT4 with the stock default (IENC_DEFAULT, falling edge).
void extint_wake_arm(void);

// arms INT4 with a board-chosen pin selection and trigger.
void extint_wake_arm_cfg(uint8_t ienc, uint8_t exf0);

void extint_wake_disable(void);

void extint_wake_clear(void);

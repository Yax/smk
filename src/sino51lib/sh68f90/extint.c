#include "extint.h"
#include "sh68f90.h"

// INT4's edge and trigger-mode encodings. Transcribed from the stock firmware's
// sleep entry - the datasheet does not document these two registers, so the
// values are known to work rather than known to be minimal.
#define IENC_INT4_CONFIG     0xF3
#define EXTINT4_TRIG_FALLING 0x40
#define EXTINT4_TRIG_BOTH    0xC0

// A board can wake on both edges with -DEXTINT4_WAKE_TRIG=EXTINT4_TRIG_BOTH.
#ifndef EXTINT4_WAKE_TRIG
#    define EXTINT4_WAKE_TRIG EXTINT4_TRIG_FALLING
#endif

void extint_wake_clear(void)
{
    EXF1 = 0;
}

void extint_wake_arm(void)
{
    extint_wake_clear();
    IENC = IENC_INT4_CONFIG;
    EXF0 = EXTINT4_WAKE_TRIG;
    EX4  = 1;
}

void extint_wake_disable(void)
{
    EX4 = 0;
    extint_wake_clear();
}

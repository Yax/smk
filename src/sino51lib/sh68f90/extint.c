#include "extint.h"
#include "sh68f90.h"

void extint_wake_clear(void)
{
    EXF1 = 0;
}

void extint_wake_arm_cfg(uint8_t ienc, uint8_t exf0)
{
    extint_wake_clear();
    IENC = ienc;
    EXF0 = exf0;
    EX4  = 1;
}

void extint_wake_arm(void)
{
    extint_wake_arm_cfg(EXTINT4_IENC_DEFAULT, EXTINT4_TRIG_FALLING);
}

void extint_wake_disable(void)
{
    EX4 = 0;
    extint_wake_clear();
}

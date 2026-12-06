#include "extint.h"
#include "sh68f881.h"

void extint_wake_arm(void) {}

void extint_wake_arm_cfg(uint8_t ienc, uint8_t exf0)
{
    (void)ienc;
    (void)exf0;
}

void extint_wake_disable(void) {}

void extint_wake_clear(void) {}

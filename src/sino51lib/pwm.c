#include "pwm_hw.h"

// TICK_BOARD: the image has its own handler (smk/tick.h).
#if PWM_HW_PRESENT && !defined(TICK_BOARD)

#    include "interrupts.h"

void pwm_interrupt_handler(void) __interrupt(PWM_VECTOR) {}

#endif

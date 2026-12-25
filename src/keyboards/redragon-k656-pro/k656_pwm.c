#include "k656_pwm.h"
#include <stdint.h>

#define PWM_ROW_CON(row, pr, pg, pb) \
    pr##CON = con;                   \
    pg##CON = con;                   \
    pb##CON = con;

void k656_pwm_all_off(uint8_t con)
{
    K656_PWM_ROWS(PWM_ROW_CON)
}

#define PWM_ROW_EMPTY(row, pr, pg, pb)                                              \
    SET_PWM_DUTY(pr, K656_PWM_START(first, row, 0), K656_PWM_START(first, row, 0)); \
    SET_PWM_DUTY(pg, K656_PWM_START(first, row, 1), K656_PWM_START(first, row, 1)); \
    SET_PWM_DUTY(pb, K656_PWM_START(first, row, 2), K656_PWM_START(first, row, 2));

void k656_pwm_empty_pulses(uint8_t first)
{
    K656_PWM_ROWS(PWM_ROW_EMPTY)
}

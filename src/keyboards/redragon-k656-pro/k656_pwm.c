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

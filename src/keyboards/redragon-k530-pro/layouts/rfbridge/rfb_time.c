#include "rfb_time.h"
#include "interrupts.h"
#include "pwm.h"
#include "kbdef.h"
#include "rfb_leds.h"
#include "settings.h"
#include "led_effect.h"

#define PWM_CLK_DIV_64 0b110
#define PWM_IF         (1 << 5) // PWMxIF, cleared by writing 0
#define TIME_PERD      3750u    // 24 MHz / 64 / 3750 = 100 Hz
_Static_assert(FREQ_SYS == 24000000, "rfb_time: TIME_PERD assumes a 24 MHz system clock");

volatile __data uint16_t rfb_time_10ms;
static volatile __data uint16_t time_hi; // high word of rfb_time_now32()

void rfb_time_init(void)
{
    rfb_time_10ms = 0;
    time_hi       = 0;
    // Bank 2 drives no pin: every PWM2yCON keeps PWM2ySS = 0 (user_init.c).
    PWM20CON  = PWM_CON_OFF;
    PWM21CON  = PWM_CON_OFF;
    PWM22CON  = PWM_CON_OFF;
    PWM23CON  = PWM_CON_OFF;
    PWM24CON  = PWM_CON_OFF;
    PWM25CON  = PWM_CON_OFF;
    PWM2PERDH = (uint8_t)(TIME_PERD >> 8); // high byte first (datasheet)
    PWM2PERDL = (uint8_t)TIME_PERD;
    PWM20CON  = (uint8_t)(PWM_MODE_ENABLE | PWM_INT_ENABLE | PWM_CLK_DIV_64);
    IEN1 |= _EPWM2;
}

void rfb_time_interrupt_handler(void) __interrupt(_INT_PWM2)
{
    PWM20CON &= (uint8_t)~PWM_IF;
    if (++rfb_time_10ms == 0) {
        time_hi++;
    }
    // LED power guard: on battery with P7.6 = 0 the LEDs go dark within
    // 10 ms even while the main loop is busy in a long op (cable pulled while
    // P7.6 was 0). The next subframe raises no sink; the main loop's gate
    // (rfb_leds_power) lights them again only BOOST_SETTLE_MS after P7.6 = 1.
    if (rfb_leds_pwr != RFB_PWR_DOWN && !rfb_leds_p76 && !(P7 & CABLE_DETECT_P7_5)) {
        rfb_leds_pwr             = RFB_PWR_DOWN;
        user_settings.led_effect = FX_OFF;
    }
}

uint16_t rfb_time_now(void)
{
    uint16_t t;
    __critical
    {
        t = rfb_time_10ms;
    }
    return t;
}

uint32_t rfb_time_now32(void)
{
    uint32_t t;
    __critical
    {
        t = ((uint32_t)time_hi << 16) | rfb_time_10ms;
    }
    return t;
}

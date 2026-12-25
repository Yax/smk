#include "k656_tick.h"
#include "k656_backlight.h"
#include "k656_status_leds.h"
#include "indicators.h"
#include "kbdef.h"
#include "gpio.h"
#include "k656_pwm.h"
#include "interrupts.h"
#include "matrix.h"
#include "tick.h"
#include "timer.h"
#include "user_matrix.h"
#include <stdint.h>
#include <stdbool.h>

// Tick of the `default` image (TICK_BOARD, smk/tick.h): LED multiplex, key scan
// and time base, one column per PWM period, all in the PWM0 period interrupt.
// The PWM groups run free. What the LEDs show: k656_backlight.c (keys) and
// k656_status_leds.c.
//
// An LED is on while its column is low AND its PWM pin is high. Nothing but
// the PWM duty limits the current, so these rules protect the LEDs:
//
//   - One column is low per PWM period, and each period has one pulse of at most
//     LED_VALUE_MAX counts: 796 / (19 x 1440) = 2.91 % per LED, stock's maximum.
//     DUTY2 is DUTY1 + value; the value is clamped in k656_led_write(), the only
//     writer of led_frame[], and the interrupt only copies led_frame[].
//   - The pulse starts LED_SLOT_START counts (12 us) after the period start. The
//     interrupt changes the column in that dark gap. It has the highest
//     priority, so only short critical sections delay it.
//   - The hardware loads the duty registers at each period start (datasheet
//     8.2.1): the interrupt selects column n and writes the duties of n + 1.
//   - If the CPU hangs, one column stays low with at most 796 / 1440 = 55 % until
//     the watchdog (64 ms, WATCHDOG_PERIOD in meson.build). Only the main loop
//     and the delay loops kick it, never this interrupt.
//   - tick_pause() and indicators_pwm_disable(): all columns high, then the PWM
//     off (the jump to the bootloader in smk/usb.c).
//
// Order in the interrupt: the rows of the column that is still low are read
// first (its pulses are over, the next ones have not started), then the columns
// change.
//
// Length (release image, cycles counted at 24 MHz, not measured): 65-68 us, 107 us
// when column 18 ends the frame in which the debounce accepts a key change.

#define LED_SLOT_START 72 // DUTY1 of the first channel, PWM counts of 1/6 us (12 us)

_Static_assert(LED_SLOT_PERIOD == 1440 && LED_SLOTS == 19, "check TIMER_TICK_US, MATRIX_SCAN_PERIOD_US and LED_VALUE_MAX");
// Not above stock: 1020 of 1080 counts, once per 5849 us frame = 2.91 %.
_Static_assert(LED_VALUE_MAX * 10000UL <= 291UL * LED_SLOTS * LED_SLOT_PERIOD, "LED on-time above 2.91 %");
// The last pulse ends well before the period does; every DUTY1 fits in a byte.
_Static_assert(LED_SLOT_START + 17 + LED_VALUE_MAX + 300 < LED_SLOT_PERIOD, "pulse too close to the period end");
_Static_assert(LED_SLOT_START + 17 <= 255, "DUTY1 high byte must be 0");

#define LED_INIT(pwm, start) SET_PWM_DUTY(pwm, (start), (start));
#define LED_ROW_INIT(r, pr, pg, pb)                    \
    LED_INIT(pr, K656_PWM_START(LED_SLOT_START, r, 0)) \
    LED_INIT(pg, K656_PWM_START(LED_SLOT_START, r, 1)) \
    LED_INIT(pb, K656_PWM_START(LED_SLOT_START, r, 2))

// High byte first (datasheet).
#define LED_COPY(pwm)      \
    pwm##DUTY2H = *duty++; \
    pwm##DUTY2L = *duty++;
#define LED_ROW_COPY(r, pr, pg, pb) \
    LED_COPY(pr)                    \
    LED_COPY(pg)                    \
    LED_COPY(pb)

// Interrupt priorities, bits as in IEN1 (level = IPH, IPL): PWM0 3, USB 1.
// Everything else, Timer 2 too, stays at 0. 0 = the reset value.
#define IPH1_TICK (uint8_t)(_EPWM0)
#define IPL1_TICK (uint8_t)(_EPWM0 | _EUSB)

// DUTY2 of every channel, high byte first: [column][row][R, G, B]. Written by
// k656_led_write() only, read by the interrupt. Not static: a test hook.
__xdata uint8_t led_frame[LED_SLOTS][MATRIX_ROWS][3][2];

// For the interrupt only, at direct addresses for speed.
static __data uint8_t slot_col;  // the column that is low
static __data uint8_t slot_next; // the one after it
static __data uint8_t slot_div;  // slots since the last tick count

// All columns high first, then the PWM off: the order of the stock firmware.
static void tick_leds_off(void)
{
    user_matrix_cols_deselect_all();
    k656_pwm_all_off(LED_CON_OFF);
}

// The pins switch to the PWM while the counters stand (output low), then the
// three counters start a few CPU cycles apart. PWM0 is last: when its interrupt
// comes, the other two groups have started their new period too.
static void pwm_start(void)
{
    PWM01CON = LED_CON_ON;
    PWM02CON = LED_CON_ON;
    PWM03CON = LED_CON_ON;
    PWM04CON = LED_CON_ON;
    PWM05CON = LED_CON_ON;

    PWM11CON = LED_CON_ON;
    PWM12CON = LED_CON_ON;
    PWM13CON = LED_CON_ON;
    PWM14CON = LED_CON_ON;
    PWM15CON = LED_CON_ON;

    PWM21CON = LED_CON_ON;
    PWM22CON = LED_CON_ON;
    PWM23CON = LED_CON_ON;
    PWM24CON = LED_CON_ON;
    PWM25CON = LED_CON_ON;

    PWM20CON = LED_CON_GROUP;
    PWM10CON = LED_CON_GROUP;
    PWM00CON = LED_CON_PWM00;
}

// The 18 duties of column `col`: they count from the next period start on.
static inline void duties_write(uint8_t col)
{
    const __xdata uint8_t *duty = &led_frame[col][0][0][0];

    K656_PWM_ROWS(LED_ROW_COPY)
}

// Main loop only. The interrupt must not see half a duty (0x02FF -> 0x0300 could
// read as 0x03FF, above the cap), and it may be late by less than 4 us (the
// column change comes before the pulse): one short critical section per duty.
void k656_led_write(uint8_t col, uint8_t row, const __xdata uint16_t *val)
{
    __xdata uint8_t *duty  = &led_frame[col][row][0][0];
    uint8_t          start = (uint8_t)K656_PWM_START(LED_SLOT_START, row, 0);

    for (uint8_t c = 0; c < 3; c++) {
        uint16_t v = *val++;
        if (v > LED_VALUE_MAX) {
            v = LED_VALUE_MAX;
        }
        v += start++;

        const uint8_t high = (uint8_t)(v >> 8);
        const uint8_t low  = (uint8_t)v;
        __critical
        {
            duty[0] = high;
            duty[1] = low;
        }
        duty += 2;
    }
}

void pwm_interrupt_handler(void) __interrupt(PWM_VECTOR)
{
    // First the column change: it must be over before the first pulse starts,
    // 12 us after the period start (LED_SLOT_START).
    const uint8_t rows = user_matrix_read_rows();
    KB_COLS_HIGH();
    user_matrix_col_select(slot_next);

    PWM00CON = LED_CON_PWM00; // clears PWM0IF; the other bits do not change

    const uint8_t col = slot_col;
    slot_col          = slot_next;
    if (++slot_next >= LED_SLOTS) {
        slot_next = 0;
    }
    duties_write(slot_next);

    matrix_scan_feed(col, rows);
    if (col == LED_SLOTS - 1) {
        matrix_scan_commit();
    }

    if (++slot_div >= TICK_SLOTS) {
        slot_div = 0;
        timer_tick();
    }
}

static void frame_clear(void)
{
    static __xdata uint16_t off[3];

    off[0] = off[1] = off[2] = 0;
    for (uint8_t col = 0; col < LED_SLOTS; col++) {
        for (uint8_t row = 0; row < MATRIX_ROWS; row++) {
            k656_led_write(col, row, off);
        }
    }
}

void indicators_init()
{
    tick_leds_off();
    k656_backlight_init();
    k656_status_leds_init();
    frame_clear(); // before the tick starts
}

// Starts dark: all columns high, all duties off. The first interrupt reads idle
// rows as column 18, selects column 0 (still off) and writes column 1.
static void tick_start(void)
{
    __critical
    {
        tick_leds_off();

        K656_PWM_PERIOD_SET(LED_SLOT_PERIOD);
        K656_PWM_ROWS(LED_ROW_INIT)

        slot_col  = LED_SLOTS - 1;
        slot_next = 0;
        slot_div  = 0;

        IPH1 = IPH1_TICK;
        IPL1 = IPL1_TICK;

        pwm_start();
        IEN1 |= _EPWM0;
    }
}

void tick_init(void)
{
    tick_start();
}

// Tick off, LEDs off, priorities back to the reset value (for the bootloader).
void tick_pause(void)
{
    IEN1 &= (uint8_t)~_EPWM0;
    tick_leds_off();
    __critical
    {
        IPH1 = 0;
        IPL1 = 0;
    }
}

void tick_resume(void)
{
    tick_start();
}

void tick_dispatch(void)
{
    // Timer 2 is never enabled in this image.
}

void indicators_pwm_disable()
{
    tick_leds_off();
}

void indicators_pwm_enable()
{
    // Nothing: only tick_resume() starts the PWM.
}

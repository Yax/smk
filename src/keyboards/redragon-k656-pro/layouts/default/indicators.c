#include "indicators.h"
#include "k656_leds.h"
#include "kbdef.h"
#include "gpio.h"
#include "pwm.h"
#include "interrupts.h"
#include "matrix.h"
#include "tick.h"
#include "user_matrix.h"
#include <stdint.h>
#include <stdbool.h>

// Tick of the `default` image (TICK_BOARD, smk/tick.h): LED multiplex, key scan
// and time base, one column per PWM period, all in the PWM0 period interrupt.
// The PWM groups run free. Logic of the indicators: k656_leds.c.
//
// An LED is on while its column is low AND its PWM pin is high. Nothing but
// the PWM duty limits the current, so these rules protect the LEDs:
//
//   - One column is low per PWM period, and each period has one pulse of at most
//     LED_VALUE_MAX counts: 796 / (19 x 1440) = 2.91 % per LED, stock's maximum.
//     DUTY2 is DUTY1 + value and the value is clamped where it is written.
//   - The pulse starts LED_START counts (12 us) after the period start. The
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

#define LED_START 72 // DUTY1 of the first channel, PWM counts of 1/6 us (12 us)

_Static_assert(LED_PERIOD == 1440 && LED_SLOTS == 19, "check TICK_US, MATRIX_SCAN_PERIOD_US and LED_VALUE_MAX");
// Not above stock: 1020 of 1080 counts, once per 5849 us frame = 2.91 %.
_Static_assert(LED_VALUE_MAX * 10000UL <= 291UL * LED_SLOTS * LED_PERIOD, "LED on-time above 2.91 %");
// The last pulse ends well before the period does; every DUTY1 fits in a byte.
_Static_assert(LED_START + 17 + LED_VALUE_MAX + 300 < LED_PERIOD, "pulse too close to the period end");
_Static_assert(LED_START + 17 <= 255, "DUTY1 high byte must be 0");

// Rows and their channels: X(row, R, G, B, DUTY1 of R). Each channel starts one
// count after the one before, as stock.
#define LED_ROWS(X)                           \
    X(0, PWM20, PWM21, PWM22, LED_START)      \
    X(1, PWM23, PWM24, PWM25, LED_START + 3)  \
    X(2, PWM10, PWM11, PWM12, LED_START + 6)  \
    X(3, PWM13, PWM14, PWM15, LED_START + 9)  \
    X(4, PWM03, PWM04, PWM05, LED_START + 12) \
    X(5, PWM00, PWM01, PWM02, LED_START + 15)

#define LED_ROW_INIT(r, pr, pg, pb, start)      \
    SET_PWM_DUTY(pr, (start), (start));         \
    SET_PWM_DUTY(pg, (start) + 1, (start) + 1); \
    SET_PWM_DUTY(pb, (start) + 2, (start) + 2);

// High byte first (datasheet).
#define LED_ON(pwm, start, value)                   \
    do {                                            \
        const uint16_t duty = (start) + (value);    \
        pwm##DUTY2H         = (uint8_t)(duty >> 8); \
        pwm##DUTY2L         = (uint8_t)duty;        \
    } while (0)
#define LED_OFF(pwm, start)             \
    do {                                \
        pwm##DUTY2H = 0;                \
        pwm##DUTY2L = (uint8_t)(start); \
    } while (0)

#define LED_ROW_KEYS(r, pr, pg, pb, start) \
    if (rows & (1 << (r))) {               \
        LED_ON(pr, (start), val_r);        \
        LED_ON(pg, (start) + 1, val_g);    \
        LED_ON(pb, (start) + 2, val_b);    \
    } else {                               \
        LED_OFF(pr, (start));              \
        LED_OFF(pg, (start) + 1);          \
        LED_OFF(pb, (start) + 2);          \
    }

#define LED_IND(pwm, start, on)              \
    if (on) {                                \
        LED_ON(pwm, (start), LED_VALUE_MAX); \
    } else {                                 \
        LED_OFF(pwm, (start));               \
    }
#define LED_ROW_IND(pr, pg, pb, start, bits) \
    LED_IND(pr, (start), (bits) & 1)         \
    LED_IND(pg, (start) + 1, (bits) & 2)     \
    LED_IND(pb, (start) + 2, (bits) & 4)

// As stock (0xC4E1 / 0xC6B5): MOD = 0 always when SS is set.
#define LED_CON_GROUP (uint8_t)(PWM_MODE_ENABLE | PWM_SS | PWM_CLK_DIV_4)
#define LED_CON_PWM00 (uint8_t)(LED_CON_GROUP | PWM_INT_ENABLE)
#define LED_CON_ON    (uint8_t)(PWM_SS)
#define LED_CON_OFF   (uint8_t)(PWM_MOD | PWM_CLK_DIV_4) // pin = GPIO, latch 0

// Interrupt priorities, bits as in IEN1 (level = IPH, IPL): PWM0 3, USB 1.
// Everything else, Timer 2 too, stays at 0. 0 = the reset value.
#define IPH1_TICK (uint8_t)(_EPWM0)
#define IPL1_TICK (uint8_t)(_EPWM0 | _EUSB)

// Key LEDs per column, bit n = row n (NOTES 11; indicators not included).
static const uint8_t __code key_rows[LED_SLOTS] = {
    0x3F, 0x3F, 0x3F, 0x1F, 0x1F, 0x3F, 0x1F, 0x1F, 0x3F, 0x3F, // c0-c9
    0x3F, 0x0F, 0x07, 0x3F, 0x31, 0x3F, 0x3F, 0x3F, 0x17,       // c10-c18
};

// Written by the main loop (k656_leds.c) with the interrupts off; read by the
// interrupt. Key values R, G, B; indicator bits 0 R, 1 G, 2 B per position.
volatile __xdata uint16_t k656_key_val[3];
volatile uint8_t          k656_ind_c4r5;
volatile uint8_t          k656_ind_c14r2;
volatile uint8_t          k656_ind_c14r3;

volatile uint16_t k656_ticks;

// For the interrupt only, at direct addresses for speed.
static __data uint8_t  slot_col;            // the column that is low
static __data uint8_t  slot_next;           // the one after it
static __data uint8_t  slot_div;            // slots since the last tick count
static __data uint16_t val_r, val_g, val_b; // key values of the slot

static void pwm_off(void)
{
    PWM00CON = LED_CON_OFF;
    PWM01CON = LED_CON_OFF;
    PWM02CON = LED_CON_OFF;
    PWM03CON = LED_CON_OFF;
    PWM04CON = LED_CON_OFF;
    PWM05CON = LED_CON_OFF;

    PWM10CON = LED_CON_OFF;
    PWM11CON = LED_CON_OFF;
    PWM12CON = LED_CON_OFF;
    PWM13CON = LED_CON_OFF;
    PWM14CON = LED_CON_OFF;
    PWM15CON = LED_CON_OFF;

    PWM20CON = LED_CON_OFF;
    PWM21CON = LED_CON_OFF;
    PWM22CON = LED_CON_OFF;
    PWM23CON = LED_CON_OFF;
    PWM24CON = LED_CON_OFF;
    PWM25CON = LED_CON_OFF;
}

// All columns high first, then the PWM off: the order of the stock firmware.
static void leds_off(void)
{
    user_matrix_cols_deselect_all();
    pwm_off();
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
    const uint8_t rows = key_rows[col];

    val_r = k656_key_val[0];
    val_g = k656_key_val[1];
    val_b = k656_key_val[2];
    if (val_r > LED_VALUE_MAX) {
        val_r = LED_VALUE_MAX;
    }
    if (val_g > LED_VALUE_MAX) {
        val_g = LED_VALUE_MAX;
    }
    if (val_b > LED_VALUE_MAX) {
        val_b = LED_VALUE_MAX;
    }

    LED_ROWS(LED_ROW_KEYS)

    // The indicator positions are not in key_rows[]: written off above.
    if (col == 4) {
        const uint8_t c4r5 = k656_ind_c4r5;
        LED_ROW_IND(PWM00, PWM01, PWM02, LED_START + 15, c4r5)
    } else if (col == 14) {
        const uint8_t c14r2 = k656_ind_c14r2;
        const uint8_t c14r3 = k656_ind_c14r3;
        LED_ROW_IND(PWM10, PWM11, PWM12, LED_START + 6, c14r2)
        LED_ROW_IND(PWM13, PWM14, PWM15, LED_START + 9, c14r3)
    }
}

void pwm_interrupt_handler(void) __interrupt(PWM_VECTOR)
{
    // First the column change: it must be over before the first pulse starts,
    // 12 us after the period start (LED_START).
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
        k656_ticks++;
    }
}

void indicators_init()
{
    k656_key_val[0] = 0;
    k656_key_val[1] = 0;
    k656_key_val[2] = 0;
    k656_ind_c4r5   = 0;
    k656_ind_c14r2  = 0;
    k656_ind_c14r3  = 0;
    k656_ticks      = 0;

    leds_off();
    k656_leds_init();
}

// Starts dark: all columns high, all duties off. The first interrupt reads idle
// rows as column 18, selects column 0 (still off) and writes column 1.
static void tick_start(void)
{
    __critical
    {
        leds_off();

        PWM0PERDH = (uint8_t)(LED_PERIOD >> 8);
        PWM0PERDL = (uint8_t)LED_PERIOD;
        PWM1PERDH = (uint8_t)(LED_PERIOD >> 8);
        PWM1PERDL = (uint8_t)LED_PERIOD;
        PWM2PERDH = (uint8_t)(LED_PERIOD >> 8);
        PWM2PERDL = (uint8_t)LED_PERIOD;

        LED_ROWS(LED_ROW_INIT)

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
    leds_off();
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
    leds_off();
}

void indicators_pwm_enable()
{
    // Nothing: only tick_resume() starts the PWM.
}

#include "tick.h"

#ifdef TICK_BOARD

// The image drives its key scan and LEDs from its own interrupt: it defines
// tick_init(), tick_pause() and tick_resume() itself. The Timer 2 handler
// (systick.c) is still linked and calls this, but Timer 2 is never enabled.
void tick_dispatch(void) {}

#else

#include "systick.h"
#include "matrix.h"
#include "indicators.h"
#include "keyboard.h"
#include "sleep.h"
#include "timer.h"
#include "kbdef.h"
#include <stdbool.h>
#include <stdint.h>

#ifdef MATRIX_SCAN_FEED
#    error "MATRIX_SCAN_FEED needs TICK_BOARD: this Timer 2 tick calls matrix_scan_full(), which is not built (matrix.h)"
#endif

// subframes must outnumber the scans, or the refresh rate is the scan rate divided by the subframe count.
#ifndef LED_SUBFRAMES_PER_SCAN
#    define LED_SUBFRAMES_PER_SCAN 1
#endif

static volatile bool    scan_due;
static volatile uint8_t subframes_since_scan;

void tick_init(void)
{
    scan_due             = true;
    subframes_since_scan = 0;

    systick_init();
}

static void run_matrix_scan(void)
{
    systick_arm(SYSTICK_SLOT_MATRIX_SCAN);
    matrix_scan_full();
}

static void run_led_subframe(void)
{
    systick_arm(SYSTICK_SLOT_LED_SUBFRAME);

    indicators_pre_update();
    const bool frame_wrapped = indicators_update_step(&keyboard_state, 0);
    indicators_post_update();

    timer_tick();
    sleep_note_frame(frame_wrapped);
}

void tick_dispatch(void)
{
    if (scan_due) {
        scan_due             = false;
        subframes_since_scan = 0;
        run_matrix_scan();
        return;
    }

    run_led_subframe();

    if (++subframes_since_scan >= LED_SUBFRAMES_PER_SCAN) {
        scan_due = true;
    }
}

void tick_pause(void)
{
    systick_pause();
}

void tick_resume(void)
{
    systick_resume();
}

#endif // TICK_BOARD

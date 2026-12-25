#include "sleep.h"

#ifndef SLEEP_ENABLE
typedef int sleep_disabled_placeholder_t;
#else

#    include "indicators.h"
#    include "tick.h"
#    include "power.h"
#    include "usb.h"
#    include "user_sleep.h"
#    ifdef RF_ENABLED
#        include "rf_controller.h"
#        include "keyboard.h"
#        include "delay.h"
#    endif

#    include <stdbool.h>
#    include <stdint.h>

#    include "kbdef.h"

#    ifdef SLEEP_IDLE_S

#        include "timer.h"

#        ifndef TIMER_TICK_US
#            error "SLEEP_IDLE_S needs the clock (TIMER_TICK_US in kbdef.h)"
#        endif

// Main loop only.
static uint16_t inactivity; // seconds
static uint16_t second_mark;
static uint8_t  activity_seen;
static uint8_t  sleep_requested;

void sleep_init(void)
{
    inactivity      = 0;
    activity_seen   = 0;
    sleep_requested = 0;
    second_mark     = timer_read();
}

// Each pass while an RF sleep is possible, and only then: the timeout always meets
// the sleep in the same pass, never later with the cable in or after a key. In any
// other mode sleep_task() notes activity, so the count starts again.
static void count_idle_seconds(void)
{
    if (activity_seen) {
        activity_seen   = 0;
        inactivity      = 0;
        sleep_requested = 0;
        second_mark     = timer_read();
        return;
    }

    if (timer_elapsed(second_mark) >= TIMER_TICKS(1000)) {
        second_mark += TIMER_TICKS(1000);
        if (++inactivity >= SLEEP_IDLE_S) {
            sleep_requested = 1;
        }
    }
}

#    else

// LED frames without a key change before an RF sleep; a board may set its own (kbdef.h).
#        ifndef SLEEP_TIMEOUT
#            define SLEEP_TIMEOUT 21000
#        endif

// `inactivity` is owned by sleep_note_frame(); the main loop only ever reads it
// indirectly via `sleep_requested`. Activity reaches the tick through the
// single-byte `activity_seen` flag, so there is no read-modify-write race on the
// 16-bit counter across contexts.
static volatile uint16_t inactivity;
static volatile uint8_t  activity_seen;
static volatile uint8_t  sleep_requested;

void sleep_init(void)
{
    inactivity      = 0;
    activity_seen   = 0;
    sleep_requested = 0;
}

void sleep_note_frame(bool frame_completed)
{
    if (!frame_completed) {
        return;
    }

    if (activity_seen) {
        activity_seen   = 0;
        inactivity      = 0;
        sleep_requested = 0;
        return;
    }

    if (inactivity < SLEEP_TIMEOUT) {
        if (++inactivity >= SLEEP_TIMEOUT) {
            sleep_requested = 1;
        }
    }
}

#    endif // SLEEP_IDLE_S

void sleep_note_activity(void)
{
    activity_seen = 1;
}

static bool sleep_due(user_sleep_mode_t mode)
{
    switch (mode) {
        case USER_SLEEP_RF:
            return sleep_requested;
        case USER_SLEEP_USB:
            return usb_suspended;
        default:
            return false;
    }
}

#    ifdef RF_ENABLED
#        define RF_RESYNC_TRIES 10

static void rf_resync_after_wake(void)
{
    static uint8_t tries;

    for (tries = RF_RESYNC_TRIES; tries > 0; tries--) {
        rf_wake_nudge();
        delay_ms(10);
        if (rf_update_keyboard_state(&keyboard_state) && keyboard_state.connected) {
            return;
        }
        delay_ms(10);
    }
}
#    endif

void sleep_task(void)
{
    const user_sleep_mode_t mode = user_sleep_supported(); // tracks the conn slider live

#    ifdef SLEEP_IDLE_S
    if (mode == USER_SLEEP_RF) {
        count_idle_seconds();
    }
#    endif

    if (!sleep_due(mode)) {
        if (mode != USER_SLEEP_RF) {
            sleep_note_activity();
        }
        return;
    }

    sleep_requested = 0;

    const powerdown_mode_t powerdown = (mode == USER_SLEEP_USB) ? POWERDOWN_KEEP_USB_ALIVE : POWERDOWN_RELEASE_USB;

#    ifdef RF_ENABLED
    if (powerdown == POWERDOWN_RELEASE_USB) {
        rf_wake();
    }
#    endif

    tick_pause();
    indicators_pwm_disable();

    user_sleep_prepare(); // parks the board's hardware and arms the wake source
    power_enter_powerdown(powerdown);
    user_sleep_wake();

    indicators_pwm_enable();
    tick_resume();

#    ifdef RF_ENABLED
    if (powerdown == POWERDOWN_RELEASE_USB) {
        rf_resync_after_wake();
    }
#    endif

    sleep_note_activity();
}

#endif // SLEEP_ENABLE

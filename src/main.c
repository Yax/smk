#include "reset.h"
#include "clock.h"
#include "peripherals.h"
#include "ldo.h"
#include "watchdog.h"
#include "interrupts.h"
#include "usb.h"
#include "debug.h"
#include "console.h"
#include "matrix.h"
#include "user_matrix.h"
#include "utils.h"
#include "keyboard.h"
#include "user_init.h"
#include "indicators.h"
#include "kb.h"
#include "settings.h"
#include "tick.h"
#include "sleep.h"
#include "diag.h"
#ifdef DEBUG_SINK_UART
#    include "uart.h"
#endif
#ifdef RF_ENABLED
#    include "rf_controller.h"
#endif
#ifdef RFBRIDGE_ENABLE
#    include "rfbridge.h"
#endif
void init(void)
{
    reset_init();
    ldo_init();
    clock_init();
    peripherals_init();
#ifdef DEBUG_SINK_UART
    uart_init();
#endif

    user_init();

    matrix_init();
    keyboard_init();
    usb_init();
    indicators_init();

#ifndef RFBRIDGE_ENABLE
    tick_init();
#else
    // The RF bridge test image starts no timer 2 tick: no key sweep and no
    // LED subframe run in the interrupt, so the link lines and the bridge's
    // timing loops see only the USB interrupt. The sweep is also what clears
    // the LED sinks (user_init sets their latches low while the pins are
    // still inputs), so clear them once here, now that they are outputs.
    user_matrix_sinks_off();
#endif

    EA = 1;
}

static void restore_settings(void)
{
    if (!settings_load()) {
        indicators_apply_defaults();
    }
    indicators_validate_settings();
}

#ifdef RF_ENABLED
static void restore_rf_link(void)
{
    rf_set_link((rf_mode_t)user_settings.rf_link);

    keyboard_state.rf_link   = user_settings.rf_link;
    keyboard_state.connected = 1;
    keyboard_state.paired    = 1;
}
#endif

void main(void)
{
    init();

    dprintf("SMK v" TOSTRING(SMK_VERSION) "\r\n");
    dprintf("KB " KEYBOARD_NAME " / " LAYOUT_NAME "\r\n");
    dprintf("DEVICE vId:" TOSTRING(USB_VID) " pId:" TOSTRING(USB_PID) "\n\r");

    kb_init();

#ifdef RF_ENABLED
    rf_init();
#endif

    restore_settings();
#if DEBUG == 1
    settings_dump();
#endif

    usb_wait_for_enumeration();
#ifndef RFBRIDGE_ENABLE
    // The RF bridge image starts the LEDs only on host request (LEDS op).
    indicators_start();
#endif

#ifdef RF_ENABLED
    restore_rf_link();
#endif

    sleep_init(); // needs the board's GPIO and RF up

    while (1) {
        watchdog_kick();

        kb_update_switches();
        kb_update();
#ifndef RFBRIDGE_ENABLE
        // The RF bridge test image reads no keys (no tick, so no sweep either):
        // the main loop only serves USB and the bridge (the power-on escape
        // runs before main()).
        matrix_task();
#endif

        indicators_render();

        usb_task();
#ifdef RFBRIDGE_ENABLE
        rfbridge_task();
#endif
        settings_task();
        sleep_task();

#if DEBUG == 1
        diag_task();
        interrupts_task();
        console_task();
#endif
    }
}

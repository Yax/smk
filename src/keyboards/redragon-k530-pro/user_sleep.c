#include "user_sleep.h"

#ifdef SLEEP_ENABLE

#    if !defined(K530_SLEEP_USB) && !defined(K530_SLEEP_RF)

// No sleep in this image (default, minimal, ledwalk).
user_sleep_mode_t user_sleep_supported(void)
{
    return USER_SLEEP_NONE;
}

void user_sleep_prepare(void) {}
void user_sleep_wake(void) {}

#    else

#        include "kbdef.h"
#        include "k530_sleep.h"
#        include "user_init.h"
#        include "extint.h"
#        include "power.h"
#        include "usb.h"
#        include "gpio.h"
#        include "delay.h"
#        ifdef K530_SLEEP_RF
#            include "bb_spi.h"
#            include "rf_controller.h"
#        endif
#        ifdef K530_WIRELESS
#            include "k530_wireless.h"
#        endif

// USB sleep (bus suspended, cable in) and RF sleep (released USB, battery),
// pins parked in the stock order (redragon re/NOTES.md "Sleep: full
// sequence"). Every choice that is still open on the hardware is a field of
// k530_sleep_cfg, so a test bench can change it without a new image.

#        ifndef K530_SLEEP_ALLOW_DEFAULT
#            ifdef K530_SLEEP_USB
#                define K530_SLEEP_ALLOW_DEFAULT_USB K530_SLEEP_ALLOW_USB
#            else
#                define K530_SLEEP_ALLOW_DEFAULT_USB 0
#            endif
#            ifdef K530_SLEEP_RF
#                define K530_SLEEP_ALLOW_DEFAULT_RF K530_SLEEP_ALLOW_RF
#            else
#                define K530_SLEEP_ALLOW_DEFAULT_RF 0
#            endif
#            define K530_SLEEP_ALLOW_DEFAULT (K530_SLEEP_ALLOW_DEFAULT_USB | K530_SLEEP_ALLOW_DEFAULT_RF)
#        endif

#        define IENC_ROWS_P70 0xF3 // the five rows + P7.0 (stock)
#        define IENC_ROWS     0xF2 // the five rows only

__xdata k530_sleep_cfg_t k530_sleep_cfg = {
    .allow           = K530_SLEEP_ALLOW_DEFAULT,
    .usb_hfon        = 1,
    .int4_trig_usb   = EXTINT4_TRIG_BOTH,
    .int4_trig_rf    = K530_SLEEP_TRIG_RF,
    .int4_p70        = 1,
    .rf_before       = K530_RF_BEFORE_NONE,
    .rf_after        = K530_RF_AFTER_MOT_LOW,
    .rf_usb_pins_low = 1,
    .k1a_pullup_off  = 1,
};

__xdata k530_sleep_state_t k530_sleep_state;

// sleep_task() calls user_sleep_supported() and then user_sleep_prepare() with
// nothing in between, so prepare and wake use the mode decided here.
// uint8_t, not the enum: one byte the tests can read.
static __xdata uint8_t last_mode;

user_sleep_mode_t user_sleep_supported(void)
{
    const uint8_t allow = k530_sleep_cfg.allow;
    uint8_t       mode  = USER_SLEEP_NONE;

#        ifdef K530_WIRELESS
    // `default`: the transport decides, not the cable. Wireless (battery or a
    // charger) sleeps after the idle timeout; USB never sleeps.
    if ((allow & K530_SLEEP_ALLOW_RF) && k530_wireless_active()) {
        mode = USER_SLEEP_RF;
    }
#        else
    // P7 read as a byte (the simulator models the P7.5 level for byte reads only).
    // The K1 switch never decides: cable and host state only.
    if (P7 & CABLE_DETECT_P7_5) {
#        ifdef K530_SLEEP_USB
        if ((allow & K530_SLEEP_ALLOW_USB) && usb_is_configured()) {
            mode = USER_SLEEP_USB;
        }
#        endif
    } else {
#        ifdef K530_SLEEP_RF
        if (allow & K530_SLEEP_ALLOW_RF) {
            mode = USER_SLEEP_RF;
        }
#        endif
    }
#        ifdef K530_SLEEP_RF
    if (allow & K530_SLEEP_FORCE_RF) {
        mode = USER_SLEEP_RF;
    }
#        endif
#        endif // K530_WIRELESS

    last_mode = mode;
    return (user_sleep_mode_t)mode;
}

void user_sleep_prepare(void)
{
    const uint8_t rf = (last_mode == USER_SLEEP_RF);

    power_set_usb_sleep_hfon(k530_sleep_cfg.usb_hfon);
    power_set_release_usb_pins_low(k530_sleep_cfg.rf_usb_pins_low);

#        ifdef K530_WIRELESS
    if (rf) {
        k530_wireless_sleep_prepare(); // empty key report if a key is down
    }
#        endif
#        ifdef K530_SLEEP_RF
    if (rf && k530_sleep_cfg.rf_before == K530_RF_BEFORE_0B) {
        rf_send_wake();
    }
#        endif

    // LED sinks, columns and the unused outputs: latch low, output, pull-up off.
    GPIO_LOW(0, LED_SINKS_P0);
    GPIO_OUTPUT(0, LED_SINKS_P0);
    GPIO_PULLUP_OFF(0, LED_SINKS_P0);
    GPIO_LOW(1, UNUSED_OUT_P1_MASK);
    GPIO_OUTPUT(1, UNUSED_OUT_P1_MASK);
    GPIO_PULLUP_OFF(1, UNUSED_OUT_P1_MASK);
    GPIO_LOW(2, (uint8_t)(KB_C_P2_MASK | UNUSED_OUT_P2_MASK));
    GPIO_OUTPUT(2, (uint8_t)(KB_C_P2_MASK | UNUSED_OUT_P2_MASK));
    GPIO_PULLUP_OFF(2, (uint8_t)(KB_C_P2_MASK | UNUSED_OUT_P2_MASK));
    GPIO_LOW(3, KB_C_P3_MASK);
    GPIO_OUTPUT(3, KB_C_P3_MASK);
    GPIO_PULLUP_OFF(3, KB_C_P3_MASK);
    GPIO_LOW(4, LED_SINKS_P4);
    GPIO_OUTPUT(4, LED_SINKS_P4);
    GPIO_PULLUP_OFF(4, LED_SINKS_P4);
    GPIO_LOW(5, (uint8_t)(KB_C_P5_MASK | LED_SINKS_P5));
    GPIO_OUTPUT(5, (uint8_t)(KB_C_P5_MASK | LED_SINKS_P5));
    GPIO_PULLUP_OFF(5, (uint8_t)(KB_C_P5_MASK | LED_SINKS_P5));
    GPIO_WRITE(6, 0x00);
    GPIO_OUTPUT(6, LED_SINKS_P6);
    GPIO_PULLUP_OFF(6, LED_SINKS_P6);

    // Rows and P7.0 (the wake pins): input with pull-up. With every column low,
    // any key pulls its row low.
    GPIO_INPUT(7, (uint8_t)(KB_ROWS_P7_MASK | UNUSED_ROW_P7_0));
    GPIO_PULLUP_ON(7, (uint8_t)(KB_ROWS_P7_MASK | UNUSED_ROW_P7_0));
    GPIO_INPUT(5, KB_ROWS_P5_MASK);
    GPIO_PULLUP_ON(5, KB_ROWS_P5_MASK);

    // Charge status and K1: inputs, no pull-up current through a closed switch.
    GPIO_INPUT(5, (uint8_t)(CHARGE_STATUS_P5_5 | MODE_SW_B_P5_6));
    GPIO_PULLUP_OFF(5, (uint8_t)(CHARGE_STATUS_P5_5 | MODE_SW_B_P5_6));
    GPIO_INPUT(1, MODE_SW_A_P1_0);
    if (k530_sleep_cfg.k1a_pullup_off) {
        GPIO_PULLUP_OFF(1, MODE_SW_A_P1_0);
    }

    LDO_CTRL = 0; // P7.7 (unused) stays high, as user_gpio_init() set it

    // BK3632 link outputs: inputs without pull-up. MISO and ACK stay inputs.
    GPIO_INPUT(0, (uint8_t)(RF_BB_SPI_MOT_P0_5 | RF_BB_SPI_MOSI_P0_7));
    GPIO_PULLUP_OFF(0, (uint8_t)(RF_BB_SPI_MOT_P0_5 | RF_BB_SPI_MOSI_P0_7));
    GPIO_INPUT(4, RF_BB_SPI_SCK_P4_7);
    GPIO_PULLUP_OFF(4, RF_BB_SPI_SCK_P4_7);
    GPIO_INPUT(7, RF_BB_SPI_CS_P7_4);
    GPIO_PULLUP_OFF(7, RF_BB_SPI_CS_P7_4);

    // Last: a key from here on is the wake (power.c skips the halt for it).
    extint_wake_arm_cfg(k530_sleep_cfg.int4_p70 ? IENC_ROWS_P70 : IENC_ROWS, rf ? k530_sleep_cfg.int4_trig_rf : k530_sleep_cfg.int4_trig_usb);
}

void user_sleep_wake(void)
{
    // First, while the columns are still low: which rows a key holds down.
    // Rows 0-2 = P7.1-P7.3 -> bits 0-2, rows 3-4 = P5.3-P5.4 -> bits 3-4.
    const uint8_t rows = (uint8_t)(((P7 & KB_ROWS_P7_MASK) >> 1) | (P5 & KB_ROWS_P5_MASK));
    uint8_t       p7, pins;

    extint_wake_disable();
    user_gpio_init();
    // user_gpio_init() sets the P7.6 latch to 1 for a few us. On battery that is the
    // run level anyway; on cable power the supply it enables is not needed but harmless.
    LDO_CTRL = !(P7 & CABLE_DETECT_P7_5);

    delay_us(10); // K1 pull-ups back on: let the inputs settle
    p7   = P7;
    pins = ((p7 & CABLE_DETECT_P7_5) ? 0x01 : 0) | ((p7 & LDO_CTRL_P7_6) ? 0x02 : 0) | ((P1 & MODE_SW_A_P1_0) ? 0x04 : 0) | ((P5 & MODE_SW_B_P5_6) ? 0x08 : 0);

#        ifdef K530_SLEEP_RF
    // After a USB sleep the link is never touched.
    if (last_mode == USER_SLEEP_RF) {
        switch (k530_sleep_cfg.rf_after) {
            case K530_RF_AFTER_MOT_LOW:
                bb_spi_mot_hold_low(); // as stock: MOT low until the next frame
                break;
            case K530_RF_AFTER_0B:
                rf_send_wake();
                break;
            case K530_RF_AFTER_0C:
                rf_send_wake_nudge();
                break;
            default:
                break;
        }
#        ifdef K530_WIRELESS
        k530_wireless_wake();
#        endif
    }
#        endif

    k530_sleep_state.mode = last_mode;
    k530_sleep_state.wake = power_last_wake();
    k530_sleep_state.rows = rows;
    k530_sleep_state.pins = pins;
    k530_sleep_state.count++; // last: a reader that sees the new count sees the rest
}

#    endif // K530_SLEEP_USB || K530_SLEEP_RF

#endif // SLEEP_ENABLE

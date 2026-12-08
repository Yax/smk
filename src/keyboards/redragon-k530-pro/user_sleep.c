#include "user_sleep.h"

#ifdef SLEEP_ENABLE

#    ifndef K530_WIRELESS

// No sleep in this image (ledwalk, layertest).
user_sleep_mode_t user_sleep_supported(void)
{
    return USER_SLEEP_NONE;
}

void user_sleep_prepare(void) {}
void user_sleep_wake(void) {}

#    else

#        include "kbdef.h"
#        include "k530_sleep.h"
#        include "k530_wireless.h"
#        include "battery.h"
#        include "user_init.h"
#        include "extint.h"
#        include "power.h"
#        include "gpio.h"
#        include "bk3632_tx.h"

// Wireless idle sleep: USB released, pins parked in the stock order, a key
// press or release on the rows wakes the MCU. The USB transport never sleeps.

__xdata k530_sleep_state_t k530_sleep_state;

user_sleep_mode_t user_sleep_supported(void)
{
    return k530_wireless_active() ? USER_SLEEP_RF : USER_SLEEP_NONE;
}

void user_sleep_prepare(void)
{
    k530_wireless_sleep_prepare(); // empty key report if a key is down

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
    GPIO_PULLUP_OFF(1, MODE_SW_A_P1_0);

    BOOST_EN = 0; // P7.7 (unused) stays high, as user_gpio_init() set it

    // BK3632 link outputs: inputs without pull-up. MISO and ACK stay inputs.
    GPIO_INPUT(0, (uint8_t)(RF_BB_SPI_MOT_P0_5 | RF_BB_SPI_MOSI_P0_7));
    GPIO_PULLUP_OFF(0, (uint8_t)(RF_BB_SPI_MOT_P0_5 | RF_BB_SPI_MOSI_P0_7));
    GPIO_INPUT(4, RF_BB_SPI_SCK_P4_7);
    GPIO_PULLUP_OFF(4, RF_BB_SPI_SCK_P4_7);
    GPIO_INPUT(7, RF_BB_SPI_CS_P7_4);
    GPIO_PULLUP_OFF(7, RF_BB_SPI_CS_P7_4);

    // Last: a key from here on is the wake (power.c skips the halt for it).
    // INT4 on the five rows + P7.0, both edges (EXTINT4_WAKE_TRIG in meson.build).
    extint_wake_arm();
}

void user_sleep_wake(void)
{
    extint_wake_disable();
    user_gpio_init();
    // user_gpio_init() sets the P7.6 latch to 1 for a few us. On battery that is the
    // run level anyway; on cable power the supply it enables is not needed but harmless.
    K530_BOOST_UPDATE();

    bk3632_tx_mot_hold_low(); // as stock: MOT low until the next frame
    k530_wireless_wake();
    battery_read_request();

    k530_sleep_state.wake = power_last_wake();
    k530_sleep_state.count++; // last: a reader that sees the new count sees the rest
}

#    endif // K530_WIRELESS

#endif // SLEEP_ENABLE

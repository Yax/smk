#include "user_sleep.h"

#ifdef SLEEP_ENABLE

#    ifndef K656_FULL_IMAGE

// No sleep in this image (minimal, ledwalk).
user_sleep_mode_t user_sleep_supported(void)
{
    return USER_SLEEP_NONE;
}

void user_sleep_prepare(void) {}
void user_sleep_wake(void) {}

#    else

#        include "kbdef.h"
#        include "k656_wireless.h"
#        include "user_init.h"
#        include "extint.h"
#        include "gpio.h"
#        include "sleep.h"

// Idle sleep of the `default` image: only while reports go to the radio and there
// is no cable, after SLEEP_TIMEOUT seconds without a key change. Pins as stock
// (re/k656/NOTES.md 15: wireless_sleep 0x9571, sleep_pins 0xA54F); a press or a
// release on the six rows wakes the MCU. Nothing else does: not the cable, not
// the mode switch.

static uint16_t idle_mark;

// Once per main loop, after matrix_task(). The idle time is counted here and not
// in the PWM0 interrupt, which has no time to spare. Only while a sleep is
// possible: a timeout then always meets the sleep in the same pass, never later
// with the cable in or after a key.
user_sleep_mode_t user_sleep_supported(void)
{
    uint16_t t;

    if (!k656_wireless_active() || (P4 & CABLE_DETECT_P4_4)) {
        return USER_SLEEP_NONE; // sleep_task() restarts the idle time
    }

    __critical
    {
        t = k656_ticks;
    }
    if ((uint16_t)(t - idle_mark) >= SLEEP_STEP_TICKS) {
        idle_mark = t;
        sleep_note_frame(true);
    }
    return USER_SLEEP_RF;
}

// sleep_task() has stopped the tick: all columns high, PWM off.
void user_sleep_prepare(void)
{
    k656_wireless_sleep_prepare();

    // The LED PWM pins first: GPIO, driven low. An LED needs its PWM pin high, so
    // the columns may go low only after this.
    GPIO_LOW(1, LED_PWM_PINS_MASK);
    GPIO_OUTPUT(1, LED_PWM_PINS_MASK);
    GPIO_LOW(2, LED_PWM_PINS_MASK);
    GPIO_OUTPUT(2, LED_PWM_PINS_MASK);
    GPIO_LOW(3, LED_PWM_PINS_MASK);
    GPIO_OUTPUT(3, LED_PWM_PINS_MASK);

    // Rows (the wake pins): input with pull-up. With every column low, any key
    // pulls its row low.
    GPIO_INPUT(7, KB_ROWS_P7_MASK);
    GPIO_PULLUP_ON(7, KB_ROWS_P7_MASK);
    GPIO_INPUT(5, KB_ROWS_P5_MASK);
    GPIO_PULLUP_ON(5, KB_ROWS_P5_MASK);

    // All 21 columns, the mode switch and the charge status: output low, pull-up
    // off. Low switch and charge pins, as stock: no current through a closed switch.
    GPIO_LOW(6, KB_C_P6_MASK);
    GPIO_OUTPUT(6, KB_C_P6_MASK);
    GPIO_PULLUP_OFF(6, KB_C_P6_MASK);
    GPIO_LOW(5, (uint8_t)(KB_C_P5_MASK | MODE_SW_A_P5_5 | MODE_SW_B_P5_6));
    GPIO_OUTPUT(5, (uint8_t)(KB_C_P5_MASK | MODE_SW_A_P5_5 | MODE_SW_B_P5_6));
    GPIO_PULLUP_OFF(5, (uint8_t)(KB_C_P5_MASK | MODE_SW_A_P5_5 | MODE_SW_B_P5_6));
    GPIO_LOW(4, KB_C_P4_MASK);
    GPIO_OUTPUT(4, KB_C_P4_MASK);
    GPIO_PULLUP_OFF(4, KB_C_P4_MASK);
    GPIO_LOW(7, (uint8_t)(KB_C_P7_MASK | CHARGE_STATUS_P7_7));
    GPIO_OUTPUT(7, (uint8_t)(KB_C_P7_MASK | CHARGE_STATUS_P7_7));
    GPIO_PULLUP_OFF(7, (uint8_t)(KB_C_P7_MASK | CHARGE_STATUS_P7_7));
    GPIO_LOW(0, KB_C_P0_MASK);
    GPIO_OUTPUT(0, KB_C_P0_MASK);
    GPIO_PULLUP_OFF(0, KB_C_P0_MASK);

    // Radio lines: k656_link.c leaves them released (inputs) after each frame;
    // stock makes them inputs once more here. MISO and ACK are always inputs.
    GPIO_INPUT(4, RF_BB_SPI_SCK_P4_7);
    GPIO_INPUT(0, (uint8_t)(RF_BB_SPI_MOSI_P0_4 | RF_BB_SPI_MOT_P0_2));
    GPIO_INPUT(7, RF_BB_SPI_CS_P7_5);

    BOOST_EN = 0;

    // D+/D- low: power.c (POWER_RELEASE_USB_PINS_LOW).

    // Last: a key from here on is the wake (power.c skips the halt for it).
    // INT4 on the six rows, both edges (EXTINT4_WAKE_TRIG in meson.build).
    extint_wake_arm();
}

// sleep_task() starts the tick after this.
void user_sleep_wake(void)
{
    extint_wake_disable();
    user_gpio_init(); // PWM pins low, then the columns high
    K656_BOOST_UPDATE();
    k656_wireless_wake();
}

#    endif // K656_FULL_IMAGE

#endif // SLEEP_ENABLE

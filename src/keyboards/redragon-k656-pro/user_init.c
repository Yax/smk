#include "kbdef.h"
#include "user_init.h"
#include "pwm.h"
#include "gpio.h"

// UART TXD/RXD are P5.5/P5.6 here: the mode switch.
#ifdef DEBUG_SINK_UART
#    error "redragon-k656-pro: DEBUG_SINK_UART is unusable here - P5.5/P5.6 are board signals"
#endif

static void pwm_off(void);
static void radio_pins_idle(void);

void user_init()
{
    pwm_off(); // first: the PWM pins must be plain GPIO before they become outputs
    user_gpio_init();
}

// Latches are set before the direction, so no pin ever drives a stale level.
// (P3's latch is garbage here: crt0's paged MOVX data init writes SFR 0xA0.)
// P0.0/P0.1 are USB D-/D+: never touched.
void user_gpio_init()
{
    // 25 mA drive on the PWM and column ports, as stock.
    DRVCON = DRVCON_UNLOCK_P1;
    P1DRV  = GPIO_DRIVE_25MA;

    DRVCON = DRVCON_UNLOCK_P2;
    P2DRV  = GPIO_DRIVE_25MA;

    DRVCON = DRVCON_UNLOCK_P3;
    P3DRV  = GPIO_DRIVE_25MA;

    DRVCON = DRVCON_UNLOCK_P5;
    P5DRV  = GPIO_DRIVE_25MA;

    DRVCON = DRVCON_LOCK;

    // P1, P2, P3: the 18 LED PWM pins, out low = every LED off, whatever the
    // columns do. Before the columns.
    GPIO_LOW(1, LED_PWM_PINS_MASK);
    GPIO_DIR_WRITE(1, LED_PWM_PINS_MASK);
    GPIO_PULLUP_WRITE(1, 0);

    GPIO_LOW(2, LED_PWM_PINS_MASK);
    GPIO_DIR_WRITE(2, LED_PWM_PINS_MASK);
    GPIO_PULLUP_WRITE(2, 0);

    GPIO_LOW(3, LED_PWM_PINS_MASK);
    GPIO_DIR_WRITE(3, LED_PWM_PINS_MASK);
    GPIO_PULLUP_WRITE(3, 0);

    // Columns: outputs, idle high, pull-up on, as stock. The scan pulls one low
    // at a time (user_matrix.c).

    // P0: columns 18-20.
    GPIO_HIGH(0, KB_C_P0_MASK);
    GPIO_OUTPUT(0, KB_C_P0_MASK);
    GPIO_PULLUP_ON(0, KB_C_P0_MASK);

    // P4: columns 12-16. Cable detect (P4.4) input without pull-up.
    GPIO_HIGH(4, KB_C_P4_MASK);
    GPIO_DIR_WRITE(4, KB_C_P4_MASK);
    GPIO_PULLUP_WRITE(4, KB_C_P4_MASK);

    // P5: columns 8-11. Rows 4-5 and the mode switch: inputs with pull-up.
    GPIO_HIGH(5, KB_C_P5_MASK);
    GPIO_DIR_WRITE(5, KB_C_P5_MASK);
    GPIO_PULLUP_WRITE(5, (uint8_t)(KB_C_P5_MASK | KB_ROWS_P5_MASK | MODE_SW_A_P5_5 | MODE_SW_B_P5_6));

    // P6: columns 0-7.
    GPIO_HIGH(6, KB_C_P6_MASK);
    GPIO_DIR_WRITE(6, KB_C_P6_MASK);
    GPIO_PULLUP_WRITE(6, KB_C_P6_MASK);

    // P7: column 17. BOOST_EN out, low until kb_update_switches() sets it from
    // the cable power. Rows 0-3 and charge status: inputs with pull-up.
    GPIO_HIGH(7, KB_C_P7_MASK);
    GPIO_LOW(7, BOOST_EN_P7_6);
    GPIO_DIR_WRITE(7, (uint8_t)(KB_C_P7_MASK | BOOST_EN_P7_6));
    GPIO_PULLUP_WRITE(7, (uint8_t)(KB_ROWS_P7_MASK | KB_C_P7_MASK | CHARGE_STATUS_P7_7));

    radio_pins_idle();
}

// All BK3632 radio pins, only here: the state the stock firmware leaves them in
// between two frames. MOT, MOSI, SCK and CS are inputs with the latch high, MISO
// and ACK are inputs; none has a pull-up. In `minimal` and `ledwalk` nothing
// drives the radio after this; in `default` only k656_link.c does.
static void radio_pins_idle(void)
{
    GPIO_HIGH(0, (uint8_t)(RF_BB_SPI_MOT_P0_2 | RF_BB_SPI_MOSI_P0_4));
    GPIO_INPUT(0, (uint8_t)(RF_BB_SPI_MOT_P0_2 | RF_BB_SPI_MOSI_P0_4 | RF_BB_SPI_MISO_P0_3));
    GPIO_PULLUP_OFF(0, (uint8_t)(RF_BB_SPI_MOT_P0_2 | RF_BB_SPI_MOSI_P0_4 | RF_BB_SPI_MISO_P0_3));

    GPIO_HIGH(4, RF_BB_SPI_SCK_P4_7);
    GPIO_INPUT(4, (uint8_t)(RF_BB_SPI_SCK_P4_7 | RF_BB_SPI_ACK_P4_1));
    GPIO_PULLUP_OFF(4, (uint8_t)(RF_BB_SPI_SCK_P4_7 | RF_BB_SPI_ACK_P4_1));

    GPIO_HIGH(7, RF_BB_SPI_CS_P7_5);
    GPIO_INPUT(7, RF_BB_SPI_CS_P7_5);
    GPIO_PULLUP_OFF(7, RF_BB_SPI_CS_P7_5);
}

// 0 = the reset value: channel off, pin output (SS) off, MOD = 0, so the pin is
// a GPIO. `minimal` never starts the PWM; `ledwalk` (leds.c) and `default`
// (layouts/default/indicators.c) start it later, with the tick.
static void pwm_off(void)
{
    PWM00CON = PWM_CON_OFF;
    PWM01CON = PWM_CON_OFF;
    PWM02CON = PWM_CON_OFF;
    PWM03CON = PWM_CON_OFF;
    PWM04CON = PWM_CON_OFF;
    PWM05CON = PWM_CON_OFF;
    PWM10CON = PWM_CON_OFF;
    PWM11CON = PWM_CON_OFF;
    PWM12CON = PWM_CON_OFF;
    PWM13CON = PWM_CON_OFF;
    PWM14CON = PWM_CON_OFF;
    PWM15CON = PWM_CON_OFF;
    PWM20CON = PWM_CON_OFF;
    PWM21CON = PWM_CON_OFF;
    PWM22CON = PWM_CON_OFF;
    PWM23CON = PWM_CON_OFF;
    PWM24CON = PWM_CON_OFF;
    PWM25CON = PWM_CON_OFF;
}

#include "kbdef.h"
#include "user_init.h"
#include "pwm.h"
#include "gpio.h"

// UART TXD/RXD are P5.5/P5.6 here: the charge status input and the K1 mode switch.
#ifdef DEBUG_SINK_UART
#    error "redragon-k530-pro: DEBUG_SINK_UART is unusable here - P5.5/P5.6 are board signals"
#endif

#define PWM_PERD 0x0100

#define PWM_DUTY1 (uint16_t)0
#define PWM_DUTY2 (uint16_t)0

#define PWM_PERDH_INIT ((uint8_t)(PWM_PERD >> 8))
#define PWM_PERDL_INIT ((uint8_t)(PWM_PERD))

void user_gpio_init();
void user_pwm_init();

void user_init()
{
    user_gpio_init();
    user_pwm_init();
}

// Latches are set before the direction, so no pin ever drives a stale level.
// No pull-ups on outputs.
void user_gpio_init()
{
    // Full 25 mA drive on the column ports, as nuphy-air60.
    DRVCON = DRVCON_UNLOCK_P2;
    P2DRV  = GPIO_DRIVE_25MA;

    DRVCON = DRVCON_UNLOCK_P3;
    P3DRV  = GPIO_DRIVE_25MA;

    DRVCON = DRVCON_UNLOCK_P5;
    P5DRV  = GPIO_DRIVE_25MA;

    DRVCON = DRVCON_LOCK;

    // P0: LED sinks out low. BK3632 MOT and MOSI: inputs with latch high and
    // pull-up until k530_link.c drives them. MISO input. P0.0/P0.1 are USB D-/D+:
    // latch never touched.
    GPIO_LOW(0, LED_SINKS_P0);
    GPIO_HIGH(0, RF_BB_SPI_MOT_P0_5 | RF_BB_SPI_MOSI_P0_7);
    GPIO_DIR_WRITE(0, LED_SINKS_P0);
    GPIO_PULLUP_WRITE(0, (uint8_t)(RF_BB_SPI_MOT_P0_5 | RF_BB_SPI_MOSI_P0_7));

    // P1: unused reference-design columns out low. K1a input with pull-up: an
    // open switch position floats without it.
    GPIO_LOW(1, UNUSED_OUT_P1_MASK);
    GPIO_DIR_WRITE(1, UNUSED_OUT_P1_MASK);
    GPIO_PULLUP_WRITE(1, MODE_SW_A_P1_0);

    // P2, P3: columns and unused P2.0 out low. The column pull-ups are on only
    // during the scan (user_matrix_scan_pre); the scan leaves the columns inputs.
    GPIO_LOW(2, (uint8_t)(KB_C_P2_MASK | UNUSED_OUT_P2_MASK));
    GPIO_DIR_WRITE(2, (uint8_t)(KB_C_P2_MASK | UNUSED_OUT_P2_MASK));
    GPIO_PULLUP_WRITE(2, 0);

    GPIO_LOW(3, KB_C_P3_MASK);
    GPIO_DIR_WRITE(3, KB_C_P3_MASK);
    GPIO_PULLUP_WRITE(3, 0);

    // P4: LED sinks out low. BK3632 SCK: input with latch high and pull-up, as
    // MOT. ACK input.
    GPIO_LOW(4, LED_SINKS_P4);
    GPIO_HIGH(4, RF_BB_SPI_SCK_P4_7);
    GPIO_DIR_WRITE(4, LED_SINKS_P4);
    GPIO_PULLUP_WRITE(4, RF_BB_SPI_SCK_P4_7);

    // P5: columns C0-C2 and the P5.7 sink out low. Rows and K1b with pull-up;
    // charge status (P5.5) without.
    GPIO_LOW(5, (uint8_t)(KB_C_P5_MASK | LED_SINKS_P5));
    GPIO_DIR_WRITE(5, (uint8_t)(KB_C_P5_MASK | LED_SINKS_P5));
    GPIO_PULLUP_WRITE(5, (uint8_t)(KB_R3_P5_3 | KB_R4_P5_4 | MODE_SW_B_P5_6));

    // P6: all LED sinks, out low.
    GPIO_WRITE(6, 0x00);
    GPIO_DIR_WRITE(6, LED_SINKS_P6);
    GPIO_PULLUP_WRITE(6, 0);

    // P7: BOOST_EN out, latch high until kb_update_switches() sets it from the
    // cable power. P7.7 out high. BK3632 CS: input with latch high and pull-up.
    // Rows and the unused row P7.0 with pull-up; cable detect (P7.5) without.
    GPIO_HIGH(7, (uint8_t)(RF_BB_SPI_CS_P7_4 | BOOST_EN_P7_6 | UNUSED_P7_7));
    GPIO_DIR_WRITE(7, (uint8_t)(BOOST_EN_P7_6 | UNUSED_P7_7));
    GPIO_PULLUP_WRITE(7, (uint8_t)(_P7_0 | KB_R0_P7_1 | KB_R1_P7_2 | KB_R2_P7_3 | RF_BB_SPI_CS_P7_4));
}

// Only PWM banks 0, 1 and 4 drive LED columns on this board.
void user_pwm_init()
{
    PWM0PERDH = PWM_PERDH_INIT;
    PWM0PERDL = PWM_PERDL_INIT;

    PWM1PERDH = PWM_PERDH_INIT;
    PWM1PERDL = PWM_PERDL_INIT;

    PWM4PERDH = PWM_PERDH_INIT;
    PWM4PERDL = PWM_PERDL_INIT;

    // Bank 2 drives no LED column here: off, and its pins (PWM20-25) never
    // switched to PWM output, whatever the bootloader left in the registers.
    PWM20CON = PWM_CON_OFF;
    PWM21CON = PWM_CON_OFF;
    PWM22CON = PWM_CON_OFF;
    PWM23CON = PWM_CON_OFF;
    PWM24CON = PWM_CON_OFF;
    PWM25CON = PWM_CON_OFF;

    SET_PWM_DUTY(LED_PWM_C0, PWM_DUTY1, PWM_DUTY2);
    SET_PWM_DUTY(LED_PWM_C1, PWM_DUTY1, PWM_DUTY2);
    SET_PWM_DUTY(LED_PWM_C2, PWM_DUTY1, PWM_DUTY2);
    SET_PWM_DUTY(LED_PWM_C3, PWM_DUTY1, PWM_DUTY2);
    SET_PWM_DUTY(LED_PWM_C4, PWM_DUTY1, PWM_DUTY2);
    SET_PWM_DUTY(LED_PWM_C5, PWM_DUTY1, PWM_DUTY2);
    SET_PWM_DUTY(LED_PWM_C6, PWM_DUTY1, PWM_DUTY2);
    SET_PWM_DUTY(LED_PWM_C7, PWM_DUTY1, PWM_DUTY2);
    SET_PWM_DUTY(LED_PWM_C8, PWM_DUTY1, PWM_DUTY2);
    SET_PWM_DUTY(LED_PWM_C9, PWM_DUTY1, PWM_DUTY2);
    SET_PWM_DUTY(LED_PWM_C10, PWM_DUTY1, PWM_DUTY2);
    SET_PWM_DUTY(LED_PWM_C11, PWM_DUTY1, PWM_DUTY2);
    SET_PWM_DUTY(LED_PWM_C12, PWM_DUTY1, PWM_DUTY2);
    SET_PWM_DUTY(LED_PWM_C13, PWM_DUTY1, PWM_DUTY2);
}

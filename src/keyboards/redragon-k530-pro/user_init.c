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

// Stock values (redragon/re/NOTES.md "Init values", `gpio_init_defaults`) are
// noted per port as "stock CR/PCR/latch"; every difference is explained.
// Latches are set before the direction, so no pin ever drives a stale level.
void user_gpio_init()
{
    // Full 25 mA drive on the column ports, as nuphy-air60. Stock also sets P1DRV
    // and leaves DRVCON unlocked; P1 has no columns here.
    DRVCON = DRVCON_UNLOCK_P2;
    P2DRV  = GPIO_DRIVE_25MA;

    DRVCON = DRVCON_UNLOCK_P3;
    P3DRV  = GPIO_DRIVE_25MA;

    DRVCON = DRVCON_UNLOCK_P5;
    P5DRV  = GPIO_DRIVE_25MA;

    DRVCON = DRVCON_LOCK;

    // P0: CR 0x1C, PCR 0xA0 (stock 0xBC / 0x1C / latch 0x20).
    // P0.2-4 LED sinks out low. P0.5 MOT, P0.7 MOSI: latch high + pull-up, input
    // (stock drives them push-pull; the radio is unused here). P0.6 MISO input,
    // no pull-up, as stock. No pull-ups on the sink outputs (stock has them; they
    // do nothing on an output). P0.0/P0.1 are USB D-/D+: latch never touched.
    GPIO_LOW(0, LED_SINKS_P0);
    GPIO_HIGH(0, RF_BB_SPI_MOT_P0_5 | RF_BB_SPI_MOSI_P0_7);
    GPIO_DIR_WRITE(0, LED_SINKS_P0);
    GPIO_PULLUP_WRITE(0, (uint8_t)(RF_BB_SPI_MOT_P0_5 | RF_BB_SPI_MOSI_P0_7));

    // P1: CR 0x3E, PCR 0x01 (stock 0x3E / 0x3F / latch 0x00).
    // P1.1-P1.5 out low (unused reference-design columns). P1.0 (K1 switch) input
    // with pull-up, as stock: without it an open switch position floats.
    GPIO_LOW(1, UNUSED_OUT_P1_MASK);
    GPIO_DIR_WRITE(1, UNUSED_OUT_P1_MASK);
    GPIO_PULLUP_WRITE(1, MODE_SW_A_P1_0);

    // P2: CR 0x3F, PCR 0x00 (stock 0x3F / 0x3F / latch 0x00).
    // Columns C9-C13 and unused P2.0 out low. Column pull-ups are only switched on
    // for the scan (user_matrix_scan_pre), the scan leaves columns as inputs.
    GPIO_LOW(2, (uint8_t)(KB_C_P2_MASK | UNUSED_OUT_P2_MASK));
    GPIO_DIR_WRITE(2, (uint8_t)(KB_C_P2_MASK | UNUSED_OUT_P2_MASK));
    GPIO_PULLUP_WRITE(2, 0);

    // P3: CR 0x3F, PCR 0x00 (stock 0x3F / 0x3F / latch 0x00). Columns C3-C8 out
    // low; pull-ups as P2.
    GPIO_LOW(3, KB_C_P3_MASK);
    GPIO_DIR_WRITE(3, KB_C_P3_MASK);
    GPIO_PULLUP_WRITE(3, 0);

    // P4: CR 0x7B, PCR 0x80 (stock 0xFB / 0x7B / latch 0x80).
    // P4.0, P4.1, P4.3-6 LED sinks out low. P4.7 SCK: latch high + pull-up, input
    // (stock: push-pull high). P4.2 ACK input, no pull-up, as stock. No pull-ups
    // on the sink outputs.
    GPIO_LOW(4, LED_SINKS_P4);
    GPIO_HIGH(4, RF_BB_SPI_SCK_P4_7);
    GPIO_DIR_WRITE(4, LED_SINKS_P4);
    GPIO_PULLUP_WRITE(4, RF_BB_SPI_SCK_P4_7);

    // P5: CR 0x87, PCR 0x58 (stock 0x87 / 0xDF / latch 0x00).
    // Columns C0-C2 and the P5.7 sink out low. Rows P5.3/P5.4 pull-up. P5.5
    // (charge status) no pull-up, as stock. P5.6 (K1) pull-up, as stock. No
    // pull-ups on C0-C2 outside the scan, none on the P5.7 sink.
    GPIO_LOW(5, (uint8_t)(KB_C_P5_MASK | LED_SINKS_P5));
    GPIO_DIR_WRITE(5, (uint8_t)(KB_C_P5_MASK | LED_SINKS_P5));
    GPIO_PULLUP_WRITE(5, (uint8_t)(KB_R3_P5_3 | KB_R4_P5_4 | MODE_SW_B_P5_6));

    // P6: CR 0xFF, PCR 0x00 (stock 0xFF / 0xFF / latch 0x00). All LED sinks out
    // low; no pull-ups on outputs.
    GPIO_WRITE(6, 0x00);
    GPIO_DIR_WRITE(6, LED_SINKS_P6);
    GPIO_PULLUP_WRITE(6, 0);

    // P7: CR 0xC0, PCR 0x1F (stock 0xD0 / 0xCF / latch 0x50).
    // P7.6 LDO_CTRL out, latch high as stock until kb_update_switches() mirrors
    // !CABLE_DETECT. P7.7: stock Win-lock output (no LED on the board); unused,
    // held high (stock: low until its first LED phase). P7.4 CS: latch high +
    // pull-up, input (stock: push-pull high). P7.0-P7.3 pull-up (rows; P7.0
    // unused). P7.5 cable detect: no pull-up, as stock. No pull-ups on the P7.6/P7.7 outputs.
    GPIO_HIGH(7, (uint8_t)(RF_BB_SPI_CS_P7_4 | LDO_CTRL_P7_6 | UNUSED_P7_7));
    GPIO_DIR_WRITE(7, (uint8_t)(LDO_CTRL_P7_6 | UNUSED_P7_7));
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

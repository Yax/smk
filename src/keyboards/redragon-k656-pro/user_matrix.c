#include "kbdef.h"
#include "gpio.h"
#include "user_matrix.h"

// As stock: every column is a push-pull output (user_init.c), idle high; the
// selected one is low. Only the latch changes here. The power-on escape runs
// while the columns are still inputs, so it has its own select (at the end).
//
// A selected column is also the low side of its LEDs. `minimal`: they stay off
// because the PWM pins are held low (user_init.c). `ledwalk` turns the PWM off
// before the key scan (k656_walk_leds.c). `default` lights and scans a column in
// the same slot; there the PWM duties limit the LEDs (k656_tick.c).

void user_matrix_cols_deselect_all(void)
{
    KB_COLS_HIGH();
}

void user_matrix_col_select(uint8_t col)
{
    switch (col) {
        case 0:
            GPIO_LOW(6, KB_C0_P6_0);
            break;
        case 1:
            GPIO_LOW(6, KB_C1_P6_1);
            break;
        case 2:
            GPIO_LOW(6, KB_C2_P6_2);
            break;
        case 3:
            GPIO_LOW(6, KB_C3_P6_3);
            break;
        case 4:
            GPIO_LOW(6, KB_C4_P6_4);
            break;
        case 5:
            GPIO_LOW(6, KB_C5_P6_5);
            break;
        case 6:
            GPIO_LOW(6, KB_C6_P6_6);
            break;
        case 7:
            GPIO_LOW(6, KB_C7_P6_7);
            break;
        case 8:
            GPIO_LOW(5, KB_C8_P5_0);
            break;
        case 9:
            GPIO_LOW(5, KB_C9_P5_1);
            break;
        case 10:
            GPIO_LOW(5, KB_C10_P5_2);
            break;
        case 11:
            GPIO_LOW(5, KB_C11_P5_7);
            break;
        case 12:
            GPIO_LOW(4, KB_C12_P4_0);
            break;
        case 13:
            GPIO_LOW(4, KB_C13_P4_2);
            break;
        case 14:
            GPIO_LOW(4, KB_C14_P4_3);
            break;
        case 15:
            GPIO_LOW(4, KB_C15_P4_5);
            break;
        case 16:
            GPIO_LOW(4, KB_C16_P4_6);
            break;
        case 17:
            GPIO_LOW(7, KB_C17_P7_4);
            break;
        case 18:
            GPIO_LOW(0, KB_C18_P0_5);
            break;
    }
}

void user_matrix_col_deselect(uint8_t col)
{
    switch (col) {
        case 0:
            GPIO_HIGH(6, KB_C0_P6_0);
            break;
        case 1:
            GPIO_HIGH(6, KB_C1_P6_1);
            break;
        case 2:
            GPIO_HIGH(6, KB_C2_P6_2);
            break;
        case 3:
            GPIO_HIGH(6, KB_C3_P6_3);
            break;
        case 4:
            GPIO_HIGH(6, KB_C4_P6_4);
            break;
        case 5:
            GPIO_HIGH(6, KB_C5_P6_5);
            break;
        case 6:
            GPIO_HIGH(6, KB_C6_P6_6);
            break;
        case 7:
            GPIO_HIGH(6, KB_C7_P6_7);
            break;
        case 8:
            GPIO_HIGH(5, KB_C8_P5_0);
            break;
        case 9:
            GPIO_HIGH(5, KB_C9_P5_1);
            break;
        case 10:
            GPIO_HIGH(5, KB_C10_P5_2);
            break;
        case 11:
            GPIO_HIGH(5, KB_C11_P5_7);
            break;
        case 12:
            GPIO_HIGH(4, KB_C12_P4_0);
            break;
        case 13:
            GPIO_HIGH(4, KB_C13_P4_2);
            break;
        case 14:
            GPIO_HIGH(4, KB_C14_P4_3);
            break;
        case 15:
            GPIO_HIGH(4, KB_C15_P4_5);
            break;
        case 16:
            GPIO_HIGH(4, KB_C16_P4_6);
            break;
        case 17:
            GPIO_HIGH(7, KB_C17_P7_4);
            break;
        case 18:
            GPIO_HIGH(0, KB_C18_P0_5);
            break;
    }
}

uint8_t user_matrix_read_rows(void)
{
    return KB_READ_ROWS();
}

// Column select of the power-on escape (smk/early_isp.c), which runs before any
// data init: only SFRs, registers and the stack here, no static or __xdata data.
//
// Esc's and Enter's columns only (EARLY_ISP_KEY_COLS in kbdef.h). The latch is
// cleared again first, so the pin can never drive high.
void early_isp_col_select(uint8_t col)
{
    switch (col) {
        case 0:
            GPIO_LOW(6, KB_C0_P6_0);
            GPIO_OUTPUT(6, KB_C0_P6_0);
            break;
        case 13:
            GPIO_LOW(4, KB_C13_P4_2);
            GPIO_OUTPUT(4, KB_C13_P4_2);
            break;
    }
}

void early_isp_col_deselect(uint8_t col) // back to input
{
    switch (col) {
        case 0:
            GPIO_INPUT(6, KB_C0_P6_0);
            break;
        case 13:
            GPIO_INPUT(4, KB_C13_P4_2);
            break;
    }
}

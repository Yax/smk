#include "kbdef.h"
#include "gpio.h"
#include "user_matrix.h"

// Columns are only ever driven low: a selected column is an output with its
// latch low, every other column is an input (hykker-re issue #2). Without
// diodes, two pressed keys on one row would otherwise short a high column to a
// low one. Selecting clears the latch again before switching the pin to output,
// so the pin can never drive a stale high latch.

#define KB_C_P2_MASK (uint8_t)(KB_C13_P2_1 | KB_C12_P2_2 | KB_C11_P2_3 | KB_C10_P2_4 | KB_C9_P2_5)
#define KB_C_P3_MASK (uint8_t)(KB_C8_P3_0 | KB_C7_P3_1 | KB_C6_P3_2 | KB_C5_P3_3 | KB_C4_P3_4 | KB_C3_P3_5)
#define KB_C_P5_MASK (uint8_t)(KB_C0_P5_0 | KB_C1_P5_1 | KB_C2_P5_2)

#define COL_SELECT(port, bit)   \
    do {                        \
        GPIO_LOW(port, bit);    \
        GPIO_OUTPUT(port, bit); \
    } while (0)

void user_matrix_cols_deselect_all(void)
{
    GPIO_INPUT(2, KB_C_P2_MASK);
    GPIO_INPUT(3, KB_C_P3_MASK);
    GPIO_INPUT(5, KB_C_P5_MASK);
}

void user_matrix_scan_pre(void)
{
    // Pull-ups bring an unselected (input) column back high between samples.
    GPIO_PULLUP_ON(2, KB_C_P2_MASK);
    GPIO_PULLUP_ON(3, KB_C_P3_MASK);
    GPIO_PULLUP_ON(5, KB_C_P5_MASK);
    GPIO_LOW(2, KB_C_P2_MASK);
    GPIO_LOW(3, KB_C_P3_MASK);
    GPIO_LOW(5, KB_C_P5_MASK);
}

void user_matrix_scan_post(void)
{
    GPIO_PULLUP_OFF(2, KB_C_P2_MASK);
    GPIO_INPUT(2, KB_C_P2_MASK);
    GPIO_PULLUP_OFF(3, KB_C_P3_MASK);
    GPIO_INPUT(3, KB_C_P3_MASK);
    GPIO_PULLUP_OFF(5, KB_C_P5_MASK);
    GPIO_INPUT(5, KB_C_P5_MASK);
}

void user_matrix_col_select(uint8_t col) // active-low: drive LOW
{
    switch (col) {
        case 0:
            COL_SELECT(5, KB_C0_P5_0);
            break;
        case 1:
            COL_SELECT(5, KB_C1_P5_1);
            break;
        case 2:
            COL_SELECT(5, KB_C2_P5_2);
            break;
        case 3:
            COL_SELECT(3, KB_C3_P3_5);
            break;
        case 4:
            COL_SELECT(3, KB_C4_P3_4);
            break;
        case 5:
            COL_SELECT(3, KB_C5_P3_3);
            break;
        case 6:
            COL_SELECT(3, KB_C6_P3_2);
            break;
        case 7:
            COL_SELECT(3, KB_C7_P3_1);
            break;
        case 8:
            COL_SELECT(3, KB_C8_P3_0);
            break;
        case 9:
            COL_SELECT(2, KB_C9_P2_5);
            break;
        case 10:
            COL_SELECT(2, KB_C10_P2_4);
            break;
        case 11:
            COL_SELECT(2, KB_C11_P2_3);
            break;
        case 12:
            COL_SELECT(2, KB_C12_P2_2);
            break;
        case 13:
            COL_SELECT(2, KB_C13_P2_1);
            break;
    }
}

void user_matrix_col_deselect(uint8_t col) // back to input (released by the pull-up)
{
    switch (col) {
        case 0:
            GPIO_INPUT(5, KB_C0_P5_0);
            break;
        case 1:
            GPIO_INPUT(5, KB_C1_P5_1);
            break;
        case 2:
            GPIO_INPUT(5, KB_C2_P5_2);
            break;
        case 3:
            GPIO_INPUT(3, KB_C3_P3_5);
            break;
        case 4:
            GPIO_INPUT(3, KB_C4_P3_4);
            break;
        case 5:
            GPIO_INPUT(3, KB_C5_P3_3);
            break;
        case 6:
            GPIO_INPUT(3, KB_C6_P3_2);
            break;
        case 7:
            GPIO_INPUT(3, KB_C7_P3_1);
            break;
        case 8:
            GPIO_INPUT(3, KB_C8_P3_0);
            break;
        case 9:
            GPIO_INPUT(2, KB_C9_P2_5);
            break;
        case 10:
            GPIO_INPUT(2, KB_C10_P2_4);
            break;
        case 11:
            GPIO_INPUT(2, KB_C11_P2_3);
            break;
        case 12:
            GPIO_INPUT(2, KB_C12_P2_2);
            break;
        case 13:
            GPIO_INPUT(2, KB_C13_P2_1);
            break;
    }
}

uint8_t user_matrix_read_rows(void)
{
    return (uint8_t)(((P7 >> 1) & 0x07) | (P5 & 0x18) | 0xE0);
}

void user_matrix_sinks_off(void)
{
    GPIO_LOW(0, RGB_R2R_P0_2 | RGB_R0B_P0_3 | RGB_R0R_P0_4);
    GPIO_LOW(4, RGB_RXB_P4_0 | RGB_RXR_P4_1 | RGB_R4R_P4_3 | RGB_R4B_P4_4 | RGB_R3R_P4_5 | RGB_R3B_P4_6);
    GPIO_LOW(5, RGB_R2B_P5_7);
    GPIO_LOW(6, RGB_RXG_P6_0 | RGB_R0G_P6_1 | RGB_R1G_P6_2 | RGB_R2G_P6_3 | RGB_R3G_P6_4 | RGB_R4G_P6_5 | RGB_R1B_P6_6 | RGB_R1R_P6_7);
}

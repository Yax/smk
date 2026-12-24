#pragma once

#include <stdint.h>

// LED drive of the K656: 21 columns (active low, shared with the key scan) x
// 6 rows x R, G, B. See leds.c for the limits it keeps.
#define LED_COLS   21
#define LED_ROWS   6
#define LED_COLORS 3 // 0 R, 1 G, 2 B

#define LED_ROW_ALL 0xFF

void leds_init(void);
void leds_off(void);
void leds_show(uint8_t col, uint8_t row, uint8_t color);

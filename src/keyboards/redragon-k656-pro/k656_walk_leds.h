#pragma once

#include <stdint.h>

// LED drive of the K656: 21 columns (active low, shared with the key scan) x
// 6 rows x R, G, B. See k656_walk_leds.c for the limits it keeps.
#define WALK_COLS   21
#define WALK_ROWS   6
#define WALK_COLORS 3 // 0 R, 1 G, 2 B

#define WALK_ROW_ALL 0xFF

void walk_leds_init(void);
void walk_leds_off(void);
void walk_leds_show(uint8_t col, uint8_t row, uint8_t color);

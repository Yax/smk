#pragma once

#include <stdint.h>
#include <stdbool.h>
#include "rfbridge_proto.h"

// RF bridge link driver: the BK3632 link lines under host control. MOT P0.5,
// CS P7.4, SCK P4.7, MOSI P0.7 are driven per rfb_cfg.drive_mode; MISO P0.6 and
// ACK P4.2 are only ever inputs (their pull-ups may change).

struct rfb_cfg {
    uint8_t  drive_mode, idle_mode;                  // RFB_DRIVE_*, RFB_IDLE_*
    uint16_t mot_cs_us, cs_first_us, query_read_us;  // 0..RFB_CFG_US_MAX
    uint8_t  sck_pad;                                // NOPs per half bit
};

extern __xdata struct rfb_cfg rfb_cfg;

// Puts MOT/CS/SCK/MOSI in the idle state of rfb_cfg.idle_mode. Sends nothing.
void rfb_link_init(void);

// Writes the PINS data (RFB_PINS_LEN bytes) to out8; returns RFB_PINS_LEN.
uint8_t rfb_pins(__xdata uint8_t *out8);

// line: RFB_PULL_MISO / RFB_PULL_ACK (the caller checks the range).
void rfb_pullup(uint8_t line, bool on);

// line: RFB_LINE_*, level 0 low, 1 high/release per rfb_cfg.drive_mode (the
// caller checks the ranges).
void rfb_drive(uint8_t line, uint8_t level);

// Sets one CONFIG key; RFB_ST_BAD_ARG (nothing changed) for an unknown key or a
// value out of range. Changes no pin.
uint8_t rfb_config_set(uint8_t key, uint16_t value);

// Writes the CONFIG data (RFB_CONFIG_LEN bytes, u16 LE) to out9.
void rfb_config_get(__xdata uint8_t *out9);

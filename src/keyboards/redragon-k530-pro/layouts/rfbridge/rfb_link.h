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

// --- Transfers (bit timing and sequence in rfb_link.c) ---------------------

// XFER flags (p1)
#define RFB_XF_MOT     0x01 // assert MOT (low), then wait mot_cs_us
#define RFB_XF_CS      0x02 // assert CS (low), then wait cs_first_us
#define RFB_XF_RELEASE 0x04 // after the bytes: CS high, MOT high, all four lines idle
#define RFB_XF_NOIRQ   0x08 // interrupts off during the bytes only
#define RFB_XF_ALL     0x0F

// RECV flags (p1)
#define RFB_RECV_QUERY 0x01 // send the staged frame (p2 = n) first
#define RFB_RECV_ALL   0x01

#define RFB_FRAME_N_MAX  (RFB_BUF_SIZE - 3) // AA, n, ..., chk
#define RFB_LOAD_OFF_MAX (RFB_BUF_SIZE - 4)

// Set while the LED drain runs (rfb_leds.c): every burst then runs with
// interrupts off, as RFB_XF_NOIRQ, so the timer 2 tick cannot stretch bits.
extern __xdata bool rfb_link_noirq;

// txbuf: filled by LOAD. rxbuf: the MISO bytes of the last XFER/FRAME/RECV.
extern __xdata uint8_t rfb_txbuf[RFB_BUF_SIZE], rfb_rxbuf[RFB_BUF_SIZE];

// SCK high per drive mode. Called once per bit, after MOSI is set and MISO is
// sampled (the simulator tests break here). Not static, not inline.
void rfb_sck_release(void);

// Clocks rfb_txbuf[0..len) out and the MISO bytes into rfb_rxbuf, with the
// RFB_XF_* flags. len 1..RFB_BUF_SIZE (the caller checks). Returns ACK (P4.2)
// before the transfer in bit 0, after it in bit 1.
uint8_t rfb_xfer(uint8_t len, uint8_t flags);

// Sends one frame AA, n, rfb_txbuf[0..n), chk (chk = 0x55 - sum of the bytes
// before it) with the full MOT/CS sequence, once, then polls ACK for a toggle
// (as bb_spi_xfer). n 1..RFB_FRAME_N_MAX (the caller checks). The MISO bytes
// go to rfb_rxbuf. out_info4 = [ack_toggled, ack_before, frame_len, chk].
// Returns frame_len.
uint8_t rfb_frame(uint8_t n, __xdata uint8_t *out_info4);

// Clocks out count 0xFF bytes with the full MOT/CS sequence and interrupts off
// (as rf_fetch_4 / bb_spi_recv); the MISO bytes go to rfb_rxbuf[0..count).
// count 1..RFB_BUF_SIZE (the caller checks).
void rfb_recv(uint8_t count);

// --- WATCH (sampling loop in rfb_link.c) -----------------------------------

// Reads the WATCH levels once: RFB_WATCH_MISO / _ACK / _MOT bits. Called once
// per sample (the simulator tests break here). Not static, not inline.
uint8_t rfb_watch_sample(void);

// Samples the RFB_WATCH_* lines in mask every 10 us for ms milliseconds and
// counts their edges. ms 1..RFB_WATCH_MS_MAX, mask 1..RFB_WATCH_ALL (the
// caller checks). Writes the WATCH data to out28 and its length to *n. Drives
// no pin.
void rfb_watch(uint16_t ms, uint8_t mask, __xdata uint8_t *out28, uint8_t *n);

#pragma once

// RF bridge wire protocol. Plain #defines only: the host tool parses this file.
//
// Request:  SET_REPORT(Feature, ID 8, iface 1), RFB_REQ_LEN bytes after the ID:
//           [seq, op, p0, p1, p2, p3, p4]
// Response: GET_REPORT(Feature, ID 9, iface 1), RFB_RESP_LEN bytes after the ID:
//           [seq, status, op, n, data[28]]; n = valid data bytes, the rest is 0.
// After reset: seq 0, status OK, op 0xFF, n 0.

#define RFB_PROTO_VERSION 1

#define RFB_REQ_LEN  7
#define RFB_RESP_LEN 32
#define RFB_BUF_SIZE 32

#define RFB_OP_PING   0x00
#define RFB_OP_PINS   0x01
#define RFB_OP_PULLUP 0x02
#define RFB_OP_LOAD   0x03
#define RFB_OP_XFER   0x04
#define RFB_OP_FRAME  0x05
#define RFB_OP_RECV   0x06
#define RFB_OP_DRIVE  0x07
#define RFB_OP_WATCH  0x08
#define RFB_OP_CONFIG 0x09
#define RFB_OP_RXREAD 0x0A
#define RFB_OP_LPD    0x0B
#define RFB_OP_LPDLOG 0x0C
#define RFB_OP_INFO   0x0D
#define RFB_OP_P76    0x0E

#define RFB_ST_OK      0
#define RFB_ST_BUSY    1
#define RFB_ST_BAD_OP  2
#define RFB_ST_BAD_ARG 3

// Link lines (DRIVE p0) and pull-up lines (PULLUP p0)
#define RFB_LINE_MOT  0
#define RFB_LINE_CS   1
#define RFB_LINE_SCK  2
#define RFB_LINE_MOSI 3

#define RFB_PULL_MISO 0
#define RFB_PULL_ACK  1

// CONFIG keys (p0; RFB_CFG_READ = read only), values u16 LE in p1..p2
#define RFB_CFG_DRIVE_MODE    0
#define RFB_CFG_IDLE_MODE     1
#define RFB_CFG_MOT_CS_US     2
#define RFB_CFG_CS_FIRST_US   3
#define RFB_CFG_QUERY_READ_US 4
#define RFB_CFG_SCK_PAD       5
#define RFB_CFG_READ          0xFF

#define RFB_CFG_US_MAX 1000

#define RFB_DRIVE_OPENDRAIN 0
#define RFB_DRIVE_PUSHPULL  1

#define RFB_IDLE_PULLUP     0
#define RFB_IDLE_FLOAT      1
#define RFB_IDLE_DRIVE_HIGH 2

// PINS data: [lvl, lvl2, P0CR, P0PCR, P4CR, P4PCR, P7CR, P7PCR]
#define RFB_PINS_LEN   8
#define RFB_CONFIG_LEN 9

// WATCH: p0..p1 ms (1..RFB_WATCH_MS_MAX), p2 mask. Data: [first_lvls, edges_miso
// u16, edges_ack u16, edges_mot u16, k, k x (pin 0/1/2, t u16 in 10 us units)].
// first_lvls has the mask's lines only (other bits 0); t and the edge counts
// stop at 0xFFFF; k <= RFB_WATCH_K_MAX (the first edges, in time order).
#define RFB_WATCH_MISO   0x01
#define RFB_WATCH_ACK    0x02
#define RFB_WATCH_MOT    0x04
#define RFB_WATCH_ALL    0x07
#define RFB_WATCH_MS_MAX 2000
#define RFB_WATCH_K_MAX  6

// LPD (low-voltage detector, SH68F90 LPDCON/LPDSEL): level n (0..15) is
// 2.40 V + 0.15 V x n. A sweep selects each level, waits, reads LPDF:
// mask bit n = 1 if VDD is below level n. k = index of the lowest set bit
// (16 if none): VDD >= level k-1 (k > 0) and < level k (k < 16). LPD is off
// (LPDCON = 0) outside a sweep; its interrupt is never enabled.
// LPD (no params). Data: [mask u16, k, cable (P7.5 level)].
#define RFB_LPD_LEVELS 16
#define RFB_LPD_LEN    4
// LPDLOG: p0 action. A background sweep every RFB_LPDLOG_PERIOD_MS (approx.,
// main loop paced, see rfb_lpd.c) while running; it keeps going without USB.
// Data (READ/START/STOP, after the action): [running, count u16, k_min,
// k_max, last_mask u16, last_k, last_cable, count_c0 u16, count_c1 u16,
// k_min_c0, k_max_c0, k_min_c1, k_max_c1, nonmono u16, last_p76]
// c0/c1 = samples with cable (P7.5) 0/1. k_min = 0xFF and k_max = 0 while
// there is no sample. Counts stop at 0xFFFF. nonmono = samples whose mask is
// not 0xFFFF << k (levels disagree). last_k = last_cable = last_p76 = 0xFF
// before the first sample. START resets the stats (also while running); STOP
// keeps them. last_p76 = the P7.6 (LDO_CTRL) level driven during the sweep.
// BUCKETS (read only, changes nothing) has its own data layout:
// [running, last_p76, 4 x (count u16, k_min, k_max, k_sum u16)], bucket
// b = cable x 2 + p76 (0: c0 p0, 1: c0 p1, 2: c1 p0, 3: c1 p1). k_sum stops
// at 0xFFFF (mean k = k_sum / count while it is not saturated).
#define RFB_LPDLOG_READ      0
#define RFB_LPDLOG_START     1
#define RFB_LPDLOG_STOP      2
#define RFB_LPDLOG_BUCKETS   3
#define RFB_LPDLOG_LEN       20
#define RFB_LPDLOG_BKT_LEN   26
#define RFB_LPDLOG_BUCKETS_N 4
#define RFB_LPDLOG_PERIOD_MS 100

// INFO (no params): read-only copy of the flash info block (FAC = 1, MOVC
// reads only, as sh68f90/diag_info.c). Data: [code options 8 (0x1006-0x1009,
// 0x1100-0x1103), part number 5 (0x1209), ID code 5 (0x127B), customer ID 4
// (0x1000), operation number 2 (0x1004), serial number 4 (0x103C)].
#define RFB_INFO_LEN 28

// P76: P7.6 (kbdef LDO_CTRL, probably the battery boost enable) output level.
// p0 mode: LOW (0), HIGH (1), MIRROR (2, = !P7.5 cable detect, as stock; the
// boot default), PULSE (3), READ (0xFF, changes nothing).
// PULSE: p1 low ticks (1..255), p2 period ticks (0 = one pulse; else
// > low), p3 count (pulses, 0 = endless; must be 1 with period 0). A tick is
// one background pace step, ~RFB_LPDLOG_PERIOD_MS (main loop paced, as
// LPDLOG). Each pulse starts with P7.6 = 0 for `low` ticks, then MIRROR
// until the period ends. After the last pulse the mode is MIRROR. The
// firmware runs the schedule itself: it needs no host, so a pulse always ends
// even with USB gone. A reset (brown-out) gives MIRROR again.
// LOW holds P7.6 = 0 until the host changes it (no auto-restore).
// Data: [mode, level, cable, low, period, count_left, pulses_done u16,
// tick (in the current period)]. count_left = 0 = endless (PULSE).
#define RFB_P76_LOW    0
#define RFB_P76_HIGH   1
#define RFB_P76_MIRROR 2
#define RFB_P76_PULSE  3
#define RFB_P76_READ   0xFF
#define RFB_P76_LEN    9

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
#define RFB_OP_TLOG   0x0F
#define RFB_OP_LEDS   0x10

#define RFB_ST_OK      0
#define RFB_ST_BUSY    1
#define RFB_ST_BAD_OP  2
#define RFB_ST_BAD_ARG 3
#define RFB_ST_POWER   4 // LEDS ON refused: on battery with P76 mode LOW (boost held off)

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
// LPDLOG: p0 action. A background sweep every RFB_LPDLOG_PERIOD_MS (100 ms
// ticks of the 10 ms hardware time base, rfb_time.c) while running; it keeps
// going without USB.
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
// one 100 ms tick of the hardware time base (as LPDLOG). Each pulse starts with P7.6 = 0 for `low` ticks, then MIRROR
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

// TLOG: time series in XRAM, one record every `period` x 100 ms of the
// hardware time base (PWM2 bank, 10 ms steps, rfb_time.c), counted from
// START; ticks = 100 ms units since START. It needs no
// host: it runs on while USB is gone (suspend / bus reset / cable cut) and
// is only stopped by STOP, a new START or a reset.
// p0 action:
//   READ (0): header only.
//   START (1): p1..p2 period ticks (u16, >= 1), p3 probe_ms (0..RFB_TLOG_PROBE_MAX),
//     p4 flags (RFB_TLOG_F_*). Clears the ring and the counters.
//   STOP (2): header; the ring is kept.
//   RECORDS (3): p1..p2 = first seq. Data: [seq u16, k, k x RFB_TLOG_REC_LEN
//     bytes] for seq, seq+1, ... (k <= RFB_TLOG_READ_MAX, only records still
//     in the ring and < total; k = 0 past the end). The oldest seq still held
//     is max(0, total - RFB_TLOG_CAP).
//   BTCFG (4): p1 usage base (RFB_TLOG_BASE_MIN..MAX), p2 BT link for
//     link-mode (1..3). Header after.
//   SAMPLE (5): start one record now (also while stopped; with the flags of
//     the last START), then the header. Ignored while a record is in progress.
//   PROBECFG (6): p1..p2 blank_ms (u16, 0..RFB_TLOG_BLANK_MAX; default
//     RFB_TLOG_BLANK_DEF), p3..p4 mid_ms (u16, 0..blank_ms; default
//     RFB_TLOG_MID_DEF). Header after.
// Header: [running, flags, probe_ms, period u16, total u16, cap u16,
//   ticks u32 (since START), next_in u16 (ticks to the next record),
//   usage_base, bt_link, bt_bursts u16, bt_acks u16, rec_len, blank_ms u16,
//   mid_ms u16]
// Record: [k_now, k_lit, k_blank0, k_blank50, k_blank2, rflags]. k_now = LPD k with
//   P7.6 as driven and the LEDs as they are (bit RFB_TLOG_R_P76). k_lit is
//   always 0xFF (not measured: the LEDs are never lit with the boost off).
//   With probe_ms > 0 the record then runs a sequence: blank the LEDs (at
//   once; the LED tick keeps running, the frame buffer is kept), P7.6 = 0
//   (boost off), wait probe_ms (blocking, <= 200 ms), sweep = k_blank0; on
//   the time base (main loop and host ops keep running) sweep = k_blank50
//   mid_ms and k_blank2 blank_ms after the P7.6 = 0 moment (10 ms steps);
//   P7.6 back to its mode, then unblank: the LED power gate (rfb_leds.h)
//   lights them only BOOST_SETTLE_MS after P7.6 is 1 again on battery. The
//   record is stored (and sent) at the end. Without probe the four are 0xFF.
//   STOP / START abort a sequence (P7.6 back, unblank) and drop that record.
// BT telemetry (flag BT; only while cable = 0 unless ALWAYS): after each
//   record, five cmd 0x02 key frames then the empty one (flag 1). Frame i
//   (0..4): k1 = base + 11 + i, k2..k5 = base + nibble (high first) of
//   telemetry bytes 2i, 2i+1. Telemetry bytes: [seq u16, the 6 record
//   bytes, 0, chk = 0x5A ^ the 9 before]. Frames are
//   RFB_TLOG_GAP_MS apart.
#define RFB_TLOG_READ    0
#define RFB_TLOG_START   1
#define RFB_TLOG_STOP    2
#define RFB_TLOG_RECORDS 3
#define RFB_TLOG_BTCFG   4
#define RFB_TLOG_SAMPLE  5
#define RFB_TLOG_PROBECFG 6

#define RFB_TLOG_F_BT        0x01 // BT telemetry frames
#define RFB_TLOG_F_ALWAYS    0x02 // ... also while cable = 1
#define RFB_TLOG_F_LINK_ONCE 0x04 // link-mode [0, bt_link] before the first burst
#define RFB_TLOG_F_LINK_EACH 0x08 // link-mode [0, bt_link] before every burst
#define RFB_TLOG_F_WAKE      0x10 // wake (cmd 0x0B [0, 0]) before every burst
#define RFB_TLOG_F_ALL       0x1F

#define RFB_TLOG_R_CABLE  0x01 // P7.5 at the record
#define RFB_TLOG_R_P76    0x02 // P7.6 during the k_now sweep
#define RFB_TLOG_R_LEDS   0x04 // LED drain on
#define RFB_TLOG_R_PULSE  0x08 // P76 PULSE mode running
#define RFB_TLOG_R_BT     0x10 // telemetry frames sent for this record
#define RFB_TLOG_R_ACK    0x20 // ... and ACK toggled on every one of them
#define RFB_TLOG_R_NONMON 0x40 // a sweep mask was not monotonic

#define RFB_TLOG_CAP        400
#define RFB_TLOG_REC_LEN    6
#define RFB_TLOG_READ_MAX   4
#define RFB_TLOG_HDR_LEN    26
#define RFB_TLOG_PROBE_MAX  200
#define RFB_TLOG_PERIOD_DEF 100 // ticks (~10 s)
#define RFB_TLOG_BASE_DEF   0x68 // F13: proven to reach the host
#define RFB_TLOG_BASE_MIN   0x04
#define RFB_TLOG_BASE_MAX   0xF0
#define RFB_TLOG_LINK_DEF   2    // BT2
#define RFB_TLOG_GAP_MS     20
#define RFB_TLOG_MARK       11   // k1 = base + 11 + frame index
#define RFB_TLOG_FRAMES     5
#define RFB_TLOG_BLANK_DEF  2000 // ms
#define RFB_TLOG_BLANK_MAX  5000
#define RFB_TLOG_MID_DEF    50 // ms

// LEDS: LED drain, the default layout's verified RGB matrix driver (layouts/
// default/indicators.c) with FX_SOLID: all key LEDs static white at a
// brightness, multiplexed by the timer 2 tick as in the default image.
// p0: OFF (0) or ON (1); p1 brightness (ON), clamped by the firmware to
// RFB_LEDS_BRIGHTNESS_MAX (the response holds the value used). OFF stops the tick
// (ET2 = 0), parks the PWMs and clears every sink. Boot: off, no tick.
// While on, every link burst runs with interrupts off (the tick ISR would
// stretch bits by up to ~0.4 ms). Data: [on, brightness, ticks_running].
// Power gate: on battery (P7.5 = 0) the LEDs are dark unless P7.6 = 1 for
// at least BOOST_SETTLE_MS (rfb_leds.h); ON starts dark and lights when the
// gate allows. ON on battery with P76 mode LOW: RFB_ST_POWER, no change.
#define RFB_LEDS_OFF 0
#define RFB_LEDS_ON  1
#define RFB_LEDS_LEN 3
// Compile-time ceiling: the highest brightness the default layout allows
// (LED_BRIGHTNESS_DEFAULT = 255, proven on the board). Lower it here only.
#define RFB_LEDS_BRIGHTNESS_MAX 255

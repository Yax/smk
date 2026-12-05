#include "rfbridge.h"
#include "rfb_link.h"
#include "rfb_lpd.h"
#include "rfb_p76.h"
#include "rfb_tlog.h"
#include "rfb_leds.h"
#include "rfb_time.h"
#include "rfb_sleep.h"
#include "flash.h"
#include "report.h"
#include "debug.h"
#include "delay.h"
#include <string.h>

#define RFB_DATA_LEN (RFB_RESP_LEN - 4)

// Response layout (rfb_resp index)
#define RESP_SEQ    1
#define RESP_STATUS 2
#define RESP_OP     3
#define RESP_N      4
#define RESP_DATA   5

__xdata uint8_t       rfb_req[RFB_REQ_LEN];
volatile __xdata bool rfb_pending;
__xdata uint8_t       rfb_resp[1 + RFB_RESP_LEN] = {REPORT_ID_RFB_RESP, 0, RFB_ST_OK, 0xFF, 0};

// An op's data, copied to the response when it is done.
static __xdata uint8_t rfb_data[RFB_DATA_LEN];

void rfbridge_on_request(const __xdata uint8_t *req7)
{
    if (rfb_pending) {
        return; // an op is still running: keep its request and its BUSY response
    }
    for (uint8_t i = 0; i < RFB_REQ_LEN; i++) {
        rfb_req[i] = req7[i];
    }
    rfb_resp[RESP_SEQ]    = rfb_req[0];
    rfb_resp[RESP_STATUS] = RFB_ST_BUSY;
    rfb_resp[RESP_OP]     = rfb_req[1];
    rfb_resp[RESP_N]      = 0;
    rfb_pending           = true;
}

static uint8_t op_ping(uint8_t *n)
{
    rfb_data[0] = RFB_PROTO_VERSION;
    rfb_data[1] = RFB_BUF_SIZE;
    rfb_data[2] = 'r';
    rfb_data[3] = 'f';
    rfb_data[4] = 'b';
    *n          = 5;
    return RFB_ST_OK;
}

// Request parameters p0..p4
#define P(i) rfb_req[2 + (i)]

// Every op checks all its arguments before it touches a pin or a setting.

static uint8_t op_pins(uint8_t *n)
{
    *n = rfb_pins(rfb_data);
    return RFB_ST_OK;
}

static uint8_t op_pullup(uint8_t *n)
{
    if (P(0) > RFB_PULL_ACK || P(1) > 1) {
        return RFB_ST_BAD_ARG;
    }
    rfb_pullup(P(0), P(1));
    delay_us(50); // let the line settle before the sample
    *n = rfb_pins(rfb_data);
    return RFB_ST_OK;
}

static uint8_t op_drive(uint8_t *n)
{
    if (P(0) > RFB_LINE_MOSI || P(1) > 1) {
        return RFB_ST_BAD_ARG;
    }
    rfb_drive(P(0), P(1));
    *n = rfb_pins(rfb_data);
    return RFB_ST_OK;
}

static uint8_t op_config(uint8_t *n)
{
    if (P(0) != RFB_CFG_READ) {
        uint8_t st = rfb_config_set(P(0), (uint16_t)P(1) | ((uint16_t)P(2) << 8));
        if (st != RFB_ST_OK) {
            return st;
        }
    }
    rfb_config_get(rfb_data);
    *n = RFB_CONFIG_LEN;
    return RFB_ST_OK;
}

static uint8_t op_load(void)
{
    if (P(0) > RFB_LOAD_OFF_MAX) {
        return RFB_ST_BAD_ARG;
    }
    for (uint8_t i = 0; i < 4; i++) {
        rfb_txbuf[P(0) + i] = P(1 + i);
    }
    return RFB_ST_OK;
}

// Copies rfb_rxbuf[0..count) after `head` bytes of rfb_data, as far as it fits.
static uint8_t data_rx(uint8_t head, uint8_t count)
{
    uint8_t room = RFB_DATA_LEN - head;
    if (count > room) {
        count = room;
    }
    for (uint8_t i = 0; i < count; i++) {
        rfb_data[head + i] = rfb_rxbuf[i];
    }
    return head + count;
}

static uint8_t op_xfer(uint8_t *n)
{
    uint8_t len = P(0), flags = P(1);
    if (len == 0 || len > RFB_BUF_SIZE || (flags & ~RFB_XF_ALL)) {
        return RFB_ST_BAD_ARG;
    }
    uint8_t acks = rfb_xfer(len, flags);
    rfb_data[0]  = acks & 0x01;
    rfb_data[1]  = (acks >> 1) & 0x01;
    *n           = data_rx(2, len);
    return RFB_ST_OK;
}

static uint8_t op_frame(uint8_t *n)
{
    if (P(0) == 0 || P(0) > RFB_FRAME_N_MAX) {
        return RFB_ST_BAD_ARG;
    }
    uint8_t len = rfb_frame(P(0), rfb_data); // [ack_toggled, ack_before, len, chk]
    *n          = data_rx(4, len);
    return RFB_ST_OK;
}

static uint8_t op_recv(uint8_t *n)
{
    uint8_t count = P(0), flags = P(1), fn = P(2);
    if (count == 0 || count > RFB_BUF_SIZE || (flags & ~RFB_RECV_ALL)) {
        return RFB_ST_BAD_ARG;
    }
    if ((flags & RFB_RECV_QUERY) && (fn == 0 || fn > RFB_FRAME_N_MAX)) {
        return RFB_ST_BAD_ARG;
    }
    if (flags & RFB_RECV_QUERY) {
        rfb_frame(fn, rfb_data); // its info is not reported; rfb_data is rewritten below
        delay_us(rfb_cfg.query_read_us);
    }
    rfb_recv(count);
    rfb_data[0] = count;
    *n          = data_rx(1, count);
    return RFB_ST_OK;
}

static uint8_t op_watch(uint8_t *n)
{
    uint16_t ms   = (uint16_t)P(0) | ((uint16_t)P(1) << 8);
    uint8_t  mask = P(2);
    if (ms == 0 || ms > RFB_WATCH_MS_MAX || mask == 0 || (mask & ~RFB_WATCH_ALL)) {
        return RFB_ST_BAD_ARG;
    }
    rfb_watch(ms, mask, rfb_data, n);
    return RFB_ST_OK;
}

static uint8_t op_rxread(uint8_t *n)
{
    uint8_t off = P(0);
    if (off >= RFB_BUF_SIZE) {
        return RFB_ST_BAD_ARG;
    }
    uint8_t count = RFB_BUF_SIZE - off;
    if (count > RFB_DATA_LEN) {
        count = RFB_DATA_LEN;
    }
    for (uint8_t i = 0; i < count; i++) {
        rfb_data[i] = rfb_rxbuf[off + i];
    }
    *n = count;
    return RFB_ST_OK;
}

static uint8_t op_lpd(uint8_t *n)
{
    rfb_lpd_read(rfb_data);
    *n = RFB_LPD_LEN;
    return RFB_ST_OK;
}

static uint8_t op_lpdlog(uint8_t *n)
{
    if (P(0) > RFB_LPDLOG_BUCKETS) {
        return RFB_ST_BAD_ARG;
    }
    rfb_lpd_log(P(0), rfb_data);
    *n = (P(0) == RFB_LPDLOG_BUCKETS) ? RFB_LPDLOG_BKT_LEN : RFB_LPDLOG_LEN;
    return RFB_ST_OK;
}

static uint8_t op_p76(uint8_t *n)
{
    uint8_t st = rfb_p76_op(&P(0), rfb_data);
    if (st == RFB_ST_OK) {
        *n = RFB_P76_LEN;
    }
    return st;
}

static uint8_t op_tlog(uint8_t *n)
{
    return rfb_tlog_op(&P(0), rfb_data, n);
}

static uint8_t op_sleep(uint8_t *n)
{
    return rfb_sleep_op(&P(0), rfb_data, n);
}

static uint8_t op_leds(uint8_t *n)
{
    uint8_t st = rfb_leds_op(&P(0), rfb_data);
    if (st == RFB_ST_OK) {
        *n = RFB_LEDS_LEN;
    }
    return st;
}

// Background pacer for the SLEEP poll (every pass), LPDLOG and the P76 PULSE schedule: one tick per
// RFB_TICK_STEPS steps of the 10 ms hardware time base (rfb_time.c), so a
// tick is 100 ms whatever the main loop does (LED tick, link bursts). A
// pass that comes late runs the missed ticks at once (P76 steps; at most one
// LPD sweep per pass). TLOG keeps its own schedule on the same time base.
#define RFB_TICK_STEPS (RFB_LPDLOG_PERIOD_MS / RFB_TIME_STEP_MS)

static __xdata uint16_t tick_t0; // time base value at the start of the current tick

void rfb_pace_reset(void)
{
    tick_t0 = rfb_time_now();
}

static void background_task(void)
{
    // First: a wake record (and its BT copy, which takes a while) before
    // the pacers read the time.
    rfb_sleep_poll();

    uint16_t now = rfb_time_now();

    if (rfb_tlog_active()) {
        rfb_tlog_poll(now);
    }
    if (!rfb_lpd_logging() && !rfb_p76_timed()) {
        tick_t0 = now; // idle: the next start never catches up old ticks
        return;
    }
    bool swept = false;
    while ((uint16_t)(now - tick_t0) >= RFB_TICK_STEPS) {
        tick_t0 += RFB_TICK_STEPS;
        if (!swept) {
            rfb_lpd_log_tick(); // a sample sees the P7.6 level of the tick before it
            swept = true;
        }
        rfb_p76_tick();
    }
}

// Info block areas of INFO, in data order (sh68f90/diag_info.c addresses).
static const __code uint16_t info_addr[] = {0x1006, 0x1100, 0x1209, 0x127B, 0x1000, 0x1004, 0x103C};
static const __code uint8_t  info_len[]  = {4, 4, 5, 5, 4, 2, 4};

static uint8_t op_info(uint8_t *n)
{
    uint8_t off = 0;
    for (uint8_t i = 0; i < sizeof(info_len); i++) {
        // MOVC reads with FAC set, interrupts off, FLASHCON = 0 after: no
        // SSP key, program or erase command.
        flash_read_into(FLASH_DATA, info_addr[i], rfb_data + off, info_len[i]);
        off += info_len[i];
    }
    *n = off; // RFB_INFO_LEN
    return RFB_ST_OK;
}

void rfbridge_task(void)
{
    static bool link_ready = false;

    if (!link_ready) {
        rfb_link_init(); // idle state only: nothing goes to the BK3632
        rfb_time_init();
        rfb_lpd_init();
        rfb_tlog_init();
        rfb_leds_init();
        rfb_sleep_init();
        link_ready = true;
    }
    // Background LPD sampler and P7.6 pulses (only while they run): they need
    // no host, so they keep going while USB is detached.
    background_task();
    if (!rfb_pending) {
        return;
    }

    uint8_t op = rfb_req[1];
    uint8_t n  = 0;
    uint8_t st;

    switch (op) {
        case RFB_OP_PING:
            st = op_ping(&n);
            break;
        case RFB_OP_PINS:
            st = op_pins(&n);
            break;
        case RFB_OP_PULLUP:
            st = op_pullup(&n);
            break;
        case RFB_OP_LOAD:
            st = op_load();
            break;
        case RFB_OP_XFER:
            st = op_xfer(&n);
            break;
        case RFB_OP_FRAME:
            st = op_frame(&n);
            break;
        case RFB_OP_RECV:
            st = op_recv(&n);
            break;
        case RFB_OP_RXREAD:
            st = op_rxread(&n);
            break;
        case RFB_OP_DRIVE:
            st = op_drive(&n);
            break;
        case RFB_OP_WATCH:
            st = op_watch(&n);
            break;
        case RFB_OP_CONFIG:
            st = op_config(&n);
            break;
        case RFB_OP_LPD:
            st = op_lpd(&n);
            break;
        case RFB_OP_LPDLOG:
            st = op_lpdlog(&n);
            break;
        case RFB_OP_INFO:
            st = op_info(&n);
            break;
        case RFB_OP_P76:
            st = op_p76(&n);
            break;
        case RFB_OP_TLOG:
            st = op_tlog(&n);
            break;
        case RFB_OP_LEDS:
            st = op_leds(&n);
            break;
        case RFB_OP_SLEEP:
            st = op_sleep(&n);
            break;
        default:
            st = RFB_ST_BAD_OP;
            break;
    }

    // Commit in one go, with the USB ISR held off: a GET_REPORT sees either the
    // BUSY response or the whole final one (seq is in its first packet).
    __critical
    {
        rfb_resp[RESP_SEQ]    = rfb_req[0];
        rfb_resp[RESP_STATUS] = st;
        rfb_resp[RESP_OP]     = op;
        rfb_resp[RESP_N]      = n;
        for (uint8_t i = 0; i < RFB_DATA_LEN; i++) {
            rfb_resp[RESP_DATA + i] = (i < n) ? rfb_data[i] : 0;
        }
        rfb_pending = false;
    }

    dprintf("rfb op=%02x st=%u n=%u\r\n", (unsigned)op, (unsigned)st, (unsigned)n);
}

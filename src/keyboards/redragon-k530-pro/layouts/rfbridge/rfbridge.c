#include "rfbridge.h"
#include "rfb_link.h"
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

void rfbridge_task(void)
{
    static bool link_ready = false;

    if (!link_ready) {
        rfb_link_init(); // idle state only: nothing goes to the BK3632
        link_ready = true;
    }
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
        case RFB_OP_DRIVE:
            st = op_drive(&n);
            break;
        case RFB_OP_CONFIG:
            st = op_config(&n);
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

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

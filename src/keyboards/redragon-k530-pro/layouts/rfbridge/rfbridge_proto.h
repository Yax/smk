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

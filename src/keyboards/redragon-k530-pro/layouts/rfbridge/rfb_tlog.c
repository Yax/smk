#include "rfb_tlog.h"
#include "rfb_lpd.h"
#include "rfb_p76.h"
#include "rfb_leds.h"
#include "rfb_link.h"
#include "rfb_time.h"
#include "kbdef.h"
#include "delay.h"
#include "watchdog.h"

// Ring of RFB_TLOG_CAP records; record `seq` is at seq % RFB_TLOG_CAP.
static __xdata uint8_t ring[RFB_TLOG_CAP][RFB_TLOG_REC_LEN];

static __xdata struct {
    bool     running, link_sent;
    uint8_t  flags, probe_ms, base, link;
    uint16_t period, total, bursts, acks;
    uint16_t last_now;          // time base at the last poll
    uint32_t elapsed, next_due; // 10 ms steps since START; when the next record is due
} tl;

static __xdata uint8_t tx_info[4];

void rfb_tlog_init(void)
{
    tl.running = false;
    tl.flags   = 0;
    tl.probe_ms = 0;
    tl.period   = RFB_TLOG_PERIOD_DEF;
    tl.total    = 0;
    tl.elapsed  = 0;
    tl.next_due = (uint32_t)RFB_TLOG_PERIOD_DEF * 10;
    tl.bursts  = 0;
    tl.acks    = 0;
    tl.base    = RFB_TLOG_BASE_DEF;
    tl.link    = RFB_TLOG_LINK_DEF;
    tl.link_sent = false;
}

bool rfb_tlog_running(void)
{
    return tl.running;
}

static bool cable(void)
{
    // P7 read as a byte (the simulator models P7.5 for byte reads only)
    return (P7 & CABLE_DETECT_P7_5) != 0;
}

static bool monotonic(uint16_t mask, uint8_t k)
{
    return mask == ((k >= RFB_LPD_LEVELS) ? 0 : (uint16_t)(0xFFFFu << k));
}

// One frame of n bytes from rfb_txbuf; true if ACK toggled.
static bool send_frame(uint8_t n)
{
    rfb_frame(n, tx_info);
    return tx_info[0] != 0;
}

static bool send_short(uint8_t cmd, uint8_t a, uint8_t b)
{
    rfb_txbuf[0] = cmd;
    rfb_txbuf[1] = a;
    rfb_txbuf[2] = b;
    return send_frame(3);
}

static void gap(void)
{
    for (uint8_t i = 0; i < RFB_TLOG_GAP_MS; i++) {
        watchdog_kick();
        delay_us(1000);
    }
}

// cmd 0x02 key frame: [mods 0, k1..k5, flag, 21 x 0]; empty when k is NULL.
static bool send_keys(const __xdata uint8_t *k5)
{
    rfb_txbuf[0] = 0x02;
    for (uint8_t i = 1; i <= 28; i++) {
        rfb_txbuf[i] = 0;
    }
    if (k5) {
        for (uint8_t i = 0; i < 5; i++) {
            rfb_txbuf[2 + i] = k5[i];
        }
    } else {
        rfb_txbuf[7] = 1; // flag: empty report
    }
    return send_frame(29);
}

bool rfb_tlog_send(uint16_t seq, const __xdata uint8_t *rec3)
{
    static __xdata uint8_t b[6], k5[5];
    bool all = true;

    b[0] = (uint8_t)seq;
    b[1] = (uint8_t)(seq >> 8);
    b[2] = rec3[0];
    b[3] = rec3[1];
    b[4] = rec3[2];
    b[5] = 0x5A ^ b[0] ^ b[1] ^ b[2] ^ b[3] ^ b[4];

    if ((tl.flags & RFB_TLOG_F_WAKE)) {
        send_short(0x0B, 0, 0);
        gap();
    }
    if ((tl.flags & RFB_TLOG_F_LINK_EACH) || ((tl.flags & RFB_TLOG_F_LINK_ONCE) && !tl.link_sent)) {
        send_short(0x01, 0, tl.link);
        tl.link_sent = true;
        gap();
    }
    for (uint8_t f = 0; f < 3; f++) {
        k5[0] = tl.base + RFB_TLOG_MARK + f;
        k5[1] = tl.base + (b[2 * f] >> 4);
        k5[2] = tl.base + (b[2 * f] & 0x0F);
        k5[3] = tl.base + (b[2 * f + 1] >> 4);
        k5[4] = tl.base + (b[2 * f + 1] & 0x0F);
        if (!send_keys(k5)) {
            all = false;
        }
        gap();
    }
    if (!send_keys(0)) {
        all = false;
    }
    return all;
}

static void take_record(void)
{
    __xdata uint8_t *r = ring[tl.total % RFB_TLOG_CAP];
    uint8_t  fl  = 0;
    uint16_t mask = rfb_lpd_sweep();
    uint8_t  k    = rfb_lpd_k(mask);

    if (!monotonic(mask, k)) {
        fl |= RFB_TLOG_R_NONMON;
    }
    if (rfb_p76_level()) {
        fl |= RFB_TLOG_R_P76;
    }
    r[0] = k;
    r[1] = 0xFF;
    if (tl.probe_ms) {
        // P7.6 low for probe_ms, one sweep, then the mode's level at once.
        // Blocking: no main loop pass (and no other P7.6 write) in between.
        LDO_CTRL = 0;
        for (uint8_t i = 0; i < tl.probe_ms; i++) {
            watchdog_kick();
            delay_us(1000);
        }
        mask = rfb_lpd_sweep();
        rfb_p76_apply();
        k    = rfb_lpd_k(mask);
        r[1] = k;
        if (!monotonic(mask, k)) {
            fl |= RFB_TLOG_R_NONMON;
        }
    }
    if (cable()) {
        fl |= RFB_TLOG_R_CABLE;
    }
    if (rfb_leds_on()) {
        fl |= RFB_TLOG_R_LEDS;
    }
    if (rfb_p76_timed()) {
        fl |= RFB_TLOG_R_PULSE;
    }
    r[2] = fl;
    if ((tl.flags & RFB_TLOG_F_BT) && (!(fl & RFB_TLOG_R_CABLE) || (tl.flags & RFB_TLOG_F_ALWAYS))) {
        bool ack = rfb_tlog_send(tl.total, r);
        r[2] |= RFB_TLOG_R_BT | (ack ? RFB_TLOG_R_ACK : 0);
        if (tl.bursts != 0xFFFF) {
            tl.bursts++;
        }
        if (ack && tl.acks != 0xFFFF) {
            tl.acks++;
        }
    }
    if (tl.total != 0xFFFF) {
        tl.total++;
    }
}

void rfb_tlog_poll(uint16_t now)
{
    tl.elapsed += (uint16_t)(now - tl.last_now); // polled far more often than the 655 s wrap
    tl.last_now = now;
    if (tl.elapsed >= tl.next_due) {
        // One record per poll; a late poll (a long WATCH) takes the missed
        // ones on the next passes, each at its own slot in `seq`.
        tl.next_due += (uint32_t)tl.period * 10;
        take_record();
    }
}

static void header(__xdata uint8_t *out, uint8_t *n)
{
    out[0]  = tl.running;
    out[1]  = tl.flags;
    out[2]  = tl.probe_ms;
    out[3]  = (uint8_t)tl.period;
    out[4]  = (uint8_t)(tl.period >> 8);
    out[5]  = (uint8_t)tl.total;
    out[6]  = (uint8_t)(tl.total >> 8);
    out[7]  = (uint8_t)RFB_TLOG_CAP;
    out[8]  = (uint8_t)(RFB_TLOG_CAP >> 8);
    uint32_t ticks   = tl.elapsed / 10; // 100 ms units
    uint32_t next_in = (tl.next_due > tl.elapsed) ? (tl.next_due - tl.elapsed + 9) / 10 : 0;
    out[9]  = (uint8_t)ticks;
    out[10] = (uint8_t)(ticks >> 8);
    out[11] = (uint8_t)(ticks >> 16);
    out[12] = (uint8_t)(ticks >> 24);
    out[13] = (uint8_t)next_in;
    out[14] = (uint8_t)(next_in >> 8);
    out[15] = tl.base;
    out[16] = tl.link;
    out[17] = (uint8_t)tl.bursts;
    out[18] = (uint8_t)(tl.bursts >> 8);
    out[19] = (uint8_t)tl.acks;
    out[20] = (uint8_t)(tl.acks >> 8);
    out[21] = RFB_TLOG_REC_LEN;
    *n      = RFB_TLOG_HDR_LEN;
}

static void records(uint16_t seq, __xdata uint8_t *out, uint8_t *n)
{
    uint16_t oldest = (tl.total > RFB_TLOG_CAP) ? tl.total - RFB_TLOG_CAP : 0;
    uint8_t  k      = 0;

    if (seq < oldest) {
        seq = oldest;
    }
    out[0] = (uint8_t)seq;
    out[1] = (uint8_t)(seq >> 8);
    while (k < RFB_TLOG_READ_MAX && seq < tl.total) {
        const __xdata uint8_t *r = ring[seq % RFB_TLOG_CAP];
        __xdata uint8_t       *o = out + 3 + k * RFB_TLOG_REC_LEN;
        o[0] = r[0];
        o[1] = r[1];
        o[2] = r[2];
        k++;
        seq++;
    }
    out[2] = k;
    *n     = 3 + k * RFB_TLOG_REC_LEN;
}

uint8_t rfb_tlog_op(const __xdata uint8_t *p, __xdata uint8_t *out, uint8_t *n)
{
    uint16_t u = (uint16_t)p[1] | ((uint16_t)p[2] << 8);

    switch (p[0]) {
        case RFB_TLOG_READ:
            break;
        case RFB_TLOG_START:
            if (u == 0 || p[3] > RFB_TLOG_PROBE_MAX || (p[4] & ~RFB_TLOG_F_ALL)) {
                return RFB_ST_BAD_ARG;
            }
            tl.period    = u;
            tl.probe_ms  = p[3];
            tl.flags     = p[4];
            tl.total     = 0;
            tl.elapsed   = 0;
            tl.next_due  = (uint32_t)u * 10;
            tl.last_now  = rfb_time_now();
            tl.bursts    = 0;
            tl.acks      = 0;
            tl.link_sent = false;
            tl.running   = true;
            break;
        case RFB_TLOG_STOP:
            tl.running = false;
            break;
        case RFB_TLOG_RECORDS:
            records(u, out, n);
            return RFB_ST_OK;
        case RFB_TLOG_BTCFG:
            if (p[1] < RFB_TLOG_BASE_MIN || p[1] > RFB_TLOG_BASE_MAX || p[2] < 1 || p[2] > 3) {
                return RFB_ST_BAD_ARG;
            }
            tl.base = p[1];
            tl.link = p[2];
            break;
        case RFB_TLOG_SAMPLE:
            take_record();
            break;
        default:
            return RFB_ST_BAD_ARG;
    }
    header(out, n);
    return RFB_ST_OK;
}

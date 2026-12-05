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
    uint16_t blank_ms, mid_ms;
    bool     busy, mid_done;              // a probe sequence is waiting (blank_ms)
    uint16_t wait_t0;           // time base when the wait began
    uint8_t  fl;                // rflags of the record in progress
} tl;

static __xdata uint8_t cur[RFB_TLOG_REC_LEN]; // the record in progress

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
    tl.blank_ms  = RFB_TLOG_BLANK_DEF;
    tl.mid_ms    = RFB_TLOG_MID_DEF;
    tl.busy      = false;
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

bool rfb_tlog_send(uint16_t seq, const __xdata uint8_t *rec)
{
    static __xdata uint8_t b[2 * RFB_TLOG_FRAMES], k5[5];
    bool all = true;

    b[0] = (uint8_t)seq;
    b[1] = (uint8_t)(seq >> 8);
    b[8] = 0;
    b[9] = 0x5A ^ b[0] ^ b[1];
    for (uint8_t i = 0; i < RFB_TLOG_REC_LEN; i++) {
        b[2 + i] = rec[i];
        b[9] ^= rec[i];
    }

    if ((tl.flags & RFB_TLOG_F_WAKE)) {
        send_short(0x0B, 0, 0);
        gap();
    }
    if ((tl.flags & RFB_TLOG_F_LINK_EACH) || ((tl.flags & RFB_TLOG_F_LINK_ONCE) && !tl.link_sent)) {
        send_short(0x01, 0, tl.link);
        tl.link_sent = true;
        gap();
    }
    for (uint8_t f = 0; f < RFB_TLOG_FRAMES; f++) {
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

// One sweep; its k, and RFB_TLOG_R_NONMON into tl.fl if the mask is not
// monotonic.
static uint8_t sweep_k(void)
{
    uint16_t mask = rfb_lpd_sweep();
    uint8_t  k    = rfb_lpd_k(mask);
    if (!monotonic(mask, k)) {
        tl.fl |= RFB_TLOG_R_NONMON;
    }
    return k;
}

static void wait_ms(uint8_t ms)
{
    for (uint8_t i = 0; i < ms; i++) {
        watchdog_kick();
        delay_us(1000);
    }
}

// The rest of a record (after the sequence, if any): flags, store, send.
static void finish_record(void)
{
    __xdata uint8_t *r = ring[tl.total % RFB_TLOG_CAP];

    if (cable()) {
        tl.fl |= RFB_TLOG_R_CABLE;
    }
    if (rfb_leds_on()) {
        tl.fl |= RFB_TLOG_R_LEDS;
    }
    if (rfb_p76_timed()) {
        tl.fl |= RFB_TLOG_R_PULSE;
    }
    cur[5] = tl.fl;
    for (uint8_t i = 0; i < RFB_TLOG_REC_LEN; i++) {
        r[i] = cur[i];
    }
    if ((tl.flags & RFB_TLOG_F_BT) && (!(tl.fl & RFB_TLOG_R_CABLE) || (tl.flags & RFB_TLOG_F_ALWAYS))) {
        bool ack = rfb_tlog_send(tl.total, r);
        r[5] |= RFB_TLOG_R_BT | (ack ? RFB_TLOG_R_ACK : 0);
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

// Ends a probe sequence: P7.6 back to its mode, then the LEDs back. The
// power gate (rfb_leds.c) keeps them dark on battery until P7.6 has been 1
// for BOOST_SETTLE_MS.
static void probe_release(void)
{
    rfb_p76_force_low(false);
    rfb_leds_blank(false);
    tl.busy = false;
}

static void begin_record(void)
{
    tl.fl = 0;
    if (rfb_p76_level()) {
        tl.fl |= RFB_TLOG_R_P76;
    }
    cur[0] = sweep_k(); // k_now: boost and LEDs as they are
    cur[1] = cur[2] = cur[3] = cur[4] = 0xFF; // k_lit: never measured (LEDs never lit with the boost off)
    if (!tl.probe_ms) {
        finish_record();
        return;
    }
    rfb_leds_blank(true);    // dark first (sink and PWMs off at once) ...
    rfb_p76_force_low(true); // ... then boost off until probe_release()
    tl.wait_t0 = rfb_time_now();
    wait_ms(tl.probe_ms);
    cur[2]      = sweep_k(); // k_blank0
    tl.mid_done = false;
    tl.busy     = true; // k_blank50 and k_blank2 later, from rfb_tlog_poll()
}

static void probe_step(uint16_t now)
{
    uint16_t dt = (uint16_t)(now - tl.wait_t0);
    if (!tl.mid_done) {
        if (dt < (tl.mid_ms + 9) / 10) {
            return;
        }
        cur[3]      = sweep_k(); // k_blank50
        tl.mid_done = true;
    }
    if (dt < (tl.blank_ms + 9) / 10) {
        return;
    }
    cur[4] = sweep_k(); // k_blank2
    probe_release();
    finish_record();
}

bool rfb_tlog_active(void)
{
    return tl.running || tl.busy;
}

void rfb_tlog_poll(uint16_t now)
{
    if (tl.running) {
        tl.elapsed += (uint16_t)(now - tl.last_now); // polled far more often than the 655 s wrap
    }
    tl.last_now = now;
    if (tl.busy) {
        probe_step(now);
        return;
    }
    if (tl.running && tl.elapsed >= tl.next_due) {
        // One record at a time; a late poll (a long WATCH, a probe longer
        // than the period) takes the missed ones next, each in its own seq.
        tl.next_due += (uint32_t)tl.period * 10;
        begin_record();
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
    out[22] = (uint8_t)tl.blank_ms;
    out[23] = (uint8_t)(tl.blank_ms >> 8);
    out[24] = (uint8_t)tl.mid_ms;
    out[25] = (uint8_t)(tl.mid_ms >> 8);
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
        for (uint8_t i = 0; i < RFB_TLOG_REC_LEN; i++) {
            o[i] = r[i];
        }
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
            if (tl.busy) {
                probe_release(); // that record is dropped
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
            if (tl.busy) {
                probe_release(); // that record is dropped
            }
            tl.running = false;
            break;
        case RFB_TLOG_PROBECFG: {
            uint16_t mid = (uint16_t)p[3] | ((uint16_t)p[4] << 8);
            if (u > RFB_TLOG_BLANK_MAX || mid > u) {
                return RFB_ST_BAD_ARG;
            }
            tl.blank_ms = u;
            tl.mid_ms   = mid;
            break;
        }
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
            if (!tl.busy) {
                begin_record();
            }
            break;
        default:
            return RFB_ST_BAD_ARG;
    }
    header(out, n);
    return RFB_ST_OK;
}

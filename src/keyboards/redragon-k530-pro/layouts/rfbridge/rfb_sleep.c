#include "rfb_sleep.h"
#include "rfb_time.h"
#include "rfb_tlog.h"
#include "rfb_leds.h"
#include "k530_sleep.h"
#include "user_sleep.h"
#include "extint.h"
#include "usb.h"
#include "sleep.h"
#include "kbdef.h"

// The bridge changes production behaviour only through k530_sleep_cfg and
// sleep_request_now(); it learns what happened from k530_sleep_state. A new
// k530_sleep_state.count means a sleep ended (user_sleep_wake writes the
// count last). rfb_leds.c keeps its own copy of the last count it has seen
// for the LED power gate: the two never write each other's state.

#define CAP_MASK (RFB_SLEEP_LOG_CAP - 1)
_Static_assert((RFB_SLEEP_LOG_CAP & CAP_MASK) == 0, "log index wraps with total: power of 2");
_Static_assert(RFB_SLEEP_LOG_CAP <= 128, "held and total are 8-bit");
_Static_assert(RFB_SLEEP_STATE_LEN == 10 + 2 * RFB_SLEEP_STAMPS, "state layout");
_Static_assert(RFB_SLEEP_LOG_LEN == 3 + RFB_SLEEP_REC_LEN, "log layout");
_Static_assert(RFB_SLEEP_STATE_LEN <= RFB_RESP_LEN - 4, "state fits a response");

#define REC_SEQ    0
#define REC_MODE   1
#define REC_WAKE   2
#define REC_PINS   3
#define REC_ROWS   4
#define REC_CFG    5
#define REC_BEFORE 7
#define REC_AFTER  11
#define REC_SUSP   15
_Static_assert(REC_SUSP + 1 == RFB_SLEEP_REC_LEN, "record layout");

#define BT_CHUNK 6 // record bytes per telemetry message (RFB_TLOG_REC_LEN)
#define BT_MSGS  3
_Static_assert(BT_CHUNK == RFB_TLOG_REC_LEN, "BT chunk = one TLOG record");
_Static_assert(BT_CHUNK * BT_MSGS >= RFB_SLEEP_REC_LEN, "BT messages carry the record");

static __xdata uint8_t  arm, bt, total, held, seen_count, last_susp, k;
static __xdata bool     now_pending;
static __xdata uint16_t delay_steps;
static __xdata uint32_t delay_t0, count_t0, t_last_pass;
static __xdata uint16_t stamps[RFB_SLEEP_STAMPS];
static __xdata uint8_t  ring[RFB_SLEEP_LOG_CAP][RFB_SLEEP_REC_LEN];
static __xdata uint8_t  bt_buf[BT_CHUNK];

// Wire trigger codes RFB_TRIG_LOW/FALLING/BOTH -> EXF0 values.
static const __code uint8_t trig_val[3] = {EXTINT4_TRIG_LOW, EXTINT4_TRIG_FALLING, EXTINT4_TRIG_BOTH};
// Highest value per CONFIG key.
static const __code uint8_t cfg_max[RFB_SLEEP_CFG_N] = {1, RFB_TRIG_BOTH, RFB_TRIG_BOTH, 1, K530_RF_BEFORE_0B, K530_RF_AFTER_0C, 1, 1, 1};

static uint8_t trig_code(uint8_t v)
{
    for (uint8_t i = 0; i < sizeof(trig_val); i++) {
        if (trig_val[i] == v) {
            return i;
        }
    }
    return RFB_TRIG_LOW; // never written by the bridge
}

static void cfg_get(__xdata uint8_t *out)
{
    out[RFB_SLEEP_CFG_HFON]      = k530_sleep_cfg.usb_hfon;
    out[RFB_SLEEP_CFG_TRIG_USB]  = trig_code(k530_sleep_cfg.int4_trig_usb);
    out[RFB_SLEEP_CFG_TRIG_RF]   = trig_code(k530_sleep_cfg.int4_trig_rf);
    out[RFB_SLEEP_CFG_P70]       = k530_sleep_cfg.int4_p70;
    out[RFB_SLEEP_CFG_RF_BEFORE] = k530_sleep_cfg.rf_before;
    out[RFB_SLEEP_CFG_RF_AFTER]  = k530_sleep_cfg.rf_after;
    out[RFB_SLEEP_CFG_USB_PINS]  = k530_sleep_cfg.rf_usb_pins_low;
    out[RFB_SLEEP_CFG_K1A_PU]    = k530_sleep_cfg.k1a_pullup_off;
    out[RFB_SLEEP_CFG_BT]        = bt;
}

static void cfg_set(uint8_t key, uint8_t v)
{
    switch (key) {
        case RFB_SLEEP_CFG_HFON:
            k530_sleep_cfg.usb_hfon = v;
            break;
        case RFB_SLEEP_CFG_TRIG_USB:
            k530_sleep_cfg.int4_trig_usb = trig_val[v];
            break;
        case RFB_SLEEP_CFG_TRIG_RF:
            k530_sleep_cfg.int4_trig_rf = trig_val[v];
            break;
        case RFB_SLEEP_CFG_P70:
            k530_sleep_cfg.int4_p70 = v;
            break;
        case RFB_SLEEP_CFG_RF_BEFORE:
            k530_sleep_cfg.rf_before = v;
            break;
        case RFB_SLEEP_CFG_RF_AFTER:
            k530_sleep_cfg.rf_after = v;
            break;
        case RFB_SLEEP_CFG_USB_PINS:
            k530_sleep_cfg.rf_usb_pins_low = v;
            break;
        case RFB_SLEEP_CFG_K1A_PU:
            k530_sleep_cfg.k1a_pullup_off = v;
            break;
        default: // RFB_SLEEP_CFG_BT
            bt = v;
            break;
    }
}

// The CONFIG values packed (rfbridge_proto.h "cfg bits").
static uint16_t cfg_packed(void)
{
    static __xdata uint8_t c[RFB_SLEEP_CFG_N];

    cfg_get(c);
    return (uint16_t)(c[0] & 1) | (uint16_t)(c[1] & 3) << 1 | (uint16_t)(c[2] & 3) << 3 | (uint16_t)(c[3] & 1) << 5 | (uint16_t)(c[4] & 1) << 6 | (uint16_t)(c[5] & 3) << 7 | (uint16_t)(c[6] & 1) << 9 | (uint16_t)(c[7] & 1) << 10 | (uint16_t)(c[8] & 1) << 11;
}

static void put32(__xdata uint8_t *d, uint32_t v)
{
    d[0] = (uint8_t)v;
    d[1] = (uint8_t)(v >> 8);
    d[2] = (uint8_t)(v >> 16);
    d[3] = (uint8_t)(v >> 24);
}

void rfb_sleep_init(void)
{
    arm         = RFB_SLEEP_ARM_OFF;
    now_pending = false;
    bt          = 1;
    total       = 0;
    held        = 0;
    k           = 0;
    t_last_pass = 0;
    seen_count  = k530_sleep_state.count;
}

// One record for the sleep that just ended, then its BT copy on battery.
static void log_wake(uint32_t now)
{
    __xdata uint8_t *r   = ring[total & CAP_MASK];
    uint16_t         cfg = cfg_packed();

    r[REC_SEQ]     = total;
    r[REC_MODE]    = k530_sleep_state.mode;
    r[REC_WAKE]    = k530_sleep_state.wake;
    r[REC_PINS]    = k530_sleep_state.pins;
    r[REC_ROWS]    = k530_sleep_state.rows;
    r[REC_CFG]     = (uint8_t)cfg;
    r[REC_CFG + 1] = (uint8_t)(cfg >> 8);
    put32(r + REC_BEFORE, t_last_pass);
    put32(r + REC_AFTER, now);
    r[REC_SUSP] = usb_suspend_irqs;
    total++;
    if (held < RFB_SLEEP_LOG_CAP) {
        held++;
    }

    if (bt && !(P7 & CABLE_DETECT_P7_5)) { // P7 read as a byte (simulator models P7.5 so)
        for (uint8_t i = 0; i < BT_MSGS; i++) {
            for (uint8_t j = 0; j < BT_CHUNK; j++) {
                uint8_t at = i * BT_CHUNK + j;
                bt_buf[j]  = (at < RFB_SLEEP_REC_LEN) ? r[at] : 0;
            }
            rfb_tlog_send(RFB_SLEEP_BT_SEQ + (uint16_t)r[REC_SEQ] * 4 + i, bt_buf);
        }
    }
}

void rfb_sleep_poll(void)
{
    uint32_t now = rfb_time_now32();
    uint8_t  c   = k530_sleep_state.count;

    if (c != seen_count) {
        seen_count = c;
        // One RF sleep per NOW_RF. A sleep the bridge did not arm (allow
        // written by someone else) is logged, but allow and arm stay as they are.
        if (arm == RFB_SLEEP_ARM_RF && !now_pending && k530_sleep_state.mode == USER_SLEEP_RF) {
            k530_sleep_cfg.allow = 0;
            arm                  = RFB_SLEEP_ARM_OFF;
        }
        log_wake(now);
    }

    if (now_pending && (uint32_t)(now - delay_t0) >= delay_steps) {
        now_pending = false;
        __critical
        {
            rfb_leds_power((P7 & CABLE_DETECT_P7_5) != 0, 0); // LEDs dark before P7.6 drops
        }
        k530_sleep_cfg.allow = K530_SLEEP_FORCE_RF | K530_SLEEP_ALLOW_RF;
        sleep_request_now(); // sleep_task() of this main loop pass
    }

    if (arm == RFB_SLEEP_ARM_CNT) {
        uint8_t s = usb_suspend_irqs;
        if (s != last_susp) {
            last_susp = s;
            if (k < RFB_SLEEP_STAMPS) {
                stamps[k++] = (uint16_t)(now - count_t0);
            }
        }
    }

    t_last_pass = now;
}

static uint8_t state_out(__xdata uint8_t *out)
{
    put32(out + 5, rfb_time_now32());
    out[0] = arm;
    out[1] = k530_sleep_cfg.allow;
    out[2] = k530_sleep_state.count;
    out[3] = total;
    out[4] = usb_suspend_irqs;
    out[9] = k;
    for (uint8_t i = 0; i < k; i++) {
        out[10 + 2 * i] = (uint8_t)stamps[i];
        out[11 + 2 * i] = (uint8_t)(stamps[i] >> 8);
    }
    return 10 + 2 * k;
}

uint8_t rfb_sleep_op(const __xdata uint8_t *p, __xdata uint8_t *out, uint8_t *n)
{
    switch (p[0]) {
        case RFB_SLEEP_READ:
            break;
        case RFB_SLEEP_DISARM:
            k530_sleep_cfg.allow = 0;
            arm                  = RFB_SLEEP_ARM_OFF;
            now_pending          = false;
            break;
        case RFB_SLEEP_ARM_USB:
            now_pending          = false;
            k530_sleep_cfg.allow = K530_SLEEP_ALLOW_USB;
            arm                  = RFB_SLEEP_ARM_USBON;
            break;
        case RFB_SLEEP_NOW_RF: {
            uint16_t ms = (uint16_t)p[1] | ((uint16_t)p[2] << 8);
            if (ms > RFB_SLEEP_DELAY_MAX) {
                return RFB_ST_BAD_ARG;
            }
            if (rfb_tlog_active()) {
                return RFB_ST_BUSY; // a probe may hold P7.6 or the link
            }
            k530_sleep_cfg.allow = 0; // nothing sleeps before the countdown ends
            delay_steps          = (ms + RFB_TIME_STEP_MS - 1) / RFB_TIME_STEP_MS;
            delay_t0             = rfb_time_now32();
            now_pending          = true;
            arm                  = RFB_SLEEP_ARM_RF;
            break;
        }
        case RFB_SLEEP_COUNT:
            k530_sleep_cfg.allow = 0;
            now_pending          = false;
            usb_suspend_irqs     = 0; // one byte: the USB ISR's increment is never split
            last_susp            = 0;
            k                    = 0;
            count_t0             = rfb_time_now32();
            arm                  = RFB_SLEEP_ARM_CNT;
            break;
        case RFB_SLEEP_CONFIG:
            if (p[1] != RFB_SLEEP_CFG_READ) {
                if (p[1] >= RFB_SLEEP_CFG_N || p[2] > cfg_max[p[1]]) {
                    return RFB_ST_BAD_ARG;
                }
                cfg_set(p[1], p[2]);
            }
            cfg_get(out);
            *n = RFB_SLEEP_CFG_N;
            return RFB_ST_OK;
        case RFB_SLEEP_LOG: {
            uint8_t i = p[1];
            out[0]    = total;
            out[1]    = held;
            out[2]    = i;
            *n        = 3;
            if (i < held) {
                const __xdata uint8_t *r = ring[(uint8_t)(total - held + i) & CAP_MASK];
                for (uint8_t j = 0; j < RFB_SLEEP_REC_LEN; j++) {
                    out[3 + j] = r[j];
                }
                *n = RFB_SLEEP_LOG_LEN;
            }
            return RFB_ST_OK;
        }
        case RFB_SLEEP_CLEAR:
            held = 0;
            break;
        default:
            return RFB_ST_BAD_ARG;
    }
    *n = state_out(out);
    return RFB_ST_OK;
}

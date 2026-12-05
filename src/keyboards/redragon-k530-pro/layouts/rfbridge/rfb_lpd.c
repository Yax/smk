#include "rfb_lpd.h"
#include "kbdef.h"
#include "delay.h"

// SH68F90 datasheet 8.6: LPD debounce 30-60 us; after enabling wait 20 us,
// after a level switch 2 us. One wait per level covers all of these.
#define LPD_SETTLE_US 100

// Background sampler pacing. The bridge image has no timer tick, so the
// main loop paces it: while logging, every rfb_lpd_log_task() call waits
// LPD_PACE_US, and every LPD_PACE_STEPS-th call runs a sweep (~1.7 ms).
// The rest of a main loop pass is a few tens of us (no key scan, no LEDs),
// so the period is about 98 x (1.0 + 0.05) ms + 1.7 ms, ~100 ms (more while
// a host op runs, e.g. WATCH; the stats count samples, not time).
#define LPD_PACE_US    1000
#define LPD_PACE_STEPS 98

#define KI_ALL 0
#define KI_C0  1
#define KI_C1  2

static __xdata struct {
    bool     running;
    uint8_t  pace;
    uint16_t count, count_c0, count_c1, nonmono;
    uint16_t last_mask;
    uint8_t  last_k, last_cable;
    uint8_t  k_min[3], k_max[3];
} lg;

// Separate function: the simulator tests break here to force LPDF.
bool rfb_lpd_below(void)
{
    return (LPDCON & _LPDF) != 0;
}

uint16_t rfb_lpd_sweep(void)
{
    uint16_t mask = 0, bit = 1;

    ELPD   = 0;      // never enabled: LPD is polled
    LPDCON = _LPDEN; // enable; LPDMD 0, LPDIF cleared
    for (uint8_t n = 0; n < RFB_LPD_LEVELS; n++) {
        LPDSEL = n;
        delay_us(LPD_SETTLE_US);
        if (rfb_lpd_below()) {
            mask |= bit;
        }
        LPDCON = _LPDEN; // clear LPDIF (datasheet switch order; unused here)
        bit <<= 1;
    }
    LPDCON = 0; // off between sweeps, as stock
    LPDSEL = 0;
    return mask;
}

uint8_t rfb_lpd_k(uint16_t mask)
{
    uint8_t k = 0;
    while (k < RFB_LPD_LEVELS && !(mask & 1)) {
        mask >>= 1;
        k++;
    }
    return k;
}

static uint8_t cable_level(void)
{
    // P7 read as a byte, as kb.c (the simulator models P7.5 for byte reads only)
    return (P7 & CABLE_DETECT_P7_5) ? 1 : 0;
}

void rfb_lpd_read(__xdata uint8_t *out)
{
    uint16_t mask = rfb_lpd_sweep();
    out[0]        = (uint8_t)mask;
    out[1]        = (uint8_t)(mask >> 8);
    out[2]        = rfb_lpd_k(mask);
    out[3]        = cable_level();
}

static void count_up(__xdata uint16_t *c)
{
    if (*c != 0xFFFF) {
        (*c)++;
    }
}

static void k_note(uint8_t i, uint8_t k)
{
    if (k < lg.k_min[i]) {
        lg.k_min[i] = k;
    }
    if (k > lg.k_max[i]) {
        lg.k_max[i] = k;
    }
}

static void log_reset(void)
{
    lg.pace       = 0;
    lg.count      = 0;
    lg.count_c0   = 0;
    lg.count_c1   = 0;
    lg.nonmono    = 0;
    lg.last_mask  = 0;
    lg.last_k     = 0xFF;
    lg.last_cable = 0xFF;
    for (uint8_t i = 0; i < 3; i++) {
        lg.k_min[i] = 0xFF;
        lg.k_max[i] = 0;
    }
}

static void log_sample(void)
{
    uint16_t mask  = rfb_lpd_sweep();
    uint8_t  k     = rfb_lpd_k(mask);
    uint8_t  cable = cable_level();
    uint16_t expect = (k >= RFB_LPD_LEVELS) ? 0 : (uint16_t)(0xFFFFu << k);

    lg.last_mask  = mask;
    lg.last_k     = k;
    lg.last_cable = cable;
    count_up(&lg.count);
    k_note(KI_ALL, k);
    if (cable) {
        count_up(&lg.count_c1);
        k_note(KI_C1, k);
    } else {
        count_up(&lg.count_c0);
        k_note(KI_C0, k);
    }
    if (mask != expect) {
        count_up(&lg.nonmono);
    }
}

void rfb_lpd_init(void)
{
    lg.running = false;
    log_reset();
}

void rfb_lpd_log(uint8_t action, __xdata uint8_t *out)
{
    if (action == RFB_LPDLOG_START) {
        log_reset();
        lg.running = true;
    } else if (action == RFB_LPDLOG_STOP) {
        lg.running = false;
    }
    out[0]  = lg.running;
    out[1]  = (uint8_t)lg.count;
    out[2]  = (uint8_t)(lg.count >> 8);
    out[3]  = lg.k_min[KI_ALL];
    out[4]  = lg.k_max[KI_ALL];
    out[5]  = (uint8_t)lg.last_mask;
    out[6]  = (uint8_t)(lg.last_mask >> 8);
    out[7]  = lg.last_k;
    out[8]  = lg.last_cable;
    out[9]  = (uint8_t)lg.count_c0;
    out[10] = (uint8_t)(lg.count_c0 >> 8);
    out[11] = (uint8_t)lg.count_c1;
    out[12] = (uint8_t)(lg.count_c1 >> 8);
    out[13] = lg.k_min[KI_C0];
    out[14] = lg.k_max[KI_C0];
    out[15] = lg.k_min[KI_C1];
    out[16] = lg.k_max[KI_C1];
    out[17] = (uint8_t)lg.nonmono;
    out[18] = (uint8_t)(lg.nonmono >> 8);
}

void rfb_lpd_log_task(void)
{
    if (!lg.running) {
        return;
    }
    delay_us(LPD_PACE_US);
    if (++lg.pace < LPD_PACE_STEPS) {
        return;
    }
    lg.pace = 0;
    log_sample();
}

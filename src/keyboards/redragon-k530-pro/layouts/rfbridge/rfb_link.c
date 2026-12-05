#include "rfb_link.h"
#include "kbdef.h"
#include "gpio.h"
#include "delay.h"
#include "watchdog.h"

// Measured SCK timing (redragon re/scripts/cycles.py on rfb_xfer, one byte,
// sck_pad 0, 24 MHz; SH68F90 cycle counts, no interrupts):
// - opendrain: SCK high 2.25 us, low 3.1-3.2 us, bit 5.5 us (~183 kHz)
// - pushpull:  SCK high 2.25 us, low 2.9 us, bit 5.1 us (~195 kHz)
// - each sck_pad NOP step adds about 0.5 us per half bit (sck_pad 5: bit 9.7 us)
// For comparison, peripherals/bk3632 bb_spi_xfer_byte: high 1.0 us, low 1.5 us,
// bit 2.5 us (400 kHz).
//
// RF bridge link driver. Line handling (rfbridge_proto.h, CONFIG drive_mode):
// - opendrain: low = output, latch 0; high = input, pull-up on, latch 1 (the
//   peripherals/bk3632/bb_spi.c scheme).
// - pushpull: the line is an output with its latch set to the level (stock).
// Idle (rfb_link_init, CONFIG idle_mode):
// - pullup: inputs, pull-up on, latch 1
// - float: inputs, pull-up off, latch 1
// - drive_high: outputs, latch 1
// MISO P0.6 and ACK P4.2 are never outputs: only P0PCR.6 / P4PCR.2 change here.
// Latches are written with bit instructions (SETB/CLR), never with a
// read-modify-write of the whole port.

__xdata struct rfb_cfg rfb_cfg = {
    RFB_DRIVE_OPENDRAIN, RFB_IDLE_PULLUP,
    3,   // mot_cs_us
    100, // cs_first_us
    200, // query_read_us
    0,   // sck_pad
};

static void line_latch(uint8_t line, bool high)
{
    switch (line) {
        case RFB_LINE_MOT:
            RF_BB_SPI_MOT = high;
            break;
        case RFB_LINE_CS:
            RF_BB_SPI_CS = high;
            break;
        case RFB_LINE_SCK:
            RF_BB_SPI_SCK = high;
            break;
        case RFB_LINE_MOSI:
            RF_BB_SPI_MOSI = high;
            break;
    }
}

static void line_output(uint8_t line, bool out)
{
    switch (line) {
        case RFB_LINE_MOT:
            if (out) GPIO_OUTPUT(0, RF_BB_SPI_MOT_P0_5);
            else GPIO_INPUT(0, RF_BB_SPI_MOT_P0_5);
            break;
        case RFB_LINE_CS:
            if (out) GPIO_OUTPUT(7, RF_BB_SPI_CS_P7_4);
            else GPIO_INPUT(7, RF_BB_SPI_CS_P7_4);
            break;
        case RFB_LINE_SCK:
            if (out) GPIO_OUTPUT(4, RF_BB_SPI_SCK_P4_7);
            else GPIO_INPUT(4, RF_BB_SPI_SCK_P4_7);
            break;
        case RFB_LINE_MOSI:
            if (out) GPIO_OUTPUT(0, RF_BB_SPI_MOSI_P0_7);
            else GPIO_INPUT(0, RF_BB_SPI_MOSI_P0_7);
            break;
    }
}

static void line_pullup(uint8_t line, bool on)
{
    switch (line) {
        case RFB_LINE_MOT:
            if (on) GPIO_PULLUP_ON(0, RF_BB_SPI_MOT_P0_5);
            else GPIO_PULLUP_OFF(0, RF_BB_SPI_MOT_P0_5);
            break;
        case RFB_LINE_CS:
            if (on) GPIO_PULLUP_ON(7, RF_BB_SPI_CS_P7_4);
            else GPIO_PULLUP_OFF(7, RF_BB_SPI_CS_P7_4);
            break;
        case RFB_LINE_SCK:
            if (on) GPIO_PULLUP_ON(4, RF_BB_SPI_SCK_P4_7);
            else GPIO_PULLUP_OFF(4, RF_BB_SPI_SCK_P4_7);
            break;
        case RFB_LINE_MOSI:
            if (on) GPIO_PULLUP_ON(0, RF_BB_SPI_MOSI_P0_7);
            else GPIO_PULLUP_OFF(0, RF_BB_SPI_MOSI_P0_7);
            break;
    }
}

static void line_idle(uint8_t line)
{
    switch (rfb_cfg.idle_mode) {
        case RFB_IDLE_DRIVE_HIGH:
            line_latch(line, true);
            line_output(line, true);
            break;
        case RFB_IDLE_FLOAT:
            line_output(line, false);
            line_pullup(line, false);
            line_latch(line, true);
            break;
        default: // RFB_IDLE_PULLUP
            line_output(line, false);
            line_pullup(line, true);
            line_latch(line, true);
            break;
    }
}

void rfb_link_init(void)
{
    for (uint8_t line = RFB_LINE_MOT; line <= RFB_LINE_MOSI; line++) {
        line_idle(line);
    }
}

uint8_t rfb_pins(__xdata uint8_t *out8)
{
    // Byte reads: an output pin reads its latch, an input pin its level.
    uint8_t p0 = P0, p1 = P1, p4 = P4, p5 = P5, p7 = P7;
    uint8_t lvl = 0, lvl2 = 0;

    if (p0 & RF_BB_SPI_MOT_P0_5) lvl |= 0x01;
    if (p7 & RF_BB_SPI_CS_P7_4) lvl |= 0x02;
    if (p4 & RF_BB_SPI_SCK_P4_7) lvl |= 0x04;
    if (p0 & RF_BB_SPI_MOSI_P0_7) lvl |= 0x08;
    if (p0 & RF_BB_SPI_MISO_P0_6) lvl |= 0x10;
    if (p4 & RF_BB_SPI_ACK_P4_2) lvl |= 0x20;
    if (p7 & CABLE_DETECT_P7_5) lvl |= 0x40;
    if (p5 & _P5_5) lvl |= 0x80; // charge status

    if (p1 & _P1_0) lvl2 |= 0x01; // K1 mode switch a
    if (p5 & _P5_6) lvl2 |= 0x02; // K1 mode switch b
    if (P0PCR & RF_BB_SPI_MISO_P0_6) lvl2 |= 0x04;
    if (P4PCR & RF_BB_SPI_ACK_P4_2) lvl2 |= 0x08;

    out8[0] = lvl;
    out8[1] = lvl2;
    out8[2] = P0CR;
    out8[3] = P0PCR;
    out8[4] = P4CR;
    out8[5] = P4PCR;
    out8[6] = P7CR;
    out8[7] = P7PCR;
    return RFB_PINS_LEN;
}

void rfb_pullup(uint8_t line, bool on)
{
    if (line == RFB_PULL_MISO) {
        if (on) GPIO_PULLUP_ON(0, RF_BB_SPI_MISO_P0_6);
        else GPIO_PULLUP_OFF(0, RF_BB_SPI_MISO_P0_6);
    } else if (line == RFB_PULL_ACK) {
        if (on) GPIO_PULLUP_ON(4, RF_BB_SPI_ACK_P4_2);
        else GPIO_PULLUP_OFF(4, RF_BB_SPI_ACK_P4_2);
    }
}

void rfb_drive(uint8_t line, uint8_t level)
{
    if (rfb_cfg.drive_mode == RFB_DRIVE_PUSHPULL) {
        line_latch(line, level);
        line_output(line, true);
    } else if (!level) {
        line_latch(line, false);
        line_output(line, true);
        line_latch(line, false);
    } else {
        line_output(line, false);
        line_pullup(line, true);
        line_latch(line, true);
    }
}

uint8_t rfb_config_set(uint8_t key, uint16_t value)
{
    switch (key) {
        case RFB_CFG_DRIVE_MODE:
            if (value > RFB_DRIVE_PUSHPULL) return RFB_ST_BAD_ARG;
            rfb_cfg.drive_mode = (uint8_t)value;
            break;
        case RFB_CFG_IDLE_MODE:
            if (value > RFB_IDLE_DRIVE_HIGH) return RFB_ST_BAD_ARG;
            rfb_cfg.idle_mode = (uint8_t)value;
            break;
        case RFB_CFG_MOT_CS_US:
            if (value > RFB_CFG_US_MAX) return RFB_ST_BAD_ARG;
            rfb_cfg.mot_cs_us = value;
            break;
        case RFB_CFG_CS_FIRST_US:
            if (value > RFB_CFG_US_MAX) return RFB_ST_BAD_ARG;
            rfb_cfg.cs_first_us = value;
            break;
        case RFB_CFG_QUERY_READ_US:
            if (value > RFB_CFG_US_MAX) return RFB_ST_BAD_ARG;
            rfb_cfg.query_read_us = value;
            break;
        case RFB_CFG_SCK_PAD:
            if (value > 0xFF) return RFB_ST_BAD_ARG;
            rfb_cfg.sck_pad = (uint8_t)value;
            break;
        default:
            return RFB_ST_BAD_ARG;
    }
    return RFB_ST_OK;
}

void rfb_config_get(__xdata uint8_t *out9)
{
    out9[0] = rfb_cfg.drive_mode;
    out9[1] = rfb_cfg.idle_mode;
    out9[2] = (uint8_t)rfb_cfg.mot_cs_us;
    out9[3] = (uint8_t)(rfb_cfg.mot_cs_us >> 8);
    out9[4] = (uint8_t)rfb_cfg.cs_first_us;
    out9[5] = (uint8_t)(rfb_cfg.cs_first_us >> 8);
    out9[6] = (uint8_t)rfb_cfg.query_read_us;
    out9[7] = (uint8_t)(rfb_cfg.query_read_us >> 8);
    out9[8] = rfb_cfg.sck_pad;
}

// --- Transfers --------------------------------------------------------------
// Bit timing per byte, MSB first (as bb_spi_xfer_byte): SCK low, set MOSI,
// sck_pad NOPs, sample MISO, rfb_sck_release() (SCK high), sck_pad NOPs.
// Sequence: MOT low, mot_cs_us, CS low, cs_first_us, bytes, CS high, MOT high,
// then the four lines idle.

#define ACK_POLL_MAX 50 // as bb_spi_xfer: 50 polls, 3 us apart
#define ACK_POLL_US  3

__xdata uint8_t rfb_txbuf[RFB_BUF_SIZE], rfb_rxbuf[RFB_BUF_SIZE];

// The current op's drive mode (1 = pushpull) and SCK padding, in fast memory
// for the bit loop.
static __bit           xf_pushpull;
static __data uint8_t  xf_pad;

#define PAD()                       \
    do {                            \
        uint8_t _p = xf_pad;        \
        while (_p) {                \
            __asm nop __endasm;     \
            _p--;                   \
        }                           \
    } while (0)

void rfb_sck_release(void)
{
    if (!xf_pushpull) {
        GPIO_INPUT(4, RF_BB_SPI_SCK_P4_7); // released: the pull-up takes it high
    }
    RF_BB_SPI_SCK = 1;
}

static uint8_t xfer_byte(uint8_t data)
{
    uint8_t recv = 0;

    for (uint8_t i = 0; i < 8; i++) {
        recv = recv << 1;

        RF_BB_SPI_SCK = 0;
        if (!xf_pushpull) {
            GPIO_OUTPUT(4, RF_BB_SPI_SCK_P4_7);
            RF_BB_SPI_SCK = 0;
        }

        if (data & 0x80) {
            if (!xf_pushpull) {
                GPIO_INPUT(0, RF_BB_SPI_MOSI_P0_7); // released: pull-up high
            }
            RF_BB_SPI_MOSI = 1;
        } else {
            RF_BB_SPI_MOSI = 0;
            if (!xf_pushpull) {
                GPIO_OUTPUT(0, RF_BB_SPI_MOSI_P0_7);
                RF_BB_SPI_MOSI = 0;
            }
        }

        PAD();
        if (RF_BB_SPI_MISO) {
            recv |= 0x01;
        }
        rfb_sck_release();
        PAD();

        data = data << 1;
    }
    return recv;
}

static void bytes_loop(const __xdata uint8_t *src, uint8_t len)
{
    for (uint8_t i = 0; i < len; i++) {
        watchdog_kick();
        rfb_rxbuf[i] = xfer_byte(src[i]); // src may be rfb_rxbuf: read before write
    }
}

// src[0..len) out, MISO into rfb_rxbuf[0..len), with the RFB_XF_* flags.
__xdata bool rfb_link_noirq;

static void burst(const __xdata uint8_t *src, uint8_t len, uint8_t flags)
{
    xf_pushpull = rfb_cfg.drive_mode == RFB_DRIVE_PUSHPULL;
    xf_pad      = rfb_cfg.sck_pad;

    // SCK and MOSI high per drive mode (pull-ups on in opendrain). MOT and CS
    // are left alone unless asserted here: an XFER may continue a transfer.
    rfb_drive(RFB_LINE_SCK, 1);
    rfb_drive(RFB_LINE_MOSI, 1);
    if (flags & RFB_XF_MOT) {
        rfb_drive(RFB_LINE_MOT, 0);
        delay_us(rfb_cfg.mot_cs_us);
    }
    if (flags & RFB_XF_CS) {
        rfb_drive(RFB_LINE_CS, 0);
        delay_us(rfb_cfg.cs_first_us);
    }

    if ((flags & RFB_XF_NOIRQ) || rfb_link_noirq) {
        __critical
        {
            bytes_loop(src, len);
        }
    } else {
        bytes_loop(src, len);
    }

    if (flags & RFB_XF_RELEASE) {
        rfb_drive(RFB_LINE_CS, 1);
        rfb_drive(RFB_LINE_MOT, 1);
        rfb_link_init(); // all four lines idle per idle_mode
    }
}

uint8_t rfb_xfer(uint8_t len, uint8_t flags)
{
    uint8_t acks = RF_BB_SPI_ACK ? 0x01 : 0;

    burst(rfb_txbuf, len, flags);
    if (RF_BB_SPI_ACK) {
        acks |= 0x02;
    }
    return acks;
}

uint8_t rfb_frame(uint8_t n, __xdata uint8_t *out_info4)
{
    uint8_t len = n + 3;
    uint8_t sum = 0xAA + n;

    // Built in rfb_rxbuf and sent in place (each byte is read before its MISO
    // byte overwrites it).
    rfb_rxbuf[0] = 0xAA;
    rfb_rxbuf[1] = n;
    for (uint8_t i = 0; i < n; i++) {
        rfb_rxbuf[2 + i] = rfb_txbuf[i];
        sum += rfb_txbuf[i];
    }
    uint8_t chk        = 0x55 - sum;
    rfb_rxbuf[len - 1] = chk;

    bool ack_before = RF_BB_SPI_ACK;
    bool toggled    = false;

    burst(rfb_rxbuf, len, RFB_XF_MOT | RFB_XF_CS | RFB_XF_RELEASE);
    for (uint8_t tries = 0; tries < ACK_POLL_MAX; tries++) {
        if (RF_BB_SPI_ACK != ack_before) {
            toggled = true;
            break;
        }
        delay_us(ACK_POLL_US);
    }

    out_info4[0] = toggled;
    out_info4[1] = ack_before;
    out_info4[2] = len;
    out_info4[3] = chk;
    return len;
}

void rfb_recv(uint8_t count)
{
    for (uint8_t i = 0; i < count; i++) {
        rfb_rxbuf[i] = 0xFF;
    }
    burst(rfb_rxbuf, count, RFB_XF_MOT | RFB_XF_CS | RFB_XF_RELEASE | RFB_XF_NOIRQ);
}

// --- WATCH ------------------------------------------------------------------
// A counted loop, not a timer: each step is delay_us(WATCH_STEP_DELAY_US), the
// WATCH_STEP_PAD NOPs and the sample itself; 100 steps make 1 ms.
// Measured (redragon re/scripts/cycles.py on op_watch, 1 vs 10 ms, 24 MHz,
// no interrupts): an idle step is 239.7 cycles = 9.99 us. A step that sees an
// edge takes about 5.5 us more while events are still listed (2.8 us after
// the 6th), so time runs a little behind t on busy lines.
// Interrupts stay on (USB, the LED/key multiplex), so a step runs long by an
// ISR's time: the time stamps and the total duration are approximate.
// t = the sample index (sample 0 = first_lvls), in 10 us units; it stops at
// 0xFFFF (655.35 ms), and so do the edge counters. The watchdog is kicked
// once per 100 samples (1 ms).

#define WATCH_SAMPLES_PER_MS 100
#define WATCH_STEP_DELAY_US  4 // 10 us step minus the measured loop cost
// The last 10 cycles of the step (delay_us counts whole microseconds). Retune
// both with cycles.py after any change to the loop.
#define WATCH_STEP_PAD() \
    do {                 \
        NOP();           \
        NOP();           \
        NOP();           \
        NOP();           \
        NOP();           \
        NOP();           \
        NOP();           \
        NOP();           \
        NOP();           \
        NOP();           \
    } while (0)

uint8_t rfb_watch_sample(void)
{
    uint8_t lvls = 0;
    if (RF_BB_SPI_MISO) lvls |= RFB_WATCH_MISO;
    if (RF_BB_SPI_ACK) lvls |= RFB_WATCH_ACK;
    if (RF_BB_SPI_MOT) lvls |= RFB_WATCH_MOT;
    return lvls;
}

// Loop state in fast direct memory: --stack-auto locals cost several
// instructions per access, too slow for a 10 us step.
static __data uint16_t         w_t, w_edges0, w_edges1, w_edges2;
static __data uint8_t          w_prev, w_mask, w_k, w_s;
static __xdata uint8_t *__data w_ev; // next event slot in the WATCH data

// One edge on `pin`: count it (stops at 0xFFFF) and list the first
// RFB_WATCH_K_MAX.
#define WATCH_EDGE(pin, count)             \
    do {                                   \
        if (++(count) == 0) {              \
            (count) = 0xFFFF;              \
        }                                  \
        if (w_k < RFB_WATCH_K_MAX) {       \
            w_ev[0] = (pin);               \
            w_ev[1] = (uint8_t)w_t;        \
            w_ev[2] = (uint8_t)(w_t >> 8); \
            w_ev += 3;                     \
            w_k++;                         \
        }                                  \
    } while (0)

// The slow path: a sample saw edges (diff = changed bits), in pin order.
static void watch_edges(uint8_t diff)
{
    w_prev ^= diff;
    if (diff & RFB_WATCH_MISO) {
        WATCH_EDGE(0, w_edges0);
    }
    if (diff & RFB_WATCH_ACK) {
        WATCH_EDGE(1, w_edges1);
    }
    if (diff & RFB_WATCH_MOT) {
        WATCH_EDGE(2, w_edges2);
    }
}

// WATCH_SAMPLES_PER_MS samples, one per step.
static void watch_ms(void)
{
    uint8_t diff;

    w_s = WATCH_SAMPLES_PER_MS;
    do {
        delay_us(WATCH_STEP_DELAY_US);
        WATCH_STEP_PAD();
        if (++w_t == 0) {
            w_t = 0xFFFF; // stays at 0xFFFF
        }
        diff = (rfb_watch_sample() & w_mask) ^ w_prev;
        if (diff) {
            watch_edges(diff);
        }
    } while (--w_s);
}

void rfb_watch(uint16_t ms, uint8_t mask, __xdata uint8_t *out28, uint8_t *n)
{
    w_edges0 = w_edges1 = w_edges2 = 0;
    w_t                            = 0;
    w_k                            = 0;
    w_mask                         = mask;
    w_ev                           = out28 + 8;
    w_prev                         = rfb_watch_sample() & mask;
    out28[0]                       = w_prev;

    for (; ms; ms--) {
        watchdog_kick();
        watch_ms();
    }

    out28[1] = (uint8_t)w_edges0;
    out28[2] = (uint8_t)(w_edges0 >> 8);
    out28[3] = (uint8_t)w_edges1;
    out28[4] = (uint8_t)(w_edges1 >> 8);
    out28[5] = (uint8_t)w_edges2;
    out28[6] = (uint8_t)(w_edges2 >> 8);
    out28[7] = w_k;
    *n       = 8 + 3 * w_k;
}

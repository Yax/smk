#include "k656_link.h"
#include "kbdef.h"
#include "gpio.h"
#include "delay.h"
#include "watchdog.h"

// Modelled on rfb_link.c of the `rfbridge` image (branch k656-bench), which
// was checked on the board with this module:
// - MOT, CS, SCK, MOSI: low = latch 0, then output; release = input, then
//   latch 1. Idle = all four released (user_init.c leaves them so). Only the
//   status read drives MOT, SCK and CS high, for a few us, as stock.
// - MISO and ACK: inputs without pull-up, always.
// - Every wait is at least the stock time (5a). The tick interrupt (LEDs and
//   keys, k656_tick.c) and the USB interrupt stay on, as in
//   stock, which masks nothing here: they only stretch a wait or a clock phase.
//
// Every pin access names its own pin: the other bits of P0, P4 and P7 are key
// columns, cable detect, boost and USB.

#define MOT_LOW()                           \
    do {                                    \
        RF_BB_SPI_MOT = 0;                  \
        GPIO_OUTPUT(0, RF_BB_SPI_MOT_P0_2); \
    } while (0)
#define MOT_RELEASE()                      \
    do {                                   \
        GPIO_INPUT(0, RF_BB_SPI_MOT_P0_2); \
        RF_BB_SPI_MOT = 1;                 \
    } while (0)
#define CS_LOW()                           \
    do {                                   \
        RF_BB_SPI_CS = 0;                  \
        GPIO_OUTPUT(7, RF_BB_SPI_CS_P7_5); \
    } while (0)
#define CS_RELEASE()                      \
    do {                                  \
        GPIO_INPUT(7, RF_BB_SPI_CS_P7_5); \
        RF_BB_SPI_CS = 1;                 \
    } while (0)
#define SCK_LOW()                           \
    do {                                    \
        RF_BB_SPI_SCK = 0;                  \
        GPIO_OUTPUT(4, RF_BB_SPI_SCK_P4_7); \
    } while (0)
#define SCK_RELEASE()                      \
    do {                                   \
        GPIO_INPUT(4, RF_BB_SPI_SCK_P4_7); \
        RF_BB_SPI_SCK = 1;                 \
    } while (0)
#define MOSI_LOW()                           \
    do {                                     \
        RF_BB_SPI_MOSI = 0;                  \
        GPIO_OUTPUT(0, RF_BB_SPI_MOSI_P0_4); \
    } while (0)
#define MOSI_RELEASE()                      \
    do {                                    \
        GPIO_INPUT(0, RF_BB_SPI_MOSI_P0_4); \
        RF_BB_SPI_MOSI = 1;                 \
    } while (0)

// Stock waits 50 polls, 9.125 us apart: 447 us. Here over 500 us.
#define ACK_POLLS   50
#define ACK_POLL_US 9

__xdata uint8_t k656_link_buf[BK3632_FRAME_MAX];

// MSB first; SCK low and high each a delay_us(1) plus the code, MOSI set while
// SCK is low, released at the end of each byte (stock 5a.2).
static void k656_link_tx_byte(uint8_t data)
{
    for (uint8_t i = 0; i < 8; i++) {
        SCK_LOW();
        if (data & 0x80) {
            MOSI_RELEASE();
        } else {
            MOSI_LOW();
        }
        delay_us(1);
        SCK_RELEASE();
        delay_us(1);
        data = data << 1;
    }
    MOSI_RELEASE();
    delay_us(2); // gap between bytes
}

// MISO read while SCK is low; MOSI stays released (stock 5a.3).
static uint8_t rx_byte(void)
{
    uint8_t recv = 0;

    for (uint8_t i = 0; i < 8; i++) {
        SCK_LOW();
        delay_us(1);
        recv = recv << 1;
        if (RF_BB_SPI_MISO) {
            recv |= 0x01;
        }
        SCK_RELEASE();
        delay_us(1);
    }
    delay_us(2); // gap between bytes
    return recv;
}

bool k656_link_frame(uint8_t cmd, uint8_t n)
{
    const uint8_t body  = n + 1; // cmd and data
    bool          acked = false;

    k656_link_buf[BK3632_FRAME_BODY] = cmd;
    bk3632_frame_finish(k656_link_buf, body);

    MOT_LOW();
    const uint8_t ref = RF_BB_SPI_ACK; // the ACK reference, just after MOT low
    delay_us(6 + 2 * (uint16_t)body);  // stock: 7.1 us (body = 1) to 46.8 us (body = 29)
    CS_LOW();
    delay_us(3); // stock: 2.1 us to the first SCK fall
    for (uint8_t i = 0; i < body + BK3632_FRAME_EXTRA; i++) {
        watchdog_kick();
        k656_link_tx_byte(k656_link_buf[i]);
    }
    // Stock order: SCK (released after the last bit), CS, MOT, MOSI.
    CS_RELEASE();
    MOT_RELEASE();
    MOSI_RELEASE();

    // ACK: any level other than the reference.
    for (uint8_t i = 0; i < ACK_POLLS; i++) {
        if (RF_BB_SPI_ACK != ref) {
            acked = true;
            break;
        }
        delay_us(ACK_POLL_US);
    }
    return acked;
}

bool k656_link_short(uint8_t cmd, uint8_t d0, uint8_t d1)
{
    k656_link_data[0] = d0;
    k656_link_data[1] = d1;
    return k656_link_frame(cmd, 2);
}

void k656_link_status(__xdata uint8_t *out)
{
    // MOT, SCK, CS driven high (latch 1, output) for 7 us: the only place
    // where the MCU drives a radio line high, as stock.
    RF_BB_SPI_MOT = 1;
    RF_BB_SPI_SCK = 1;
    RF_BB_SPI_CS  = 1;
    GPIO_OUTPUT(0, RF_BB_SPI_MOT_P0_2);
    GPIO_OUTPUT(4, RF_BB_SPI_SCK_P4_7);
    GPIO_OUTPUT(7, RF_BB_SPI_CS_P7_5);
    delay_us(7);
    RF_BB_SPI_MOT = 0;
    delay_us(1); // stock: 0.4 us
    RF_BB_SPI_CS = 0;
    delay_us(8); // stock: 7.7 us to the first SCK fall
    for (uint8_t i = 0; i < 4; i++) {
        out[i] = rx_byte();
    }
    CS_RELEASE();
    MOT_RELEASE();
}

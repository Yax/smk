#include "k656_link.h"
#include "kbdef.h"
#include "gpio.h"
#include "delay.h"
#include "tick.h"
#include "indicators.h"
#include "watchdog.h"

// Modelled on rfb_link.c of the `rfbridge` image (branch k656-bench), which
// was checked on the board with this module:
// - MOT, CS, SCK, MOSI: low = latch 0, then output; release = input, then
//   latch 1. Idle = all four released (user_init.c leaves them so). Only the
//   status read drives MOT, SCK and CS high, for a few us, as stock.
// - MISO and ACK: inputs without pull-up, always.
// - Every wait is at least the stock time (5a). The key scan interrupt
//   (timer 2, about 0.7 ms) is held off for one exchange, so no gap grows
//   beyond what the bench used; the USB interrupt stays on. The LEDs are off
//   while the tick is held off (layouts/default/indicators.c).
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

__xdata uint8_t k656_link_body[K656_LINK_BODY_MAX];

static __xdata uint8_t frame[K656_LINK_BODY_MAX + 3];

// MSB first; SCK low and high each a delay_us(1) plus the code, MOSI set while
// SCK is low, released at the end of each byte (stock 5a.2).
static void tx_byte(uint8_t data)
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

bool k656_link_frame(uint8_t n)
{
    uint8_t sum = 0xAA + n;
    bool    acked = false;

    frame[0] = 0xAA;
    frame[1] = n;
    for (uint8_t i = 0; i < n; i++) {
        frame[2 + i] = k656_link_body[i];
        sum += k656_link_body[i];
    }
    frame[2 + n] = 0x55 - sum;

    tick_pause();
    indicators_pwm_disable(); // the tick is off: no column may stay lit
    MOT_LOW();
    const uint8_t ref = RF_BB_SPI_ACK; // the ACK reference, just after MOT low
    delay_us(6 + 2 * (uint16_t)n);     // stock: 7.1 us (n = 1) to 46.8 us (n = 29)
    CS_LOW();
    delay_us(3); // stock: 2.1 us to the first SCK fall
    for (uint8_t i = 0; i < n + 3; i++) {
        watchdog_kick();
        tx_byte(frame[i]);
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
    tick_resume();
    return acked;
}

void k656_link_status(__xdata uint8_t *out)
{
    tick_pause();
    indicators_pwm_disable(); // the tick is off: no column may stay lit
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
    tick_resume();
}

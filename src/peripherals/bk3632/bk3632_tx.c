#include "bk3632_tx.h"
#include "kbdef.h"
#include "gpio.h"
#include "delay.h"
#include "user_matrix.h"

#define _nop_() __asm nop __endasm

#define MAGIC_BYTE 0xaa

// CS low -> first bit.
#ifndef BK3632_TX_CS_SETUP_US
#    define BK3632_TX_CS_SETUP_US 53
#endif

// Padding per half bit (loop passes). At 24 MHz: SCK low 2.75 us (MOSI set
// 0.46 us after the falling edge), high 2.58 us, bit 5.33 us (~188 kHz).
// Retune after any change to the loop.
#define PAD_LOW()        _pad(BK3632_PAD_LOW)
#define PAD_HIGH()       _pad(BK3632_PAD_HIGH)
#define BK3632_PAD_LOW   4
#define BK3632_PAD_HIGH  3
#define _pad(n)           \
    do {                  \
        uint8_t _n = (n); \
        while (_n) {      \
            _nop_();      \
            _n--;         \
        }                 \
    } while (0)

static uint8_t tx_buf[32];

// One byte, MSB first: SCK low, MOSI = bit, SCK high (the BK3632 latches on
// the rising edge). Not static, not inline: the simulator tests break here and
// read the byte from the argument.
void bk3632_tx_byte(uint8_t data)
{
    for (uint8_t i = 0; i < 8; i++) {
        RF_BB_SPI_SCK  = 0;
        RF_BB_SPI_MOSI = (data & 0x80) ? 1 : 0;
        PAD_LOW();
        RF_BB_SPI_SCK = 1;
        PAD_HIGH();
        data = data << 1;
    }
}

void bk3632_tx_send(uint8_t *data, uint8_t len)
{
    // Latch before direction: no line ever drives a stale level.
    RF_BB_SPI_SCK  = 1;
    RF_BB_SPI_MOSI = 1;
    GPIO_OUTPUT(4, RF_BB_SPI_SCK_P4_7);
    GPIO_OUTPUT(0, RF_BB_SPI_MOSI_P0_7);

    RF_BB_SPI_MOT = 0;
    GPIO_OUTPUT(0, RF_BB_SPI_MOT_P0_5);
    delay_us(3); // wakeup
    RF_BB_SPI_CS = 0;
    GPIO_OUTPUT(7, RF_BB_SPI_CS_P7_4);
    delay_us(BK3632_TX_CS_SETUP_US);

    // The whole frame with interrupts off (32 bytes: ~1.4 ms): the BK3632 loses
    // a frame with a long pause between two bytes. The LED sinks go off first,
    // so that a LED subframe is not lit for the length of the frame.
    __critical
    {
        user_matrix_sinks_off();
        for (uint8_t i = 0; i < len; i++) {
            bk3632_tx_byte(data[i]);
        }
    }

    RF_BB_SPI_CS  = 1;
    RF_BB_SPI_MOT = 1;

    // Idle: inputs, pull-up on, latch 1.
    GPIO_PULLUP_ON(0, RF_BB_SPI_MOT_P0_5 | RF_BB_SPI_MOSI_P0_7);
    GPIO_PULLUP_ON(4, RF_BB_SPI_SCK_P4_7);
    GPIO_PULLUP_ON(7, RF_BB_SPI_CS_P7_4);
    GPIO_INPUT(7, RF_BB_SPI_CS_P7_4);
    GPIO_INPUT(0, RF_BB_SPI_MOT_P0_5 | RF_BB_SPI_MOSI_P0_7);
    GPIO_INPUT(4, RF_BB_SPI_SCK_P4_7);
}

void bk3632_tx_frame(uint8_t cmd, const uint8_t *payload, uint8_t n)
{
    const uint8_t len = n + 4; // AA, len, cmd, payload, checksum
    uint8_t       sum = 0;

    tx_buf[0] = MAGIC_BYTE;
    tx_buf[1] = n + 1;
    tx_buf[2] = cmd;
    for (uint8_t i = 0; i < n; i++) {
        tx_buf[3 + i] = payload[i];
    }
    for (uint8_t i = 0; i < len - 1; i++) {
        sum += tx_buf[i];
    }
    tx_buf[len - 1] = 0x55 - sum;

    bk3632_tx_send(tx_buf, len);
}

static void tx_short(uint8_t cmd, uint8_t p0, uint8_t p1)
{
    uint8_t payload[2];

    payload[0] = p0;
    payload[1] = p1;
    bk3632_tx_frame(cmd, payload, 2);
}

void bk3632_tx_usb_mode(void)
{
    tx_short(0x06, 0x01, 0x00);
}

void bk3632_tx_host_leds(uint8_t leds)
{
    tx_short(0x07, leds & 0x07, 0x00);
}

void bk3632_tx_wake(void)
{
    tx_short(0x0B, 0x00, 0x00);
}

void bk3632_tx_wake_nudge(void)
{
    tx_short(0x0C, 0x00, 0x00);
}

void bk3632_tx_mot_hold_low(void)
{
    RF_BB_SPI_MOT = 0;
    GPIO_OUTPUT(0, RF_BB_SPI_MOT_P0_5);
}

#include "k530_link.h"
#include "kbdef.h"
#include "gpio.h"
#include "delay.h"
#include "user_matrix.h"

#define _nop_() __asm nop __endasm

// CS low -> first bit.
#define CS_SETUP_US 53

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

__xdata uint8_t k530_link_buf[BK3632_FRAME_MAX];

// One byte, MSB first: SCK low, MOSI = bit, SCK high (the BK3632 latches on
// the rising edge).
static void k530_link_tx_byte(uint8_t data)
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

// Sends len bytes with the full MOT/CS sequence.
static void k530_link_send(uint8_t *data, uint8_t len)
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
    delay_us(CS_SETUP_US);

    // The whole frame with interrupts off (32 bytes: ~1.4 ms): the BK3632 loses
    // a frame with a long pause between two bytes. The LED sinks go off first,
    // so that a LED subframe is not lit for the length of the frame.
    __critical
    {
        user_matrix_sinks_off();
        for (uint8_t i = 0; i < len; i++) {
            k530_link_tx_byte(data[i]);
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

void k530_link_frame(uint8_t cmd, uint8_t n)
{
    k530_link_buf[BK3632_FRAME_BODY] = cmd;
    bk3632_frame_finish(k530_link_buf, n + 1);
    k530_link_send(k530_link_buf, n + 1 + BK3632_FRAME_EXTRA);
}

void k530_link_short(uint8_t cmd, uint8_t d0, uint8_t d1)
{
    k530_link_data[0] = d0;
    k530_link_data[1] = d1;
    k530_link_frame(cmd, 2);
}

void k530_link_usb_mode(void)
{
    k530_link_short(BK3632_CMD_USB_MODE, 0x01, 0x00);
}

void k530_link_host_leds(uint8_t leds)
{
    k530_link_short(BK3632_CMD_HOST_LEDS, leds & 0x07, 0x00);
}

void k530_link_mot_hold_low(void)
{
    RF_BB_SPI_MOT = 0;
    GPIO_OUTPUT(0, RF_BB_SPI_MOT_P0_5);
}

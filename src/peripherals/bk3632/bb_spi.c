#include "bb_spi.h"
#include "kbdef.h"
#include "gpio.h"
#include "delay.h"

#define _nop_() __asm nop __endasm

uint8_t bb_spi_xfer_byte(uint8_t data);

#define RF_BB_SPI_ACK_POLL_MAX 50
#define RF_BB_SPI_ACK_POLL_US  3

#define MOT_DRIVE_LOW()                     \
    do {                                    \
        RF_BB_SPI_MOT = 0;                  \
        GPIO_OUTPUT(0, RF_BB_SPI_MOT_P0_5); \
        RF_BB_SPI_MOT = 0;                  \
    } while (0)
#define MOT_RELEASE_HIGH()                 \
    do {                                   \
        GPIO_INPUT(0, RF_BB_SPI_MOT_P0_5); \
        RF_BB_SPI_MOT = 1;                 \
    } while (0)
#define CS_DRIVE_LOW()                     \
    do {                                   \
        RF_BB_SPI_CS = 0;                  \
        GPIO_OUTPUT(7, RF_BB_SPI_CS_P7_4); \
        RF_BB_SPI_CS = 0;                  \
    } while (0)
#define CS_RELEASE_HIGH()                 \
    do {                                  \
        GPIO_INPUT(7, RF_BB_SPI_CS_P7_4); \
        RF_BB_SPI_CS = 1;                 \
    } while (0)

static void bb_spi_burst(uint8_t *data, int len, bool lock)
{
    MOT_DRIVE_LOW();
    delay_us(3); // wakeup
    CS_DRIVE_LOW();
    if (lock) {
        __critical
        {
            for (int i = 0; i < len; i++) {
                data[i] = bb_spi_xfer_byte(data[i]);
            }
        }
    } else {
        for (int i = 0; i < len; i++) {
            data[i] = bb_spi_xfer_byte(data[i]);
        }
    }
    CS_RELEASE_HIGH();
    // Release MOSI to input (pull-up high) after the last bit.
    GPIO_INPUT(0, RF_BB_SPI_MOSI_P0_7);
    RF_BB_SPI_MOSI = 1;
    MOT_RELEASE_HIGH();
}

#ifdef RF_BB_SPI_PUSHPULL
// Transmit-only frames in push-pull drive (boards that define
// RF_BB_SPI_PUSHPULL in kbdef.h). The sequence and timing are the ones proven
// on the Redragon K530 Pro with the rfbridge image (redragon re/NOTES.md,
// "Hardware results with the rfbridge image"): SCK and MOSI driven high, MOT
// low, 3 us, CS low, RF_BB_SPI_CS_SETUP_US, the bytes MSB first, CS high, MOT
// high, then MOT/CS/SCK/MOSI back to inputs with pull-up and latch 1 (the
// board's idle state). MISO and ACK are never read.

#    ifndef RF_BB_SPI_CS_SETUP_US
#        define RF_BB_SPI_CS_SETUP_US 53 // the SDK's Send_Module_Data value
#    endif

// Padding per half bit (loop passes). Measured with redragon
// re/scripts/cycles.py on bb_spi_tx_byte of the K530 release image, 24 MHz:
// SCK low 2.75 us (MOSI set 0.46 us after the falling edge), high 2.58 us,
// bit 5.33 us (~188 kHz); the bridge's proven push-pull bit was 2.9 / 2.25 /
// 5.1 us. Retune after any change to the loop.
#    define PAD_LOW()       _pad(BB_SPI_PAD_LOW)
#    define PAD_HIGH()      _pad(BB_SPI_PAD_HIGH)
#    define BB_SPI_PAD_LOW  4
#    define BB_SPI_PAD_HIGH 3
#    define _pad(n)           \
        do {                  \
            uint8_t _n = (n); \
            while (_n) {      \
                _nop_();      \
                _n--;         \
            }                 \
        } while (0)

// One byte, MSB first: SCK low, MOSI = bit, SCK high (the BK3632 latches on
// the rising edge). Not static, not inline: the simulator tests break here and
// read the byte from the argument.
void bb_spi_tx_byte(uint8_t data)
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

void bb_spi_send(uint8_t *data, uint8_t len)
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
    delay_us(RF_BB_SPI_CS_SETUP_US);

    // Interrupts off per byte (~44 us), so the timer interrupt cannot stretch
    // a bit, only the gap between two bytes (stock sends with interrupts on).
    // Off for a whole 32-byte key frame (~1.4 ms) held one LED subframe lit
    // too long: a visible colour blink at each keystroke (K530 Pro, 2.4G).
    for (uint8_t i = 0; i < len; i++) {
        __critical
        {
            bb_spi_tx_byte(data[i]);
        }
    }

    RF_BB_SPI_CS  = 1;
    RF_BB_SPI_MOT = 1;

    // Idle: inputs, pull-up on, latch 1 (as user_gpio_init leaves them).
    GPIO_PULLUP_ON(0, RF_BB_SPI_MOT_P0_5 | RF_BB_SPI_MOSI_P0_7);
    GPIO_PULLUP_ON(4, RF_BB_SPI_SCK_P4_7);
    GPIO_PULLUP_ON(7, RF_BB_SPI_CS_P7_4);
    GPIO_INPUT(7, RF_BB_SPI_CS_P7_4);
    GPIO_INPUT(0, RF_BB_SPI_MOT_P0_5 | RF_BB_SPI_MOSI_P0_7);
    GPIO_INPUT(4, RF_BB_SPI_SCK_P4_7);
}
#else
// Open-drain boards (nuphy-air60): the same burst as bb_spi_xfer, without the
// ACK poll.
void bb_spi_send(uint8_t *data, uint8_t len)
{
    bb_spi_burst(data, len, false);
}
#endif

void bb_spi_mot_hold_low(void)
{
    RF_BB_SPI_MOT = 0;
    GPIO_OUTPUT(0, RF_BB_SPI_MOT_P0_5);
}

bool bb_spi_xfer(uint8_t *data, int len)
{
    bool ack_initial = RF_BB_SPI_ACK;

    bb_spi_burst(data, len, false);

    for (uint8_t tries = 0; tries < RF_BB_SPI_ACK_POLL_MAX; tries++) {
        if (RF_BB_SPI_ACK != ack_initial) {
            return true;
        }
        delay_us(RF_BB_SPI_ACK_POLL_US);
    }

    return false;
}

void bb_spi_recv(uint8_t *data, int len)
{
    bb_spi_burst(data, len, true); // no ACK poll on the RX path
}

uint8_t bb_spi_xfer_byte(uint8_t data)
{
    uint8_t recv = 0;

    // Per-bit open-drain bit-bang: SCK low, set MOSI, sample MISO, release SCK
    // high. MISO is sampled while SCK is LOW - the slave latches it on the SCK
    // falling edge, so the master must read before releasing SCK high again.
    for (uint8_t i = 0; i < 8; i++) {
        recv = recv << 1;

        RF_BB_SPI_SCK = 0;
        GPIO_OUTPUT(4, RF_BB_SPI_SCK_P4_7);
        RF_BB_SPI_SCK = 0;

        if (data & (1 << 7)) {
            GPIO_INPUT(0, RF_BB_SPI_MOSI_P0_7); // MOSI -> input, pull-up to high
            RF_BB_SPI_MOSI = 1;
        } else {
            RF_BB_SPI_MOSI = 0;
            GPIO_OUTPUT(0, RF_BB_SPI_MOSI_P0_7); // MOSI -> output, drives low
            RF_BB_SPI_MOSI = 0;
        }

        if (RF_BB_SPI_MISO) {
            recv |= 0x01;
        }

        GPIO_INPUT(4, RF_BB_SPI_SCK_P4_7);
        RF_BB_SPI_SCK = 1;

        data = data << 1;
    }

    return recv;
}

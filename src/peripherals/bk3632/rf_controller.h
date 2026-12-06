#pragma once

#include "report.h"
#include "keyboard.h"

#include "utils/8051_inc_error_hide.h"

typedef enum {
    RF_MODE_2_4G = 0x00,
    RF_MODE_BT1  = 0x01,
    RF_MODE_BT2  = 0x02,
    RF_MODE_BT3  = 0x03
} rf_mode_t;

void rf_init();

void rf_send_report(__xdata report_keyboard_t *report);
void rf_send_nkro(__xdata report_nkro_t *report);
void rf_send_extra(__xdata report_extra_t *report);
void rf_send_pending_flush(void);
void rf_blanking_tick(void);
void rf_kbd_lazy_state_init(void);

bool rf_update_keyboard_state(keyboard_state_t *keyboard);
void rf_link_supervisor(keyboard_state_t *keyboard);
void rf_set_link(rf_mode_t link);
void rf_set_link_pairing(rf_mode_t link, __xdata keyboard_state_t *keyboard);
void rf_reassert_link(rf_mode_t link);
void rf_apply_usb_mode(void);

// Transmit-only frames (bb_spi_send: sent once, no ACK or MISO wait).
// cmd 0x06 [1, 0]: USB mode, as the stock K530 firmware sends on USB entry.
void rf_send_usb_mode(void);
// cmd 0x07 [leds & 7, 0]: host lock LEDs (bit 0 Num, 1 Caps, 2 Scroll); the
// BK3632 drives the CAP LED (verified on the K530 Pro).
void rf_send_host_leds(uint8_t leds);
// Any frame AA, n + 1, cmd, payload[0..n-1], checksum (n <= 28), sent once.
void rf_send_tx(uint8_t cmd, const uint8_t *payload, uint8_t n);
// cmd 0x0B [0, 0] and cmd 0x0C [0, 0] through bb_spi_send (transmit-only,
// push-pull on the K530). rf_wake() / rf_wake_nudge() send the same frames
// open-drain with the ACK wait (NuPhy).
void rf_send_wake(void);
void rf_send_wake_nudge(void);
void rf_factory_reset_bonds(void);

void rf_set_mac_mode_compat(bool is_mac);
void rf_byte9_set_disable(bool on);

void rf_sleep(uint8_t param);
void rf_wake(void);
void rf_wake_nudge(void);

#pragma once

// Wireless of the `default` image (wireless.c, K656_WIRELESS): the mode
// switch picks USB (middle), 2.4G (left) or Bluetooth slot 1 (right). The
// sequences follow the stock firmware (re/k656/NOTES.md 5a.5-5a.9).

#include "report.h"
#include <stdbool.h>
#include <stdint.h>

// Modes (stock conn_mode): where reports go.
#define K656_MODE_USB 0
#define K656_MODE_24G 1
#define K656_MODE_BT  2

// True while reports go to the radio instead of USB.
bool k656_wireless_active(void);
void k656_wireless_send_report(__xdata report_keyboard_t *report);
void k656_wireless_send_nkro(__xdata report_nkro_t *report);
void k656_wireless_send_extra(__xdata report_extra_t *report);
// True while a key frame waits for its ACK (always false in USB).
bool k656_wireless_keys_pending(void);

// Link keys: Fn + 1 (K656_MODE_BT), Fn + 4 (K656_MODE_24G), Fn + `
// (K656_MODE_USB). Tapped: use that mode until the switch moves. Fn + 1 /
// Fn + 4 held 3 s: that mode, and pairing on its link. RAM only.
void k656_wireless_link_press(uint8_t mode);
void k656_wireless_link_release(uint8_t mode);

// For the LEDs (main loop only): where reports go (K656_MODE_*), the link
// state of the last good status reply (0-3, 3 = connected), the battery
// level 0-15 (K656_BATTERY_UNKNOWN before the first good reply) and the host
// lock LEDs of the radio link (bit 0 Num, bit 1 Caps).
#define K656_BATTERY_UNKNOWN 0xFF
uint8_t k656_wireless_mode(void);
uint8_t k656_wireless_link_state(void);
uint8_t k656_wireless_battery(void);
uint8_t k656_wireless_host_leds(void);

// Main loop (kb_update()).
void k656_wireless_task(void);

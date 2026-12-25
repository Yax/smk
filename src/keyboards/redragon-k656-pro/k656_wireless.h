#pragma once

// Wireless of the `default` image (wireless.c, K656_WIRELESS): the mode
// switch picks USB (middle), 2.4G (left) or Bluetooth slot 1 (right). The
// sequences follow the stock firmware (re/k656/NOTES.md 5a.5-5a.9).

#include "report.h"
#include <stdbool.h>
#include <stdint.h>

// Link numbers of cmd 01 (and of status b3 bits 5-6).
#define K656_LINK_24G 0
#define K656_LINK_BT1 1

// True while reports go to the radio instead of USB.
bool k656_wireless_active(void);
void k656_wireless_send_report(__xdata report_keyboard_t *report);
void k656_wireless_send_nkro(__xdata report_nkro_t *report);
void k656_wireless_send_extra(__xdata report_extra_t *report);

// Fn + 1 / Fn + 4: held 3 s in the matching switch position = pairing.
void k656_wireless_pair_press(uint8_t link);
void k656_wireless_pair_release(void);

// Main loop (kb_update()).
void k656_wireless_task(void);

#pragma once

// Wireless transport of the `default` image (layouts/default/wireless.c,
// built with K530_WIRELESS): USB while the cable is in and a host sends SOFs,
// else one-way frames to the BK3632 on the K1 link.

#include "report.h"
#include <stdbool.h>
#include <stdint.h>

extern volatile uint8_t k530_scan_count; // user_matrix.c

bool k530_wireless_active(void);
void k530_wireless_send_report(__xdata report_keyboard_t *report);
void k530_wireless_send_nkro(__xdata report_nkro_t *report);
void k530_wireless_send_extra(__xdata report_extra_t *report);
// Fn2 + Esc: 12 pairing frames for the active link, 250 ms apart (wireless only).
void k530_wireless_pair(void);

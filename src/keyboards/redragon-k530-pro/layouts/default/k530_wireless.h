#pragma once

// Wireless transport of the `default` image (k530_wireless.c, K530_FULL_IMAGE): USB
// while the cable is in and a host sends SOFs, else one-way frames to the
// BK3632 on the K1 link.

#include "report.h"
#include <stdbool.h>
#include <stdint.h>

bool k530_wireless_active(void);
void k530_wireless_send_report(__xdata report_keyboard_t *report);
void k530_wireless_send_nkro(__xdata report_nkro_t *report);
void k530_wireless_send_extra(__xdata report_extra_t *report);
// Fn2 + Esc: pairing frames for the active link (wireless only).
void k530_wireless_pair(void);
// Fn2 + Z/X/C: use this link (BK3632_LINK_*) until K1 moves to a new position.
// RAM only: after a power loss K1 decides. In USB it applies on leaving USB.
void k530_wireless_select(uint8_t link);
// The link wireless uses: the Fn2 + Z/X/C choice, else K1 (0xFF: none yet).
uint8_t k530_wireless_link(void);
// RF sleep hooks (user_sleep.c). Before the sleep: an empty key frame if the
// last one had a key or modifier, an empty consumer frame if a usage is on, so
// the host stops repeating; queues and key placement start fresh.
void k530_wireless_sleep_prepare(void);
// After an RF wake: drop a stale SOF flag, poll K1 at the next slot.
void k530_wireless_wake(void);
// Main loop (kb_update()): the frame slots, the transport poll, the host LEDs.
void k530_wireless_task(void);

// TRANSPORT_* (1 USB, 2 wireless), the link sent with cmd 0x01, the
// accepted K1 link and the Fn2 + Z/X/C choice (BK3632_LINK_*, 0xFF none). Read by
// the state dump.
extern uint8_t wl_transport, wl_link, wl_k1_link, wl_sel_link;

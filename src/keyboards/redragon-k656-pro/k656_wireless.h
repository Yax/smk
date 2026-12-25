#pragma once

// Wireless of the `default` image (wireless.c, K656_FULL_IMAGE): the mode switch
// picks USB (middle), 2.4G (left) or Bluetooth (right; the slot last picked).
// The sequences follow the stock firmware (re/k656/NOTES.md 5a.5-5a.9).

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

// Link keys: Fn + F1-F3 (K656_MODE_BT, slot 1-3), Fn + F4 (K656_MODE_24G),
// Fn + Esc (K656_MODE_USB); slot = 0 when not Bluetooth. Tapped: use that mode
// until the switch moves. Fn + F1-F4 held 3 s: that mode, and pairing on its
// link. Fn + Esc held 10 s: k656_settings_factory_reset(). The mode is RAM only;
// the slot is user_settings.rf_link.
void k656_wireless_link_press(uint8_t mode, uint8_t slot);
void k656_wireless_link_release(uint8_t mode, uint8_t slot);
uint8_t k656_wireless_bt_slot(void); // 1-3

// For the LEDs (main loop only): where reports go (K656_MODE_*), the link
// state of the last good status reply (0-3), the battery level 0-15
// (K656_BATTERY_UNKNOWN before the first good reply) and the host lock LEDs of
// the radio link (HOST_LED_*, kbdef.h).
#define K656_BATTERY_UNKNOWN 0xFF

// Link states. Stock only shows them by the LED: 1 blinks fast, 2 slowly. On the
// board the module reports 1 both while it pairs and while it looks for its host.
#define K656_LINK_STATE_NONE              0
#define K656_LINK_STATE_PAIRING_OR_SEARCH 1
#define K656_LINK_STATE_SEARCHING         2
#define K656_LINK_STATE_CONNECTED         3

uint8_t k656_wireless_mode(void);
uint8_t k656_wireless_link_state(void);
bool    k656_wireless_pairing(void); // pairing was started by key and no connection came since
uint8_t k656_wireless_battery(void);
uint8_t k656_wireless_host_leds(void);

// Around the power-down (user_sleep.c), with the tick off: release frames if a
// key is down and the module's sleep command; then one nudge at the next pass.
void k656_wireless_sleep_prepare(void);
void k656_wireless_wake(void);

// Main loop (kb_update()).
void k656_wireless_task(void);

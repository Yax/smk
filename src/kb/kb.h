#pragma once

#include "report.h"
#include <stdint.h>
#include <stdbool.h>

void kb_init();
void kb_send_report(__xdata report_keyboard_t *report);
void kb_send_nkro(__xdata report_nkro_t *report);
void kb_send_extra(__xdata report_extra_t *report);

#ifdef KB_NKRO_LINK_HOOK
// True while the board sends its reports over a link that takes the NKRO report
// without a USB host (a radio): the USB protocol state does not decide then.
bool kb_nkro_link(void);
#endif

bool kb_process_record(uint16_t keycode, bool key_pressed);
void kb_update_switches();
void kb_update();

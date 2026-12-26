#pragma once

#include "report.h"
#include "usbhw.h"
#include <stdint.h>
#include <stdbool.h>

enum {
    USB_PROTOCOL_BOOT   = 0,
    USB_PROTOCOL_REPORT = 1,
};

void usb_init(void);
void usb_deinit(void);

void usb_send_report(__xdata report_keyboard_t *report);
void usb_send_nkro(__xdata report_nkro_t *report);
void usb_send_extra(__xdata report_extra_t *report);

bool    usb_is_configured(void);
uint8_t usb_device_state_get_protocol(void);

void usb_wait_for_enumeration(void);

// True if a SOF came since the last call (and clears that).
bool usb_take_sof(void);

// runs what the USB interrupt defers to the main loop: currently the jump into the ISP bootloader.
void usb_task(void);

// the part of the USB interrupt that does not vary by part; the vector calls it inside its own banking prologue.
void usb_irq_dispatch(void);

extern __bit usb_suspended;

#ifdef PALETTE_LAB_ENABLE
// Palette lab (a layout with 'palette_lab' : true in its meson.build): a feature
// report with the ID of the ISP report that is not the ISP command goes to the
// keyboard, which defines this function. data = the bytes after the ID. Called in
// the USB interrupt.
void usb_palette_lab_report(const __xdata uint8_t *data, uint8_t len);
#endif

#if DEBUG == 1
bool usb_console_ready(void);
void usb_console_send(const __xdata uint8_t *data, uint8_t len);
#endif

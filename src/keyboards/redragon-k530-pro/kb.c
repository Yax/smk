#include "kbdef.h"
#include "kb.h"
#include "report.h"
#include "usb.h"
#ifdef K530_WIRELESS
#    include "k530_wireless.h"
#endif
#ifdef RFBRIDGE_ENABLE
#    include "rfb_p76.h"
#endif

// Reports go to USB; in the `default` image they go to the BK3632 instead
// while the wireless transport is on (layouts/default/wireless.c).

void kb_send_report(__xdata report_keyboard_t *report)
{
#ifdef K530_WIRELESS
    if (k530_wireless_active()) {
        k530_wireless_send_report(report);
        return;
    }
#endif
    usb_send_report(report);
}

void kb_send_nkro(__xdata report_nkro_t *report)
{
#ifdef K530_WIRELESS
    if (k530_wireless_active()) {
        k530_wireless_send_nkro(report);
        return;
    }
#endif
    usb_send_nkro(report);
}

void kb_send_extra(__xdata report_extra_t *report)
{
#ifdef K530_WIRELESS
    if (k530_wireless_active()) {
        k530_wireless_send_extra(report);
        return;
    }
#endif
    usb_send_extra(report);
}

// Stock `mode_switch_poll`: P7.6 = !P7.5, so the (probably battery-only) supply
// is on only while no cable power is present. P7 is read as a byte: same on the
// chip, and the simulator models the pin level of P7.5 only for byte reads.
// The RF bridge image lets the host override it (rfb_p76.c; default = this).
void kb_update_switches()
{
#ifdef RFBRIDGE_ENABLE
    rfb_p76_apply();
#else
    LDO_CTRL = !(P7 & CABLE_DETECT_P7_5);
#endif
}

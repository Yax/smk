#include "kbdef.h"
#include "kb.h"
#include "report.h"
#include "usb.h"
#include "user_layout.h"
#ifdef K530_FULL_IMAGE
#    include "k530_wireless.h"
#endif

// Reports go to USB; in the `default` image they go to the BK3632 instead
// while the wireless transport is on (k530_wireless.c).

void kb_send_report(__xdata report_keyboard_t *report)
{
#ifdef K530_FULL_IMAGE
    if (k530_wireless_active()) {
        k530_wireless_send_report(report);
        return;
    }
#endif
    usb_send_report(report);
}

void kb_send_nkro(__xdata report_nkro_t *report)
{
#ifdef K530_FULL_IMAGE
    if (k530_wireless_active()) {
        k530_wireless_send_nkro(report);
        return;
    }
#endif
    usb_send_nkro(report);
}

void kb_send_extra(__xdata report_extra_t *report)
{
#ifdef K530_FULL_IMAGE
    if (k530_wireless_active()) {
        k530_wireless_send_extra(report);
        return;
    }
#endif
    usb_send_extra(report);
}

void kb_update_switches()
{
    K530_BOOST_UPDATE();
}

void kb_update()
{
#ifdef K530_FULL_IMAGE
    k530_wireless_task();
#endif
    layout_task();
}

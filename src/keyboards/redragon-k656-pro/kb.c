#include "kbdef.h"
#include "kb.h"
#include "report.h"
#include "usb.h"
#include "user_layout.h"
#ifdef K656_FULL_IMAGE
#    include "k656_wireless.h"
#    include "k656_backlight.h"
#    include "k656_status_leds.h"
#endif

// Reports go to USB; in the `default` image they go to the BK3632 instead
// while the mode switch is in a wireless position (wireless.c).

void kb_send_report(__xdata report_keyboard_t *report)
{
#ifdef K656_FULL_IMAGE
    if (k656_wireless_active()) {
        k656_wireless_send_report(report);
        return;
    }
#endif
    usb_send_report(report);
}

void kb_send_nkro(__xdata report_nkro_t *report)
{
#ifdef K656_FULL_IMAGE
    if (k656_wireless_active()) {
        k656_wireless_send_nkro(report);
        return;
    }
#endif
    usb_send_nkro(report);
}

void kb_send_extra(__xdata report_extra_t *report)
{
#ifdef K656_FULL_IMAGE
    if (k656_wireless_active()) {
        k656_wireless_send_extra(report);
        return;
    }
#endif
    usb_send_extra(report);
}

void kb_update_switches()
{
    K656_BOOST_UPDATE();
}

void kb_update()
{
#ifdef K656_FULL_IMAGE
    k656_wireless_task();
    k656_status_leds_task();
    k656_backlight_task();
#endif
    layout_task();
}

#include "kbdef.h"
#include "kb.h"
#include "report.h"
#include "usb.h"
#include "user_layout.h"
#ifdef K656_WIRELESS
#    include "k656_wireless.h"
#endif
#ifdef K656_LEDS
#    include "k656_leds.h"
#endif

// Reports go to USB; in the `default` image they go to the BK3632 instead
// while the mode switch is in a wireless position (wireless.c).

void kb_send_report(__xdata report_keyboard_t *report)
{
#ifdef K656_WIRELESS
    if (k656_wireless_active()) {
        k656_wireless_send_report(report);
        return;
    }
#endif
    usb_send_report(report);
}

void kb_send_nkro(__xdata report_nkro_t *report)
{
#ifdef K656_WIRELESS
    if (k656_wireless_active()) {
        k656_wireless_send_nkro(report);
        return;
    }
#endif
    usb_send_nkro(report);
}

void kb_send_extra(__xdata report_extra_t *report)
{
#ifdef K656_WIRELESS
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
#ifdef K656_WIRELESS
    k656_wireless_task();
#endif
#ifdef K656_LEDS
    k656_leds_task();
#endif
    layout_task();
}

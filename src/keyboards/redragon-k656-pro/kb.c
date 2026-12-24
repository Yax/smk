#include "kbdef.h"
#include "kb.h"
#include "report.h"
#include "usb.h"
#include "user_layout.h"

// Reports always go to USB: no wireless yet, whatever the mode switch says.

void kb_send_report(__xdata report_keyboard_t *report)
{
    usb_send_report(report);
}

void kb_send_nkro(__xdata report_nkro_t *report)
{
    usb_send_nkro(report);
}

void kb_send_extra(__xdata report_extra_t *report)
{
    usb_send_extra(report);
}

void kb_update_switches()
{
    K656_BOOST_UPDATE();
}

void kb_update()
{
    layout_task();
}

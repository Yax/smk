#include "kbdef.h"
#include "kb.h"
#include "keyboard.h"
#include "rf_controller.h"

// Host lock LEDs on the BK3632, as the stock firmware does in USB mode
// (redragon re/NOTES.md "BK3632 commands seen", `rf_host_leds_poll`): CAP is
// driven by the BK3632, not by the MCU. Transmit-only, never a link frame.
//
// kb_update() runs first in each main loop pass, so the first call comes after
// usb_wait_for_enumeration(): cmd 0x06 [1, 0] (USB mode) once, then cmd 0x07
// whenever the host's LED report changes. The sent value starts at 0xA5 (never
// a masked LED byte), so the first pass also sends the current LEDs, as stock
// does on USB entry; that clears a CAP the BK3632 kept lit across an MCU reset.

#define HOST_LEDS_MASK 0x07 // bit 0 Num, bit 1 Caps, bit 2 Scroll
#define HOST_LEDS_NONE 0xA5

static __xdata uint8_t sent_leds = HOST_LEDS_NONE;
static bool            usb_mode_sent;

void kb_update()
{
    if (!usb_mode_sent) {
        usb_mode_sent = true;
        rf_send_usb_mode();
    }

    const uint8_t leds = keyboard_state.led_state & HOST_LEDS_MASK;
    if (leds != sent_leds) {
        sent_leds = leds;
        rf_send_host_leds(leds);
    }
}

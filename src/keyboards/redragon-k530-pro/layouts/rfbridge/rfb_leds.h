#pragma once

#include <stdint.h>
#include <stdbool.h>
#include "rfbridge_proto.h"

// RF bridge: LED drain (rfbridge_proto.h LEDS), on the default layout's
// RGB matrix driver. Off at boot (no tick, PWMs not started).

bool rfb_leds_on(void);

// Called once from rfbridge_task's first pass: LED effect off in RAM (the
// settings sector may hold another image's effect; nothing is written).
void rfb_leds_init(void);

// LEDS op; p = params p0..p4. Writes RFB_LEDS_LEN bytes to out on OK.
uint8_t rfb_leds_op(const __xdata uint8_t *p, __xdata uint8_t *out);

// TLOG probe: LEDs dark (true) or back (false) while the drain is on; the
// tick and the frame buffer keep running. Does nothing while off.
void rfb_leds_blank(bool blank);

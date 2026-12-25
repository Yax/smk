#pragma once

// Status LEDs of the `default` image: battery, connection, Caps and Num Lock.

void k656_status_leds_init(void); // from indicators_init()
void k656_status_leds_task(void); // main loop (indicators_render())

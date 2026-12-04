#pragma once

// RF bridge (BK3632 test bench): host requests over a USB feature-report
// channel drive the BK3632 link lines. Called from the main loop after
// usb_task(); does nothing unless the host has sent a request.
void rfbridge_task(void);

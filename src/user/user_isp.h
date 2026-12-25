#pragma once

// Called once before the jump to the ISP bootloader that the host asks for
// (usb_task(), main loop, interrupts still on): for a board whose LEDs stay lit
// between two ticks. isp_jump() follows at once. The default does nothing.
void user_isp_prepare(void);

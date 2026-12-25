#!/usr/bin/env python3
"""Redragon K656 Pro, `default` image: LED current safety of the multiplex.

Only the PWM duty limits the LED current on this keyboard (an LED is on while
its column is low and its PWM pin is high). Checks: no pulse longer than the
cap, and everything off at the bootloader entry. Colours, keys, debounce and
radio are checked on the board.

    meson compile -C build redragon-k656-pro_default_smk.hex
    python3 -m unittest test_k656_default_leds        (from tests/)

Override the image with SMK_K656_FIRMWARE.
"""

import os
import unittest

from sim import Sim, find_board_firmware, set_report_isp_setup
from devices import K656Sim, K656_COL_PIN, P0, P7, PORT_CR

FIRMWARE = os.environ.get("SMK_K656_FIRMWARE") or find_board_firmware("redragon-k656-pro", "default")

SLOTS = 19        # kbdef.h LED_SLOTS
PERIOD = 1440     # kbdef.h LED_PERIOD
CAP = 796         # 796 / (19 x 1440) = 2.91 %, stock's maximum
START_MAX = 89    # DUTY1 of the last channel
PWM_EN, PWM_MOD, PWM_SS = 0x80, 0x10, 0x08
CON, PERDL, PERDH = 0xFF80, 0xFF98, 0xFF9C
DUTY1L, DUTY1H, DUTY2L, DUTY2H = 0xFFA0, 0xFFB8, 0xFFD0, 0xFFE8
FX_HORIZONTAL, FX_SOLID = 1, 3   # smk/led_effect.h
PAINT_LOOPS = 80  # main loops for two whole frames of 114 positions, 4 per loop
IEN1, EPWM0, RSTSTAT = 0xA9, 0x02, 0xB1

COLUMNS = {**K656_COL_PIN, 19: (P0, 6), 20: (P0, 7)}
REGS = "dump sfr 0x80 0xff;dump xram 0xff80 0xffff"


def setUpModule():
    if FIRMWARE is None:
        raise unittest.SkipTest("no redragon-k656-pro default firmware .hex "
                                "(build it: meson compile -C build redragon-k656-pro_default_smk.hex)")
    reason = Sim(firmware=FIRMWARE).available()
    if reason:
        raise unittest.SkipTest(reason)


def columns_low(regs):
    return {c for c, (port, bit) in COLUMNS.items() if regs[PORT_CR[port]] >> bit & 1 and not regs[port] >> bit & 1}


def pwm_on(regs):
    return [i for i in range(18) if regs[CON + i] & (PWM_EN | PWM_SS)]


def boot_default(case):
    """The image at the main loop: switch in the middle, cable in, radio task off
    (the silent radio of the simulator would block the main loop)."""
    kb = K656Sim(firmware=FIRMWARE)
    case.addCleanup(kb.close)
    kb.matrix = kb.new_matrix()
    kb.set_pin(P7, 0xFF)
    kb.set_cable(True)
    kb.set_switch(1, 1)
    kb.cmd("set mem rom 0x%x 0x22" % kb._a("k656_wireless_task"))   # RET
    kb.boot()
    kb.mark_usb_configured()
    return kb


def call(kb, name, arg):
    """From a stop at kb_update_switches (main loop): run `name`(arg), then go on
    there. Stands in for an LED key."""
    f, back = kb._a(name), kb._a("kb_update_switches")
    kb.cmd("set mem rom 0x9000 0x75 0x82 0x%02x 0x12 0x%02x 0x%02x 0x02 0x%02x 0x%02x"
           % (arg, f >> 8, f & 0xFF, back >> 8, back & 0xFF))   # MOV DPL,#arg; LCALL; LJMP
    kb.cmd("pc 0x9000")


def read_regs(kb):
    return kb.parse_dump("".join(kb.cmd(c) for c in REGS.split(";")))


class TestK656DefaultLedCap(unittest.TestCase):
    def test_duty_cap(self):
        """White at level 4 (the start value), an animated effect at level 4, then
        a brightness out of range: at each PWM0 interrupt the 18 pulses in the
        registers are at most CAP counts of PERIOD and one column at most is
        low. Every column comes once per frame, and the cap is reached."""
        kb = boot_default(self)
        isr = kb._a("pwm_interrupt_handler")
        level = kb._a("user_settings") + 1   # led_brightness

        for name, fx, brightness in (("white, level 4", None, None),
                                     ("horizontal, level 4", FX_HORIZONTAL, 4),
                                     ("solid, level 255", FX_SOLID, 255)):
            if fx is not None:
                kb.cmd("set mem xram 0x%x 0x%02x" % (level, brightness))
                call(kb, "k656_led_effect", fx)
                kb.run_main_loops(PAINT_LOOPS)
            kb.batch(["delete", "break 0x%x" % isr])
            cols, longest = [], 0
            for i in range(2 * SLOTS + 2):
                self.assertEqual(kb.stopped_at(kb.run()), isr)
                regs = read_regs(kb)
                where = f"{name}, slot {i}"
                self.assertEqual([regs[PERDL + g] | regs[PERDH + g] << 8 for g in range(3)], [PERIOD] * 3, where)
                self.assertEqual([c for c in range(18) if regs[CON + c] & PWM_MOD], [], f"{where}: inverted output")
                low = columns_low(regs)
                self.assertLessEqual(len(low), 1, f"{where}: columns {low} low")
                cols += low
                for c in range(18):
                    d1 = regs[DUTY1L + c] | regs[DUTY1H + c] << 8
                    d2 = regs[DUTY2L + c] | regs[DUTY2H + c] << 8
                    self.assertTrue(0 < d1 <= START_MAX, f"{where}, channel {c}: DUTY1 {d1}")
                    self.assertTrue(d1 <= d2 <= d1 + CAP, f"{where}, channel {c}: pulse {d1}-{d2}")
                    longest = max(longest, d2 - d1)
            self.assertEqual(set(cols[-SLOTS:]), set(range(SLOTS)), name)
            self.assertEqual(longest, CAP, name)
            kb.run_main_loops(1)   # back to the main loop for the next call()


class TestK656DefaultIspDark(unittest.TestCase):
    def test_isp_entry_dark(self):
        """Report 5 with a column low and the PWM running: at the bootloader
        entry the PWM and its interrupt are off, every column is high and the
        watchdog is back at its reset period (the bootloader kicks for that)."""
        sim = Sim(firmware=FIRMWARE)
        out_data = [0x05, 0x75] + [0] * 6
        cmds = sim._boot_to_post_init() + [
            sim._set_xram(sim.EP0_OUT_BUF, set_report_isp_setup()),
            f"set mem sfr 0x{sim.USBIF1:x} 0x{sim.SETUPIF:02x}",
            f"break 0x{sim.SLED_END:x}",
            "run",
            sim._set_xram(sim.EP0_OUT_BUF, out_data),
            f"set mem sfr 0x{sim.OEP0CNT:x} 0x{set_report_isp_setup()[6]:02x}",
            f"set mem sfr 0x{sim.USBIF2:x} 0x{sim.OEP0IF:02x}",
            "pc 0x9000",
            "run",
            # a lit slot: column 0 low (P6.0), every PWM channel on
            "set mem sfr 0x%x 0xfe" % K656_COL_PIN[0][0],
            "set mem xram 0xff80 0xca 0x08 0x08 0x08 0x08 0x08 0x8a 0x08 0x08 0x08 0x08 0x08 0x8a 0x08 0x08 0x08 0x08 0x08",
            f"set mem rom 0x9000 0x12 0x{sim.USB_TASK >> 8:02x} 0x{sim.USB_TASK & 0xFF:02x}",
            "pc 0x9000",
            f"break 0x{sim.ISP_BOOTLOADER:x}",
            "run",
            "dump sfr 0x80 0xff",
            "dump xram 0xff80 0xff91",
        ]
        out = sim.run(cmds)
        self.assertEqual(sim.stopped_at(out), sim.ISP_BOOTLOADER, out[-2000:])
        regs = K656Sim.parse_dump(out[out.rindex("dump sfr"):])
        self.assertEqual(pwm_on(regs), [], "PWM on at the ISP entry")
        self.assertEqual(columns_low(regs), set(), "a column low at the ISP entry")
        self.assertEqual(regs[IEN1] & EPWM0, 0, "PWM0 interrupt on at the ISP entry")
        self.assertEqual(regs[RSTSTAT] & 0x07, 0, "watchdog period at the ISP entry")


if __name__ == "__main__":
    unittest.main()

#!/usr/bin/env python3
"""Redragon K656 Pro, `default` image: safety while the radio code runs.

The LEDs must stay off (PWM channels off, no PWM pin driven high) and the
module's lines MISO and ACK must never become outputs, in every switch
position, from the start sequence on. The radio is silent in the simulator
(no ACK, status bytes FF), so every retry loop of wireless.c runs. Wireless
behaviour itself is checked on the board, not here.

    meson compile -C build redragon-k656-pro_default_smk.hex
    python3 -m unittest test_k656_default        (from tests/)

Override the image with SMK_K656_FIRMWARE.
"""

import os
import unittest

from sim import Sim, find_board_firmware
from devices import K656Sim, P1, P2, P3, P7, PORT_CR

FIRMWARE = os.environ.get("SMK_K656_FIRMWARE") or find_board_firmware("redragon-k656-pro", "default")

P0CR, P4CR = 0xE1, 0xE5
MISO_P0_3, ACK_P4_1 = 0x08, 0x02

PWM_CON_XRAM, PWM_CON_SFR = (0xFF80, 22), (0xDA, 0xDB, 0xDC)
PWM_SS = 0x08   # the pin is a PWM output

SCANS_BOOT = 1080   # wireless.c: the start waits this many key scans
FRAMES = 40         # radio frames and status reads watched per position

SWITCH = {"2.4G": (0, 1), "Bluetooth": (1, 0), "USB": (1, 1)}


def setUpModule():
    if FIRMWARE is None:
        raise unittest.SkipTest("no redragon-k656-pro default firmware .hex "
                                "(build it: meson compile -C build redragon-k656-pro_default_smk.hex)")
    reason = Sim(firmware=FIRMWARE).available()
    if reason:
        raise unittest.SkipTest(reason)


class TestK656DefaultSafety(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.kb = K656Sim(firmware=FIRMWARE)

    @classmethod
    def tearDownClass(cls):
        cls.kb.close()

    def assert_safe(self, where):
        kb = self.kb
        for port in (P1, P2, P3):
            high = kb.get_sfr(port) & kb.get_sfr(PORT_CR[port]) & 0x3F
            self.assertEqual(high, 0, f"{where}: PWM pins 0x{high:02x} of port 0x{port:02x} driven high")
        cons = kb.get_xram(*PWM_CON_XRAM) + [kb.get_sfr(a) for a in PWM_CON_SFR]
        self.assertEqual([c for c in cons if c & PWM_SS], [], f"{where}: PWM output on")
        self.assertEqual(kb.get_sfr(P0CR) & MISO_P0_3, 0, f"{where}: MISO is an output")
        self.assertEqual(kb.get_sfr(P4CR) & ACK_P4_1, 0, f"{where}: ACK is an output")

    def run_radio(self, switch):
        """Boot in `switch`, skip the start delay, then stop at FRAMES radio
        exchanges (frames and status reads), entry and return."""
        kb = self.kb
        kb.matrix = kb.new_matrix()
        kb.set_pin(P7, 0xFF)
        kb.set_cable(True)
        kb.set_switch(*switch)
        # The chip's reset value of the 25 PWM control registers (the
        # simulator's XDATA is random); user_init() clears the 18 LED ones.
        base, n = PWM_CON_XRAM
        for i in range(n):
            kb.cmd("set mem xram 0x%x 0x00" % (base + i))
        for a in PWM_CON_SFR:
            kb.set_sfr(a, 0)
        kb.boot()
        kb.mark_usb_configured()
        scans = kb._a("k656_scans")
        kb.cmd("set mem xram 0x%x 0x%02x 0x%02x" % (scans, SCANS_BOOT & 0xFF, SCANS_BOOT >> 8))
        stops = {kb._a("k656_link_frame"), kb._a("k656_link_status"), kb._a("kb_update_switches")}
        kb.cmd("delete")
        for a in stops:
            kb.brk(a)
        radio = 0
        for i in range(10 * FRAMES):
            pc = kb.stopped_at(kb.run())
            self.assertIn(pc, stops, f"stopped at {pc}")
            self.assert_safe(f"stop {i}")
            if pc != kb._a("kb_update_switches"):
                radio += 1
                if radio == FRAMES:
                    break
        kb.cmd("delete")
        self.assertEqual(radio, FRAMES, "the radio code did not run")

    def test_leds_off_and_radio_inputs(self):
        for name, switch in SWITCH.items():
            with self.subTest(position=name):
                self.run_radio(switch)


if __name__ == "__main__":
    unittest.main()

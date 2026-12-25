#!/usr/bin/env python3
"""Redragon K656 Pro, `default` image: safety while the radio code runs, and the
bytes of its frames.

The module's lines MISO and ACK must never become outputs, in every switch
position, from the start sequence on. (LED safety: test_k656_default_leds.) The radio is silent in the simulator
(no ACK, status bytes FF), so every retry loop of wireless.c runs. TestK656Frames
reads whole frames at the byte writer (k656_link_tx_byte); the rest of the
wireless behaviour is checked on the board, not here.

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

DPL = 0x82
REPORT_ID_CONSUMER = 2                    # smk/report.h
TICKS_SWITCH_POLL, SWITCH_READS = 11, 14  # wireless.c: 10 equal reads, 10 ms apart (and some more)
TICKS_BOOT = 1250   # wireless.c: the start waits this many ticks (1.2 s)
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
        # The LEDs stay on during radio frames (tick interrupt on); the pulse cap
        # is in test_k656_default_leds.
        kb = self.kb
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
        ticks = kb._a("timer_ticks")
        kb.cmd("set mem xram 0x%x 0x%02x 0x%02x" % (ticks, TICKS_BOOT & 0xFF, TICKS_BOOT >> 8))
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

    def test_radio_inputs(self):
        for name, switch in SWITCH.items():
            with self.subTest(position=name):
                self.run_radio(switch)


def frame(*body):
    f = [0xAA, len(body), *body]
    return f + [(0x55 - sum(f)) & 0xFF]


CMD_LINK, CMD_KEYS, CMD_CONSUMER, CMD_USB_MODE, CMD_QUERY, CMD_NUDGE = 0x01, 0x02, 0x05, 0x06, 0x0A, 0x0C
QUERY, NUDGE = frame(CMD_QUERY, 0, 0), frame(CMD_NUDGE, 0, 0)


class TestK656Frames(unittest.TestCase):
    """Whole frames, checksum included (re/k656/NOTES.md 5a.4)."""

    def start(self, switch):
        """Boot in `switch` and stop in the main loop just before the radio start."""
        kb = self.kb = K656Sim(firmware=FIRMWARE)
        self.addCleanup(kb.close)
        kb.matrix = kb.new_matrix()
        kb.set_pin(P7, 0xFF)
        kb.set_cable(True)
        kb.set_switch(*switch)
        kb.boot()
        kb.mark_usb_configured()
        for i in range(1, SWITCH_READS + 1):
            self.set_ticks(i * TICKS_SWITCH_POLL)
            kb.run_main_loops(1)
        self.set_ticks(TICKS_BOOT)

    def set_ticks(self, t):
        self.kb.cmd("set mem xram 0x%x 0x%02x 0x%02x" % (self.kb._a("timer_ticks"), t & 0xFF, t >> 8))

    def next_frame(self, limit=100):
        """The next frame that is no status query and no nudge."""
        kb = self.kb
        new, tx = kb._a("k656_link_frame"), kb._a("k656_link$k656_link_tx_byte")
        kb.cmd("delete")
        kb.brk(new)
        kb.brk(tx)
        try:
            for _ in range(limit):
                self.assertEqual(kb.stopped_at(kb.run()), new)
                n = kb.get_sfr(DPL)   # its argument: the body length
                f = []
                for _ in range(n + 3):
                    self.assertEqual(kb.stopped_at(kb.run()), tx)
                    f.append(kb.get_sfr(DPL))
                if f not in (QUERY, NUDGE):
                    return f
        finally:
            kb.cmd("delete")
        self.fail("only queries and nudges in %d frames" % limit)

    def send(self, name, report):
        """From the main loop: `name`(report), then go on there."""
        kb = self.kb
        at, f, back = kb._a("keyboard_report"), kb._a(name), kb._a("kb_update_switches")
        kb.cmd("set mem xram 0x%x " % at + " ".join("0x%02x" % b for b in report))
        kb.cmd("set mem rom 0x9000 0x90 0x%02x 0x%02x 0x12 0x%02x 0x%02x 0x02 0x%02x 0x%02x"
               % (at >> 8, at & 0xFF, f >> 8, f & 0xFF, back >> 8, back & 0xFF))   # MOV DPTR; LCALL; LJMP
        kb.cmd("pc 0x9000")

    def start_24g(self):
        self.start(SWITCH["2.4G"])
        self.assertEqual(self.next_frame(), frame(CMD_LINK, 0, 0))
        self.kb.run_main_loops(1)   # the link retries end, no ACK

    def test_usb_mode_frame(self):
        self.start(SWITCH["USB"])
        self.assertEqual(self.next_frame(), [0xAA, 0x03, CMD_USB_MODE, 0x01, 0x00, 0xA1])

    def test_key_frame(self):
        self.start_24g()
        self.send("k656_wireless_send_report", [0x02, 0, 0x14, 0x1A, 0x08, 0x15, 0x17, 0])
        self.assertEqual(self.next_frame(), frame(CMD_KEYS, 0x02, 0x14, 0x1A, 0x08, 0x15, 0x17, *[0] * 22))

    def test_consumer_frame(self):
        self.start_24g()
        self.send("k656_wireless_send_extra", [REPORT_ID_CONSUMER, 0x23, 0x02])   # usage 0x0223
        self.assertEqual(self.next_frame(), frame(CMD_CONSUMER, *[0] * 6, 0x23, 0x02, 0, 0))


if __name__ == "__main__":
    unittest.main()

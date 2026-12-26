#!/usr/bin/env python3
"""Redragon K530 Pro: USB identity, ISP report, stack depth and the power and
switch pins, driven through the patched uCsim simulator. Keys and layers are
checked on the board.

Run from the repo root (inside `nix develop`, after building firmware):

    meson compile -C build redragon-k530-pro_default_smk.hex
    python3 -m unittest tests/test_k530_boot.py

Override the firmware with SMK_K530_FIRMWARE. Row/col are smk matrix indices
(stock row - 1).
"""

import re
import unittest
from pathlib import Path

from sim import Sim, find_board_firmware, get_descriptor, DESC_DEVICE
from devices import K530Sim, KeyMatrix, K530_COL_PIN, K530_SAVE_TICKS, P5, P7

FIRMWARE = find_board_firmware("redragon-k530-pro")
SIM = Sim(firmware=FIRMWARE) if FIRMWARE else None

P7CR = 0xd1

FN2 = (12, 4)
KEY_A = (1, 2)

SCAN = K530Sim.SETTLE_SCANS * K530Sim.SCAN_READS   # row reads of a few full scans, past the debounce


def setUpModule():
    if FIRMWARE is None:
        raise unittest.SkipTest("no redragon-k530-pro firmware .hex "
                                "(build it: meson compile -C build redragon-k530-pro_default_smk.hex)")
    reason = SIM.available()
    if reason:
        raise unittest.SkipTest(reason)


class K530Case(unittest.TestCase):
    """One simulator session per test class. Before each test the keyboard is
    reset and booted again in that session (all keys up, external pins idle,
    SIE log cleared), so every test starts from a fresh boot, as with a new
    simulator, and no test depends on another or on their order.

    `reset` does not restore the simulated flash: a test in these classes
    that saves the settings (an Fn2 LED key) changes the settings sector for
    every later test, so it must restore the sector itself or live elsewhere."""

    @classmethod
    def setUpClass(cls):
        cls.kb = K530Sim(firmware=FIRMWARE)

    @classmethod
    def tearDownClass(cls):
        cls.kb.close()

    def setUp(self):
        kb = self.kb
        kb.matrix = KeyMatrix(strict=True, col_pin=K530_COL_PIN)   # all keys up, cable in
        kb.batch(["set mem xram 0x%x 0xff" % kb.PIN_STAGE[P5],     # pins idle, as at start
                  "set mem xram 0x%x 0xff" % kb.PIN_STAGE[P7]])
        kb.boot()
        kb.mark_usb_configured()
        kb.clear_log()

    def p7_latch(self):
        return self.kb.get_sfr(P7)

    def p7cr(self):
        return self.kb.get_sfr(P7CR)


class TestK530Identity(unittest.TestCase):
    def test_banner_names_board(self):
        """The debug banner names the board and the layout of the image under
        test (SMK_K530_FIRMWARE may point at any K530 layout)."""
        layout = re.fullmatch(r"redragon-k530-pro_(.+)_smk\.hex", Path(FIRMWARE).name)
        self.assertIsNotNone(layout, f"unexpected image name {FIRMWARE}")
        kb = K530Sim(firmware=FIRMWARE)
        try:
            if "console_task" not in kb.sym:
                self.skipTest("release image: the banner is debug output (DEBUG=0 has no console)")
            kb.boot()
            text = kb.console_text()
        finally:
            kb.close()
        self.assertIn("KB redragon-k530-pro / %s" % layout.group(1), text)

    def test_device_descriptor_ids(self):
        out = SIM.control_in(get_descriptor(DESC_DEVICE))
        desc = SIM.reassemble(out)
        self.assertEqual(desc[8:12], [0x8a, 0x25, 0x49, 0x00],
                         f"VID 258a / PID 0049 expected; descriptor {desc}")


class TestK530Isp(unittest.TestCase):
    def test_isp_report_jumps(self):
        out = SIM.trigger_isp_jump()
        self.assertEqual(SIM.stopped_at(out), SIM.ISP_BOOTLOADER, out)
        self.assertEqual(SIM.acc(out), SIM.ISP_MAGIC_ACC)
        self.assertEqual(SIM.reg_b(out), SIM.ISP_MAGIC_B)

    def test_isp_wrong_payload_no_jump(self):
        """[05 00] instead of [05 75]: the main loop's usb_task() runs after
        the transfer (phase 3, where a jump would happen) and returns onto
        the NOP sled instead of jumping."""
        out = SIM.trigger_isp_jump(confirm=(0x05, 0x00))
        self.assertNotEqual(SIM.stopped_at(out), SIM.ISP_BOOTLOADER, "a wrong payload must not jump")
        self.assertEqual(SIM.stopped_at(out), SIM.SLED_END, out)
        self.assertNotEqual(SIM.acc(out), SIM.ISP_MAGIC_ACC, "isp_jump()'s A = 0x5A must not have run")


class TestK530Stack(unittest.TestCase):
    def test_stack_headroom(self):
        """tests/test_stack.py's worst case on the K530 image: a real key
        press (scan -> report) with the LED subframes running in the tick ISR,
        an LED key that saves the settings (flash erase + program), and the USB
        GET_DESCRIPTOR ISR nested over the main loop. Peak < capacity.
        An image without the LED keys (layout `ledwalk`) has no LED subframes
        and no flash write path, so the LED key step is left out there."""
        kb = K530Sim(firmware=FIRMWARE)
        led_keys = "k530_backlight_effect_step" in kb.sym
        try:
            kb.boot()
            kb.paint_stack()
            kb.mark_usb_configured()
            effect0 = kb.get_xram(kb._a("user_settings"), 1)[0] if led_keys else None
            kb.matrix.press(*KEY_A)
            kb.scan_for_report()
            reps = kb.nkro_reports()  # report protocol: the key goes out on EP2
            kb.matrix.release(*KEY_A)
            kb.scan_for_report()
            # Fn2 + 9: LED_FX_NEXT; settings_task() writes the flash after the wait below
            # (without the LED keys: the same keys, no LED key path)
            kb.matrix.press(*FN2)
            kb.scan_for_report(max_hits=SCAN)
            kb.matrix.press(9, 0)
            kb.scan_for_report(max_hits=SCAN)
            kb.matrix.release(9, 0)
            kb.matrix.release(*FN2)
            kb.scan_for_report(max_hits=SCAN)
            if led_keys:
                # the save waits for SETTINGS_SAVE_DELAY_MS after the key (kbdef.h): end the wait
                ticks = kb._a("timer_ticks")
                lo, hi = kb.get_xram(ticks, 2)
                t = (lo | hi << 8) + K530_SAVE_TICKS & 0xFFFF
                kb.cmd("set mem xram 0x%x 0x%02x 0x%02x" % (ticks, t & 0xFF, t >> 8))
                kb.scan_for_report(max_hits=SCAN)
            kb.nest_usb_descriptor()
            peak = kb.stack_highwater()
            effect = kb.get_xram(kb._a("user_settings"), 1)[0]
            cap = kb.STACK_TOP - kb.stack_base
            serr = kb.stderr_text()
        finally:
            kb.close()
        self.assertNotIn("Stack overflow", serr)
        self.assertTrue(reps and reps[-1][2] == 1 << 0x04, f"the key path must have run: {reps}")
        if led_keys:
            # default effect FX_SOLID (3, the last): LED_FX_NEXT wraps to FX_RADIAL (0)
            self.assertEqual(effect, (effect0 + 1) % 4, f"Fn2+9 must have run (led_effect {effect0} -> next)")
        self.assertIn("EP0 IN", serr, "the deep USB ISR must have run")
        self.assertGreater(peak, 0)
        self.assertLess(peak, cap, f"stack peak {peak} must stay within {cap} bytes")
        print(f"\n[K530 worst-case stack, {Path(FIRMWARE).name}] deepest reached = {peak}/{cap} bytes")


class TestK530Power(K530Case):
    def test_ldo_ctrl_mirrors_cable(self):
        self.kb.set_cable(True)
        self.kb.run_main_loops(3)
        self.assertEqual(self.p7cr() & 0x40, 0x40, "LDO_CTRL (P7.6) must be an output")
        self.assertEqual(self.p7_latch() & 0x40, 0, "cable in: P7.6 low")

        self.kb.set_cable(False)
        self.kb.run_main_loops(3)
        self.assertEqual(self.p7_latch() & 0x40, 0x40, "no cable: P7.6 high")

    def test_mode_switch_pullups(self):
        """K1 mode switch: P1.0 and P5.6 are inputs with pull-up, as stock
        (without them an open switch position floats), also after key scans."""
        self.kb.run_main_loops(10)
        P1CR, P1PCR, P5CR, P5PCR = 0xE2, 0xEA, 0xE6, 0xEE
        self.assertEqual(self.kb.get_sfr(P1CR) & 0x01, 0, "P1.0 must be an input")
        self.assertEqual(self.kb.get_sfr(P5CR) & 0x40, 0, "P5.6 must be an input")
        self.assertEqual(self.kb.get_sfr(P1PCR) & 0x01, 0x01, "P1.0 pull-up off")
        self.assertEqual(self.kb.get_sfr(P5PCR) & 0x40, 0x40, "P5.6 pull-up off")


if __name__ == "__main__":
    unittest.main()

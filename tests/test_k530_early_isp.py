#!/usr/bin/env python3
"""Redragon K530 Pro: the power-on ISP escape (src/keyboards/redragon-k530-pro/
early_isp.c). A key held at power-on must reach the stock bootloader's ISP
entry (0xFF00) with A = 0x5A, B = 0xA5, the regulator on and the PLL running;
otherwise the application starts with every column pin back to input.

Run from the repo root (inside `nix develop`, after building firmware):

    meson compile -C build redragon-k530-pro_default_smk.hex
    python3 -m unittest discover -s tests -p test_k530_early_isp.py

One simulator session serves the module: power_on() resets it each time, and
opens a new one in its place once it is older than SESSION_MAX_AGE.
Row/col are smk matrix indices (stock row - 1).
"""

import time
import unittest

from sim import Sim, find_board_firmware, read_intel_hex
from devices import K530Sim, power_on

FIRMWARE = find_board_firmware("redragon-k530-pro")

# SH68F90 SFRs (src/sino51lib/sh68f90/sh68f90.h)
SP, ACC, B, IEN0 = 0x81, 0xE0, 0xF0, 0xA8
REGCON, CLKCON, PLLCON = 0x8F, 0xB2, 0xBC
REGCON_ENABLE = 0x01
FS, HFON = 0x04, 0x08
PLLFS, PLLON, PLLSTA = 0x01, 0x02, 0x04
P2, P3, P5, P7 = 0x98, 0xA0, 0x88, 0xF8
P2CR, P3CR, P5CR, P7CR = 0xE3, 0xE4, 0xE6, 0xD1
P2PCR, P3PCR, P5PCR, P7PCR = 0xEB, 0xEC, 0xEE, 0xD9

# Column pins per port (kbdef.h KB_C_P*_MASK) and row pull-ups the check uses.
COLS = {P2: (P2CR, P2PCR, 0x3E), P3: (P3CR, P3PCR, 0x3F), P5: (P5CR, P5PCR, 0x07)}
ROW_PULLUPS = {P7PCR: 0x0E, P5PCR: 0x18}

# The 61 switches of the default layout: every position but these KC_NO ones.
NO_SWITCH = {(12, 2), (11, 3), (12, 3), (3, 4), (4, 4), (6, 4), (7, 4), (10, 4), (11, 4)}
KEYS = [(c, r) for r in range(5) for c in range(14) if (c, r) not in NO_SWITCH]
ESC, SPACE = (0, 0), (5, 4)

# The stock bootloader hands the app CLKCON = 0x0C (24 MHz RC, PLL off) after a
# cold boot (redragon re/NOTES.md "Cold boot").
STOCK_ENTRY_SFRS = {CLKCON: HFON | FS}

SAMPLES = 8

KB = None
KB_OPENED = 0.0

# Speed only, no effect on what is checked: an unpatched uCsim answers each
# console command at once only during its first 2 s, then sleeps 100 ms
# between console polls (the flake's patched uCsim does not), and power_on()
# takes several round trips per row sample. A power-on resets the simulator
# anyway, so a new session in place of an old one changes nothing for the
# test; it only keeps the module fast on an unpatched simulator.
SESSION_MAX_AGE = 1.0


def open_session():
    global KB, KB_OPENED
    if KB is not None:
        KB.close()
    KB = K530Sim(firmware=FIRMWARE)
    KB_OPENED = time.monotonic()


def setUpModule():
    if FIRMWARE is None:
        raise unittest.SkipTest("no redragon-k530-pro firmware .hex "
                                "(build it: meson compile -C build redragon-k530-pro_default_smk.hex)")
    reason = Sim(firmware=FIRMWARE).available()
    if reason:
        raise unittest.SkipTest(reason)
    open_session()


def tearDownModule():
    if KB is not None:
        KB.close()


class TestK530EarlyIsp(unittest.TestCase):
    def power_on(self, pressed=(), **kw):
        if time.monotonic() - KB_OPENED > SESSION_MAX_AGE:
            open_session()
        result, _ = power_on(pressed, sess=KB, **kw)
        return result

    def assert_pins_released(self, where, latches=True):
        """Columns inputs without pull-up, row pull-ups back to reset (0).
        `latches`: also check the P2/P3 column latches are low. (P5 reads
        back as the pin level while an input, so its latch is not visible;
        and after the hook returns, crt0's paged-MOVX data init writes SFR
        0xA0, the classic 8051 P2 = SH68F90 P3, so P3's latch is garbage by
        main. Both are harmless while the columns are inputs.)"""
        for port, (cr, pcr, mask) in COLS.items():
            self.assertEqual(KB.get_sfr(cr) & mask, 0, f"{where}: columns of port 0x{port:02x} still outputs")
            self.assertEqual(KB.get_sfr(pcr) & mask, 0, f"{where}: column pull-ups of port 0x{port:02x} on")
            if latches and port != P5:
                self.assertEqual(KB.get_sfr(port) & mask, 0, f"{where}: column latches of port 0x{port:02x} not low")
        for pcr, mask in ROW_PULLUPS.items():
            self.assertEqual(KB.get_sfr(pcr) & mask, 0, f"{where}: row pull-ups (0x{pcr:02x}) not back to reset")

    def assert_isp_entry_state(self):
        self.assertEqual(KB.get_sfr(ACC), 0x5A)
        self.assertEqual(KB.get_sfr(B), 0xA5)
        self.assertEqual(KB.get_sfr(IEN0) & 0x80, 0, "EA must be clear")
        self.assertEqual(KB.get_sfr(REGCON), REGCON_ENABLE, "regulator must be on")
        self.assertEqual(KB.get_sfr(CLKCON), HFON | FS, "system clock must run from the PLL")
        # PLLSTA is the chip's read-only lock flag (the simulator sets it with PLLON).
        self.assertEqual(KB.get_sfr(PLLCON) & ~PLLSTA, PLLON | PLLFS, "PLL must be on and selected")

    def test_key_list(self):
        self.assertEqual(len(KEYS), 61)

    def test_no_key_boots_app(self):
        self.assertEqual(self.power_on(), "app")
        self.assertEqual(KB.early_reads, SAMPLES)

    def test_every_key_enters_isp(self):
        for key in KEYS:
            with self.subTest(key=key):
                self.assertEqual(self.power_on([key]), "isp")

    def test_two_keys_enter_isp(self):
        self.assertEqual(self.power_on([ESC, SPACE]), "isp")

    def test_isp_entry_state(self):
        self.assertEqual(self.power_on([ESC]), "isp")
        self.assert_isp_entry_state()

    def test_isp_entry_state_from_stock_boot_clock(self):
        self.assertEqual(self.power_on([ESC], stage_sfr=STOCK_ENTRY_SFRS), "isp")
        self.assert_isp_entry_state()

    def test_no_key_from_stock_boot_clock_boots_app(self):
        self.assertEqual(self.power_on(stage_sfr=STOCK_ENTRY_SFRS), "app")

    def test_release_mid_check_boots_app(self):
        self.assertEqual(self.power_on([ESC], release_after=3), "app")
        self.assert_pins_released("at main after a release", latches=False)
        self.assertEqual(self.power_on([ESC], release_after=3, stop_at_return=True), "returned")
        self.assert_pins_released("after the hook, key released mid-check")

    def test_late_press_boots_app(self):
        self.assertEqual(self.power_on([ESC], press_after=1), "app")
        self.assertEqual(self.power_on([ESC], press_after=1, stop_at_return=True), "returned")
        self.assert_pins_released("after the hook, key pressed mid-check")

    def test_columns_released_after_check(self):
        self.assertEqual(self.power_on(stop_at_return=True), "returned")
        self.assert_pins_released("after the hook")
        self.assertEqual(self.power_on(), "app")
        self.assert_pins_released("at main", latches=False)
        self.assertEqual(self.power_on([SPACE]), "isp")
        self.assert_pins_released("at 0xFF00")

    def test_hook_runs_before_data_init(self):
        """The first stop after reset is the first row read, called from
        crt0 -> __sdcc_external_startup -> startup_early_hook, and nothing but
        the reset `ljmp`, crt0's `mov sp` and the two `lcall`s runs before it."""
        self.assertEqual(self.power_on(), "app")
        rr = KB.sym["early_isp_read_rows"]
        hook = KB.sym["startup_early_hook"]
        ext = KB.sym["__sdcc_external_startup"]
        self.assertEqual(KB.first_stop, rr)

        rom = read_intel_hex(FIRMWARE)

        def word(a):
            return rom[a] << 8 | rom[a + 1]

        # reset vector: ljmp crt0; crt0: mov sp,#base; lcall __sdcc_external_startup
        self.assertEqual(rom[0], 0x02, "reset vector is not an ljmp")
        crt0 = word(1)
        self.assertEqual([rom[crt0], rom[crt0 + 1], rom[crt0 + 2]], [0x75, SP, KB.stack_base],
                         "crt0 does not start with mov sp,#stack_base")
        self.assertEqual((rom[crt0 + 3], word(crt0 + 4)), (0x12, ext),
                         "crt0's second instruction is not lcall __sdcc_external_startup")
        # __sdcc_external_startup: first instruction lcall startup_early_hook
        self.assertEqual((rom[ext], word(ext + 1)), (0x12, hook),
                         "__sdcc_external_startup does not start with lcall startup_early_hook")

        # Stack at the first row read: crt0's and the hook call's return
        # addresses at the bottom, the return into the hook on top.
        frames = KB.first_stack
        # 2 return addresses + at most a few registers the hook saves + 1 return address
        self.assertLessEqual(len(frames), 10, f"unexpected stack depth {len(frames)} at the first row read")
        ret = [frames[i] | frames[i + 1] << 8 for i in (0, 2)]
        self.assertEqual(ret, [crt0 + 6, ext + 3], "call chain below the hook is not crt0 -> external startup")
        top = frames[-2] | frames[-1] << 8
        self.assertEqual((rom[top - 3], word(top - 2)), (0x12, rr),
                         f"top return address 0x{top:04x} does not follow an lcall early_isp_read_rows")
        self.assertTrue(hook <= top - 3 < hook + 0x100,
                        f"the row read at 0x{top - 3:04x} is not called from startup_early_hook")

    def test_sample_count(self):
        self.assertEqual(self.power_on([ESC]), "isp")
        self.assertEqual(KB.early_reads, SAMPLES)


if __name__ == "__main__":
    unittest.main()

#!/usr/bin/env python3
"""Redragon K656 Pro: power-on against the keyboard's real stock bootloader.
The tests of test_k530_stock_boot.py with the K656 image and bootloader; see
there for how the two are laid out in one simulator session.

The stock bootloader is copyrighted and is not part of this repository. Its
path comes only from the environment; without it the module skips:

    SMK_K656_STOCK_BOOTLOADER=/path/to/k656_bootloader.bin \\
        python3 -m unittest discover -s tests -p test_k656_stock_boot.py -v

Build the application first: `meson compile -C build
redragon-k656-pro_minimal_smk.hex`. With SMK_K656_STOCK_BOOTLOADER set, a
missing application image fails the tests (it never skips them).
"""

import os
import unittest
from pathlib import Path

from sim import Sim, find_board_firmware, find_post_init, read_intel_hex, set_report_isp_setup
from devices import K656Sim
from test_k530_stock_boot import (
    APP_VECTOR, ISP_ENTRY, SP, IEN0, REGCON, CLKCON, PLLCON, REGCON_ENABLE, FS, HFON, PLLFS, PLLON, PLLSTA, EA,
    EP0_OUT_BUF, USBIF1, USBIF2, OEP0CNT, SETUPIF, OEP0IF, SLED, SLED_END, load_stock_image)

FIRMWARE = find_board_firmware("redragon-k656-pro", "minimal")
STOCK_BOOTLOADER = os.environ.get("SMK_K656_STOCK_BOOTLOADER")

ISP_LOOP = 0xFDA7            # isp_loop: USB init, then polls forever

ESC, ENTER = (0, 0), (13, 3)


class TestK656StockBoot(unittest.TestCase):
    """The stock bootloader and one application image in one simulator
    session per class. `firmware` is the image under test."""

    firmware = FIRMWARE

    @classmethod
    def setUpClass(cls):
        if not STOCK_BOOTLOADER:
            raise unittest.SkipTest("SMK_K656_STOCK_BOOTLOADER not set (path to the stock K656 Pro bootloader .bin or .hex)")
        if not Path(STOCK_BOOTLOADER).exists():
            raise FileNotFoundError(f"SMK_K656_STOCK_BOOTLOADER={STOCK_BOOTLOADER}: no such file")
        if cls.firmware is None:
            # SMK_K656_STOCK_BOOTLOADER set is an explicit request to run these
            # tests: a missing image fails, it never skips.
            raise FileNotFoundError(f"{cls.__name__}: SMK_K656_STOCK_BOOTLOADER is set but its redragon-k656-pro "
                                    "image is not built (meson compile -C build redragon-k656-pro_<layout>_smk.hex)")
        reason = Sim(firmware=cls.firmware).available()
        if reason:
            raise unittest.SkipTest(reason)
        cls.kb = K656Sim(firmware=cls.firmware)
        try:
            load_stock_image(cls.kb, STOCK_BOOTLOADER, cls.firmware)
        except BaseException:
            cls.kb.close()
            raise

    @classmethod
    def tearDownClass(cls):
        cls.kb.close()

    def sfrs(self, *addrs):
        return {a: self.kb.get_sfr(a) for a in addrs}

    def power_on(self, pressed=(), until=None, max_stops=64):
        """Reset the combined image with `pressed` keys held and run until one
        of `until` (default: ISP_LOOP or `main`). Row reads of the early ISP
        check are answered from the test-side matrix. Returns the list of stops other than row
        reads (APP_VECTOR, ISP_ENTRY, ISP_LOOP, main, ...); the session stays
        at the last one. Sets self.handover: SFRs at the first APP_VECTOR stop."""
        rr, main = self.kb.sym["early_isp_read_rows"], self.kb.sym["main"]
        until = set(until or (ISP_LOOP, main))
        self.kb.cmd("delete")
        self.kb.matrix.clear()
        for k in pressed:
            self.kb.matrix.press(*k)
        self.kb.cmd("reset")
        self.kb.matrix.inject(self.kb)        # no column driven yet: rows idle
        for addr in (rr, APP_VECTOR, ISP_ENTRY, ISP_LOOP, main) + tuple(until):
            self.kb.brk(addr)
        path = []
        self.handover = None
        try:
            for _ in range(max_stops):
                out = self.kb.run()
                pc = self.kb.stopped_at(out)
                if pc == rr:
                    self.kb.matrix.inject(self.kb)
                    continue
                if pc is None:
                    self.fail(f"simulator stopped without a breakpoint after {path}: {out!r}")
                path.append(pc)
                if pc == APP_VECTOR and self.handover is None:
                    self.handover = self.sfrs(SP, IEN0, REGCON, CLKCON, PLLCON)
                if pc in until:
                    return path
            self.fail(f"no stop in {sorted(until)} after {max_stops} stops: {[hex(p) for p in path]}")
        finally:
            self.kb.cmd("delete")

    def assert_clock_on(self, where):
        self.assertEqual(self.kb.get_sfr(REGCON), REGCON_ENABLE, f"{where}: regulator must be on")
        self.assertEqual(self.kb.get_sfr(CLKCON), HFON | FS, f"{where}: system clock must run from the PLL")
        # PLLSTA is the chip's read-only lock flag (the simulator sets it with PLLON).
        self.assertEqual(self.kb.get_sfr(PLLCON) & ~PLLSTA, PLLON | PLLFS, f"{where}: PLL must be on and selected")

    def test_cold_boot_reaches_app(self):
        """No key: the bootloader hands over at 0xEFFB, the app reaches main
        and never jumps to the ISP entry."""
        main = self.kb.sym["main"]
        self.assertEqual(self.power_on(), [APP_VECTOR, main])
        # The hand-over state the app starts from:
        # 24 MHz RC, regulator and PLL off, EA = 0, SP = 0x70.
        h = self.handover
        self.assertEqual(h[CLKCON], HFON | FS)
        self.assertEqual(h[REGCON], 0)
        self.assertEqual(h[PLLCON], 0)
        self.assertEqual(h[IEN0] & EA, 0)
        self.assertEqual(h[SP], 0x70)

    def test_cold_boot_app_starts_clock(self):
        """From that hand-over state, the app's own init turns the regulator
        and PLL on and moves the system clock to the PLL."""
        post_init = find_post_init(self.kb.sym, self.firmware)
        self.assertEqual(self.power_on(until=(ISP_LOOP, post_init)), [APP_VECTOR, self.kb.sym["main"], post_init])
        self.assert_clock_on("after init() from the stock hand-over")

    def test_key_held_reaches_isp_loop(self):
        """Esc or Enter held: the app passes the ISP entry, which accepts the key A/B
        (no restart through 0xEFFB) and reaches isp_loop."""
        for key in (ESC, ENTER):
            with self.subTest(key=key):
                self.assertEqual(self.power_on([key]), [APP_VECTOR, ISP_ENTRY, ISP_LOOP])

    def test_isp_loop_sees_clock(self):
        """At isp_loop the regulator and PLL the app started are still on:
        the stock entry does not touch them and needs them for USB."""
        self.assertEqual(self.power_on([ESC]), [APP_VECTOR, ISP_ENTRY, ISP_LOOP])
        self.assert_clock_on("at 0xFDA7")
        self.assertEqual(self.kb.get_sfr(IEN0) & EA, 0, "EA must be clear in the ISP loop")
        self.assertEqual(self.kb.get_sfr(SP), 0x70 + 2, "SP: the entry's 0x70 plus the lcall to 0xFDA7")

    def test_report5_reaches_isp_loop(self):
        """Boot the app through the bootloader, then the host sends feature
        report 5 [05 75]: usb_task() jumps to the ISP entry and the stock
        bootloader reaches isp_loop."""
        post_init = find_post_init(self.kb.sym, self.firmware)
        self.assertEqual(self.power_on(until=(ISP_LOOP, post_init)), [APP_VECTOR, self.kb.sym["main"], post_init])
        self.assertLess(max(read_intel_hex(self.firmware)), SLED, "NOP sled would overwrite application code")
        setup = set_report_isp_setup()
        out_data = [0x05, 0x75] + [0] * 6
        self.kb.cmd(f"set mem rom 0x{SLED:x} " + " ".join(["0x00"] * 16))     # NOP sled
        self.kb.cmd(f"pc 0x{SLED:x}")
        # SETUP stage: SET_REPORT(Feature, 5), the ISR waits for the data stage.
        self.kb.cmd(f"set mem xram 0x{EP0_OUT_BUF:x} " + " ".join(f"0x{b:02x}" for b in setup))
        self.kb.set_sfr(USBIF1, SETUPIF)
        self.kb.brk(SLED_END)
        self.assertEqual(self.kb.stopped_at(self.kb.run()), SLED_END)
        # OUT data stage [05 75]: the ISR records the request.
        self.kb.cmd(f"set mem xram 0x{EP0_OUT_BUF:x} " + " ".join(f"0x{b:02x}" for b in out_data))
        self.kb.set_sfr(OEP0CNT, setup[6])
        self.kb.set_sfr(USBIF2, OEP0IF)
        self.kb.cmd(f"pc 0x{SLED:x}")
        self.assertEqual(self.kb.stopped_at(self.kb.run()), SLED_END)
        self.kb.cmd("delete")
        # The main loop's usb_task() performs the jump.
        self.kb.cmd(f"pc 0x{self.kb.sym['usb_task']:x}")
        for addr in (APP_VECTOR, ISP_ENTRY, ISP_LOOP):
            self.kb.brk(addr)
        try:
            stops = [self.kb.stopped_at(self.kb.run()) for _ in range(2)]
        finally:
            self.kb.cmd("delete")
        self.assertEqual(stops, [ISP_ENTRY, ISP_LOOP])
        self.assert_clock_on("at 0xFDA7 after report 5")


if __name__ == "__main__":
    unittest.main()

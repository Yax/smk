#!/usr/bin/env python3
"""Redragon K530 Pro: power-on against the keyboard's real stock bootloader.

The application image and the stock Sinowealth bootloader (0xF000-0xFFFF) run
together in one simulator session, laid out as on the chip: ROM 0x0000 holds
`ljmp 0xF000` (the bootloader's reset entry) and ROM 0xEFFB holds `ljmp` + the
application's own reset target (the marker the bootloader checks before it
starts the application). These are the only two patches to the image; the
bootloader's own bytes are never changed (the report-5 test also parks the CPU
on a NOP sled in unused application ROM, as tests/sim.py does). Details:
redragon re/NOTES.md "ISP entry contract".

The stock bootloader is copyrighted and is not part of this repository. Its
path comes only from the environment; without it the module skips:

    SMK_STOCK_BOOTLOADER=/path/to/k530pro_bootloader.hex \\
        python3 -m unittest discover -s tests -p test_k530_stock_boot.py -v

The .hex may hold the bootloader at 0x0000-0x0FFF (as a sinowisp dump of the
bootloader region does) or at 0xF000-0xFFFF. Build the application first:
`meson compile -C build redragon-k530-pro_default_smk.hex`. With
SMK_STOCK_BOOTLOADER set, a missing application image fails the tests (it
never skips them). test_k530_minimal.py runs the same tests on the `minimal`
image.

Row/col are smk matrix indices (stock row - 1).
"""

import os
import re
import unittest
from pathlib import Path

from sim import Sim, find_board_firmware, find_post_init, read_intel_hex, set_report_isp_setup
from devices import K530Sim

FIRMWARE = find_board_firmware("redragon-k530-pro")
STOCK_BOOTLOADER = os.environ.get("SMK_STOCK_BOOTLOADER")

# Flash layout of the stock bootloader (redragon re/NOTES.md "ISP entry contract").
BOOT_BASE = 0xF000           # bootloader, 4 KiB; also its reset entry
BOOT_SIZE = 0x1000
APP_VECTOR = 0xEFFB          # `ljmp <app reset target>` marks a bootable app
ISP_ENTRY = 0xFF00           # app -> ISP entry (A = 0x5A, B = 0xA5)
ISP_LOOP = 0xFC03            # boot_isp_loop: USB init, then polls forever

# SH68F90 SFRs (src/sino51lib/sh68f90/sh68f90.h)
SP, IEN0 = 0x81, 0xA8
REGCON, CLKCON, PLLCON = 0x8F, 0xB2, 0xBC
REGCON_ENABLE = 0x01
FS, HFON = 0x04, 0x08
PLLFS, PLLON, PLLSTA = 0x01, 0x02, 0x04
EA = 0x80

# USB SIE stimulus (tests/sim.py)
EP0_OUT_BUF, USBIF1, USBIF2, OEP0CNT = 0x1100, 0x92, 0x93, 0x9E
SETUPIF, OEP0IF = 0x10, 0x10
SLED, SLED_END = 0x9000, 0x900E

ESC = (0, 0)



def stock_bootloader_bytes(path):
    """The bootloader as {absolute address: byte}, 0xF000-0xFFFF. A dump of the
    bootloader region alone starts at 0x0000; move it up."""
    mem = read_intel_hex(path)
    if mem and max(mem) < BOOT_SIZE:
        mem = {BOOT_BASE + a: b for a, b in mem.items()}
    if sorted(mem) != list(range(BOOT_BASE, BOOT_BASE + BOOT_SIZE)):
        raise AssertionError(f"{path}: not a 4 KiB image of 0x{BOOT_BASE:04X}-0xFFFF")
    return mem


def load_stock_image(sess, boot_hex, app_hex):
    """Lay the stock bootloader next to the application already loaded in
    `sess`, and patch ROM 0x0000 / 0xEFFB as on the chip. Returns the app's
    reset target."""
    app = read_intel_hex(app_hex)
    if app.get(0) != 0x02:
        raise AssertionError("application reset vector is not an ljmp")
    if max(app) >= APP_VECTOR:
        raise AssertionError(f"application reaches 0x{max(app):04X}: overlaps 0x{APP_VECTOR:04X} or the bootloader")
    target = app[1] << 8 | app[2]

    boot = stock_bootloader_bytes(boot_hex)
    for row in range(BOOT_BASE, BOOT_BASE + BOOT_SIZE, 16):
        # a long `set mem` echoes back more than one reply: one row at a time
        sess.cmd(f"set mem rom 0x{row:x} " + " ".join(f"0x{boot[row + i]:02x}" for i in range(16)))
    sess.cmd(f"set mem rom 0x0000 0x02 0x{BOOT_BASE >> 8:02x} 0x{BOOT_BASE & 0xFF:02x}")
    sess.cmd(f"set mem rom 0x{APP_VECTOR:x} 0x02 0x{target >> 8:02x} 0x{target & 0xFF:02x}")

    # Read the patched ROM back: the session must hold exactly that image.
    want = dict(boot)
    want.update({0: 0x02, 1: BOOT_BASE >> 8, 2: BOOT_BASE & 0xFF,
                 APP_VECTOR: 0x02, APP_VECTOR + 1: target >> 8, APP_VECTOR + 2: target & 0xFF})
    got = rom_bytes(sess, 0x0000, 0x0002) + rom_bytes(sess, APP_VECTOR, 0xFFFF)
    addrs = [0, 1, 2] + list(range(APP_VECTOR, 0x10000))
    bad = [a for a, v in zip(addrs, got) if a in want and v != want[a]]
    if bad:
        raise AssertionError(f"combined image not as written at {', '.join(f'0x{a:04X}' for a in bad[:8])}")
    return target


def rom_bytes(sess, start, end):
    """ROM start..end as a list (None where the dump has no cell)."""
    out = sess.cmd(f"dump rom 0x{start:x} 0x{end:x}")
    cells = {}
    for m in re.finditer(r"^0x([0-9a-fA-F]+)\s+((?:[0-9a-fA-F]{2} )+)", out, re.M):
        base = int(m.group(1), 16)
        for i, b in enumerate(m.group(2).split()):
            cells[base + i] = int(b, 16)
    return [cells.get(a) for a in range(start, end + 1)]


class TestK530StockBoot(unittest.TestCase):
    """The stock bootloader and one application image in one simulator
    session per class. `firmware` is the image under test; test_k530_minimal
    subclasses this class for the `minimal` image."""

    firmware = FIRMWARE

    @classmethod
    def setUpClass(cls):
        if not STOCK_BOOTLOADER:
            raise unittest.SkipTest("SMK_STOCK_BOOTLOADER not set (path to the stock K530 Pro bootloader .hex)")
        if not Path(STOCK_BOOTLOADER).exists():
            raise FileNotFoundError(f"SMK_STOCK_BOOTLOADER={STOCK_BOOTLOADER}: no such file")
        if cls.firmware is None:
            # SMK_STOCK_BOOTLOADER set is an explicit request to run these
            # tests: a missing image fails, it never skips.
            raise FileNotFoundError(f"{cls.__name__}: SMK_STOCK_BOOTLOADER is set but its redragon-k530-pro "
                                    "image is not built (meson compile -C build redragon-k530-pro_<layout>_smk.hex)")
        reason = Sim(firmware=cls.firmware).available()
        if reason:
            raise unittest.SkipTest(reason)
        cls.kb = K530Sim(firmware=cls.firmware)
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
        # The hand-over state the app starts from (re/NOTES.md "Cold boot"):
        # 24 MHz RC, regulator and PLL off, EA = 0, SP = 0x70.
        h = self.handover
        self.assertEqual(h[CLKCON], HFON | FS)
        self.assertEqual(h[REGCON] & REGCON_ENABLE, 0)
        self.assertEqual(h[PLLCON] & PLLON, 0)
        self.assertEqual(h[IEN0] & EA, 0)
        self.assertEqual(h[SP], 0x70)

    def test_cold_boot_app_starts_clock(self):
        """From that hand-over state, the app's own init turns the regulator
        and PLL on and moves the system clock to the PLL."""
        post_init = find_post_init(self.kb.sym, self.firmware)
        self.assertEqual(self.power_on(until=(ISP_LOOP, post_init)), [APP_VECTOR, self.kb.sym["main"], post_init])
        self.assert_clock_on("after init() from the stock hand-over")

    def test_key_held_reaches_isp_loop(self):
        """Esc held: the app passes the ISP entry, which accepts the key A/B
        (no restart through 0xEFFB) and reaches boot_isp_loop."""
        self.assertEqual(self.power_on([ESC]), [APP_VECTOR, ISP_ENTRY, ISP_LOOP])

    def test_isp_loop_sees_clock(self):
        """At boot_isp_loop the regulator and PLL the app started are still on:
        the stock entry does not touch them and needs them for USB."""
        self.assertEqual(self.power_on([ESC]), [APP_VECTOR, ISP_ENTRY, ISP_LOOP])
        self.assert_clock_on("at 0xFC03")
        self.assertEqual(self.kb.get_sfr(IEN0) & EA, 0, "EA must be clear in the ISP loop")
        self.assertEqual(self.kb.get_sfr(SP), 0x70 + 2, "SP: the entry's 0x70 plus the lcall to 0xFC03")

    def test_report5_reaches_isp_loop(self):
        """Boot the app through the bootloader, then the host sends feature
        report 5 [05 75]: usb_task() jumps to the ISP entry and the stock
        bootloader reaches boot_isp_loop."""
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
        self.assert_clock_on("at 0xFC03 after report 5")


if __name__ == "__main__":
    unittest.main()

#!/usr/bin/env python3
"""Redragon K656 Pro: USB identity, ISP report, and the column, row, radio,
PWM and boost pins of the `minimal` image, driven through the patched uCsim
simulator. Keys are checked on the board.

Run from the repo root (inside `nix develop`, after building firmware):

    meson compile -C build redragon-k656-pro_minimal_smk.hex
    python3 -m unittest discover -s tests -p test_k656_boot.py

Override the firmware with SMK_K656_FIRMWARE. It may also be the `ledwalk` image
(its safety tests before a flash).
"""

import unittest

from sim import Sim, find_board_firmware, get_descriptor, DESC_DEVICE, DESC_STRING
from devices import K656Sim, K656_COL_PIN, P0, P1, P2, P3, P7, PORT_CR

FIRMWARE = find_board_firmware("redragon-k656-pro", "minimal")
SIM = Sim(firmware=FIRMWARE) if FIRMWARE else None

P0CR, P4CR, P7CR = 0xE1, 0xE5, 0xD1
P0PCR, P4PCR, P7PCR = 0xE9, 0xED, 0xD9
BOOST = 0x40   # P7.6

# BK3632 lines: MOT P0.2, MISO P0.3, MOSI P0.4; ACK P4.1, SCK P4.7; CS P7.5.
RADIO_PINS = ((P0CR, P0PCR, 0x1C), (P4CR, P4PCR, 0x82), (P7CR, P7PCR, 0x20))

# All 21 column pins: the 19 key columns and the two LED-only ones.
ALL_COL_PIN = {**K656_COL_PIN, 19: (P0, 6), 20: (P0, 7)}


def setUpModule():
    if FIRMWARE is None:
        raise unittest.SkipTest("no redragon-k656-pro firmware .hex "
                                "(build it: meson compile -C build redragon-k656-pro_minimal_smk.hex)")
    reason = SIM.available()
    if reason:
        raise unittest.SkipTest(reason)


class K656Case(unittest.TestCase):
    """One simulator session per test class; each test starts from a fresh
    boot, all keys up."""

    @classmethod
    def setUpClass(cls):
        cls.kb = K656Sim(firmware=FIRMWARE)

    @classmethod
    def tearDownClass(cls):
        cls.kb.close()

    def setUp(self):
        self.boot()

    def boot(self):
        kb = self.kb
        kb.matrix = kb.new_matrix()
        kb.set_pin(P7, 0xFF)
        kb.set_cable(True)
        kb.set_switch(1, 1)
        kb.boot()
        kb.mark_usb_configured()
        kb.clear_log()

    def stop_after_user_init(self):
        """Reset and run to the end of user_init(): init() calls matrix_init()
        right after it."""
        kb = self.kb
        at = kb._a("matrix_init")
        kb.cmd("delete")
        kb.cmd("reset")
        kb.brk(at)
        self.assertEqual(kb.stopped_at(kb.run()), at)
        kb.cmd("delete")

    def scans(self, n, at_read):
        """n full scans. `at_read(i)` runs at every row read."""
        kb = self.kb
        rr = kb._a("user_matrix_read_rows")
        kb.cmd("delete")
        kb.brk(rr)
        for i in range(n * kb.SCAN_READS):
            self.assertEqual(kb.stopped_at(kb.run()), rr)
            kb.matrix.inject(kb)
            at_read(i)
        kb.cmd("delete")


class TestK656Identity(unittest.TestCase):
    def test_device_descriptor_ids(self):
        desc = SIM.reassemble(SIM.control_in(get_descriptor(DESC_DEVICE)))
        self.assertEqual(desc[8:12], [0x8A, 0x25, 0x49, 0x00],
                         f"VID 258a / PID 0049 expected; descriptor {desc}")

    def test_strings(self):
        """scripts/flash.sh tells the K530 and the K656 apart by these."""
        desc = SIM.reassemble(SIM.control_in(get_descriptor(DESC_DEVICE)))
        for index, text in ((desc[14], "SMK"), (desc[15], "K656 Pro SMK")):
            with self.subTest(text=text):
                got = SIM.reassemble(SIM.control_in(get_descriptor(DESC_STRING, index=index, length=255)))
                self.assertEqual(got[:2], [2 + 2 * len(text), DESC_STRING])
                self.assertEqual(bytes(got[2:]).decode("utf-16-le"), text)


class TestK656Isp(unittest.TestCase):
    def test_isp_report_jumps(self):
        out = SIM.trigger_isp_jump()
        self.assertEqual(SIM.stopped_at(out), SIM.ISP_BOOTLOADER, out)
        self.assertEqual(SIM.acc(out), SIM.ISP_MAGIC_ACC)
        self.assertEqual(SIM.reg_b(out), SIM.ISP_MAGIC_B)

    def test_isp_wrong_payload_no_jump(self):
        """[05 00] instead of [05 75]: usb_task() returns onto the NOP sled."""
        out = SIM.trigger_isp_jump(confirm=(0x05, 0x00))
        self.assertNotEqual(SIM.stopped_at(out), SIM.ISP_BOOTLOADER, "a wrong payload must not jump")
        self.assertEqual(SIM.stopped_at(out), SIM.SLED_END, out)
        self.assertNotEqual(SIM.acc(out), SIM.ISP_MAGIC_ACC, "isp_jump()'s A = 0x5A must not have run")


class TestK656Power(K656Case):
    def boost(self):
        self.assertEqual(self.kb.get_sfr(P7CR) & BOOST, BOOST, "P7.6 must be an output")
        return self.kb.get_sfr(P7) & BOOST

    def test_boost_follows_cable(self):
        kb = self.kb
        kb.run_main_loops(3)
        self.assertEqual(self.boost(), 0, "cable in: P7.6 low")
        kb.set_cable(False)
        kb.run_main_loops(3)
        self.assertEqual(self.boost(), BOOST, "no cable: P7.6 high")
        kb.set_cable(True)
        kb.run_main_loops(3)
        self.assertEqual(self.boost(), 0, "cable back: P7.6 low")


class TestK656ColumnPins(K656Case):
    def low_columns(self):
        """The columns driven low; every column pin must be an output."""
        ports = {p for p, _ in ALL_COL_PIN.values()}
        latch = {p: self.kb.get_sfr(p) for p in ports}   # an output bit reads its latch
        out = {p: self.kb.get_sfr(PORT_CR[p]) for p in ports}
        self.assertEqual([c for c, (p, b) in ALL_COL_PIN.items() if not out[p] & (1 << b)], [],
                         "columns that are not outputs")
        return [c for c, (p, b) in ALL_COL_PIN.items() if not latch[p] & (1 << b)]

    def test_one_column_low(self):
        """As stock: all 21 column pins are outputs and idle high; at each row
        read only the scanned key column is low (never 19 or 20)."""
        self.stop_after_user_init()
        self.assertEqual(self.low_columns(), [], "after user_init()")

        def at_read(i):
            self.assertEqual(self.low_columns(), [i // 2 % 19], f"row read {i}")
        self.boot()
        self.scans(2, at_read)


class TestK656RadioPins(K656Case):
    def assert_inputs(self, _read=None):
        for cr, pcr, mask in RADIO_PINS:
            self.assertEqual(self.kb.get_sfr(cr) & mask, 0, f"radio pin is an output (0x{cr:02x})")
            self.assertEqual(self.kb.get_sfr(pcr) & mask, 0, f"radio pin has a pull-up (0x{pcr:02x})")

    def test_never_outputs(self):
        """Stock's state between radio frames, for the whole run: inputs
        without pull-up. (Their latches are not visible while they are inputs.)"""
        self.stop_after_user_init()
        self.assertEqual(self.kb.get_sfr(P7CR) & BOOST, BOOST, "user_init() must have run")
        self.assert_inputs()
        self.boot()
        self.scans(3, self.assert_inputs)


class TestK656RowPullups(K656Case):
    """The simulator idles an input high whatever its pull-up register says,
    so a wrong pull-up mask would not show in a key scan here and float the rows
    on the board."""

    ROW_PULLUPS = ((0xD9, 0x0F), (0xEE, 0x18))   # P7PCR rows 0-3, P5PCR rows 4-5

    def assert_row_pullups_on(self, where):
        for pcr, mask in self.ROW_PULLUPS:
            self.assertEqual(self.kb.get_sfr(pcr) & mask, mask, f"{where}: row pull-ups (0x{pcr:02x}) off")

    def test_on_at_every_row_read(self):
        kb = self.kb
        early, after_user_init = kb.sym.get("early_isp_read_rows"), kb._a("matrix_init")
        self.assertIsNotNone(early, "no early_isp_read_rows: power-on ISP escape missing")
        kb.cmd("delete")
        kb.cmd("reset")
        kb.brk(early)
        kb.brk(after_user_init)
        early_reads = 0
        while (pc := kb.stopped_at(kb.run())) == early:
            early_reads += 1
            self.assert_row_pullups_on(f"escape check, read {early_reads}")
        self.assertEqual(early_reads, 16)
        self.assertEqual(pc, after_user_init)
        self.assert_row_pullups_on("after user_init()")
        self.scans(3, lambda i: self.assert_row_pullups_on(f"scan, row read {i}"))


class TestK656PwmPins(K656Case):
    """An LED lights when its PWM pin is high while its column is low, so none
    of the 18 PWM pins may ever be driven high."""

    # PWM00-05, 10-15, 20-25, 30-33 in XDATA; PWM40-42 in SFR space.
    PWM_CON_XRAM, PWM_CON_SFR = (0xFF80, 22), (0xDA, 0xDB, 0xDC)
    PWM_SS = 0x08   # the pin is a PWM output

    def set_pwm_con(self, n, value):
        """Write the first n of the 25 PWMxyCON registers."""
        base, in_xram = self.PWM_CON_XRAM
        for i in range(min(n, in_xram)):
            self.kb.cmd("set mem xram 0x%x 0x%02x" % (base + i, value))
        for addr in self.PWM_CON_SFR[:max(0, n - in_xram)]:
            self.kb.set_sfr(addr, value)

    def assert_pwm_pins_not_high(self, where):
        kb = self.kb
        for port in (P1, P2, P3):
            high = kb.get_sfr(port) & kb.get_sfr(PORT_CR[port]) & 0x3F
            self.assertEqual(high, 0, f"{where}: PWM pins 0x{high:02x} of port 0x{port:02x} driven high")
        cons = kb.get_xram(*self.PWM_CON_XRAM) + [kb.get_sfr(a) for a in self.PWM_CON_SFR]
        self.assertEqual(len(cons), 25)
        self.assertEqual([c for c in cons if c & self.PWM_SS], [], f"{where}: PWM output on")

    def test_never_driven_high(self):
        """From reset: during the escape check, after user_init() and in the
        key scans. P3's latch is set to 0xFF at main: crt0's data init writes
        SFR 0xA0 (the classic 8051 P2), so it can hold anything there. The
        PWM registers start at 0, the chip's reset value (the simulator's XDATA
        is random); from main on, the 18 LED channels hold 0xFF, so
        user_init() must clear them before it makes the pins outputs."""
        kb = self.kb
        early, main = kb.sym.get("early_isp_read_rows"), kb._a("main")
        self.assertIsNotNone(early, "no early_isp_read_rows: power-on ISP escape missing")
        after_user_init = kb._a("matrix_init")
        kb.cmd("delete")
        kb.cmd("reset")
        self.set_pwm_con(25, 0x00)
        for addr in (early, main, after_user_init):
            kb.brk(addr)
        early_reads = 0
        while (pc := kb.stopped_at(kb.run())) == early:
            early_reads += 1
            self.assert_pwm_pins_not_high(f"escape check, read {early_reads}")
        self.assertEqual(early_reads, 16)
        self.assertEqual(pc, main)
        self.assert_pwm_pins_not_high("at main")
        kb.set_sfr(P3, 0xFF)
        self.set_pwm_con(18, 0xFF)
        self.assertEqual(kb.stopped_at(kb.run()), after_user_init)
        self.assert_pwm_pins_not_high("after user_init()")
        for port in (P1, P2, P3):
            self.assertEqual(kb.get_sfr(PORT_CR[port]) & 0x3F, 0x3F, "the PWM pins must be outputs")
        if "timer_ticks" in kb.sym:
            return   # `default`: the PWM runs free from here on (test_k656_default_leds)
        self.scans(3, lambda i: self.assert_pwm_pins_not_high(f"scan, row read {i}"))


if __name__ == "__main__":
    unittest.main()

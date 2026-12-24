#!/usr/bin/env python3
"""Redragon K656 Pro: the LED walk image (layout `ledwalk`), driven through the
patched uCsim simulator. Only the PWM duty limits the LED current in this
keyboard, so these tests check the duties, the columns and the way back to the
bootloader. The walk itself is checked by eye on the keyboard.

Run from the repo root (inside `nix develop`, after building firmware):

    meson compile -C build redragon-k656-pro_ledwalk_smk.hex
    python3 -m unittest discover -s tests -p test_k656_leds.py -v

Override the image with SMK_K656_LEDWALK_FIRMWARE. Keys are (col, row).
"""

import unittest

from sim import Sim, find_board_firmware
from devices import K656Sim, K656_COL_PIN, P0, PORT_CR
from test_k530_leds import return_site

FIRMWARE = find_board_firmware("redragon-k656-pro", "ledwalk")

PERIOD, PULSE = 1080, 30   # PWM counts
PWM_EN, PWM_MOD, PWM_SS = 0x80, 0x10, 0x08

# PWM0-2: 6 channels each, channel i = 6 * group + n (sh68f90.h).
CON, PERDL, PERDH = 0xFF80, 0xFF98, 0xFF9C
DUTY1L, DUTY1H, DUTY2L, DUTY2H = 0xFFA0, 0xFFB8, 0xFFD0, 0xFFE8
RED = {0, 3, 6, 9, 12, 15}   # PWM00, 03, 10, 13, 20, 23
ROW0_RED = 12                # PWM20

COLUMNS = {**K656_COL_PIN, 19: (P0, 6), 20: (P0, 7)}

ESC, ENTER, SPACE, KEY_1, KEY_A = (0, 0), (13, 3), (5, 5), (1, 1), (1, 3)

REGS = "dump sfr 0x80 0xff;dump xram 0xff80 0xffff"


def setUpModule():
    if FIRMWARE is None:
        raise unittest.SkipTest("no redragon-k656-pro ledwalk firmware .hex "
                                "(build it: meson compile -C build redragon-k656-pro_ledwalk_smk.hex)")
    reason = Sim(firmware=FIRMWARE).available()
    if reason:
        raise unittest.SkipTest(reason)


def columns_low(regs):
    """The columns driven low (output, latch 0)."""
    return {c for c, (port, bit) in COLUMNS.items() if regs[PORT_CR[port]] >> bit & 1 and not regs[port] >> bit & 1}


def pwm_on(regs):
    """The channels whose control byte runs the group or drives the pin."""
    return [i for i in range(18) if regs[CON + i] & (PWM_EN | PWM_SS)]


class TestK656Leds(unittest.TestCase):
    """setUp: a fresh boot, one LED lit (column 0, row 0, red)."""

    @classmethod
    def setUpClass(cls):
        cls.kb = K656Sim(firmware=FIRMWARE)

    @classmethod
    def tearDownClass(cls):
        cls.kb.close()

    def setUp(self):
        self.kb.matrix = self.kb.new_matrix()
        self.kb.boot()
        self.kb.mark_usb_configured()
        self.kb.clear_log()

    def tap(self, key):
        self.kb.matrix.press(*key)
        self.kb.drive()
        self.kb.matrix.clear()
        self.kb.drive()

    def regs_at(self, addr, n):
        """The registers at each of n stops at `addr`."""
        kb = self.kb
        kb.batch(["delete", "break 0x%x" % addr])
        stops = []
        for _ in range(n):
            self.assertEqual(kb.stopped_at(kb.run()), addr)
            stops.append(kb.parse_dump("".join(kb.cmd(c) for c in REGS.split(";"))))
        kb.cmd("delete")
        return stops

    def pwm_starts(self, n):
        """The registers at n PWM starts: the return from each LED slot."""
        return self.regs_at(return_site(self.kb, "indicators_update_step"), n)

    def modes(self):
        """(name, channels that are lit) of one LED, then of all LEDs in red."""
        yield "one LED", {ROW0_RED}
        self.tap(KEY_1)
        yield "all red", RED

    def test_duty_limit(self):
        for mode, want in self.modes():
            for i, regs in enumerate(self.pwm_starts(25)):
                where = f"{mode}, PWM start {i}"
                self.assertEqual([regs[PERDL + g] | regs[PERDH + g] << 8 for g in range(3)], [PERIOD] * 3, where)
                self.assertEqual([c for c in range(18) if regs[CON + c] & PWM_MOD], [], f"{where}: inverted output")
                lit = set()
                for c in range(18):
                    self.assertEqual((regs[DUTY1H + c], regs[DUTY2H + c]), (0, 0), f"{where}, channel {c}: high bytes")
                    start, end = regs[DUTY1L + c], regs[DUTY2L + c]
                    self.assertGreaterEqual(end, start, f"{where}, channel {c}: DUTY2 < DUTY1")
                    self.assertLessEqual(end - start, PULSE, f"{where}, channel {c}: pulse too long")
                    if end > start:
                        lit.add(c)
                self.assertEqual(lit, want, f"{where}: lit channels")

    def test_one_column_while_pwm_on(self):
        for mode, _ in self.modes():
            for i, regs in enumerate(self.pwm_starts(25)):
                self.assertEqual(len(pwm_on(regs)), 18, f"{mode}, PWM start {i}")
                self.assertEqual(len(columns_low(regs)), 1, f"{mode}, PWM start {i}: columns {columns_low(regs)} low")
            for i, regs in enumerate(self.regs_at(self.kb._a("user_matrix_read_rows"), 3 * self.kb.SCAN_READS)):
                self.assertEqual(pwm_on(regs), [], f"{mode}, row read {i}: PWM on during the key scan")
                self.assertLessEqual(len(columns_low(regs)), 1, f"{mode}, row read {i}")

    def test_keys_still_work(self):
        self.tap(KEY_A)
        self.assertEqual(self.kb.ep1_reports(), [[0, 0, 0x04, 0, 0, 0, 0, 0], [0] * 8])
        for key, want in ((ESC, "isp"), (ENTER, "isp"), (SPACE, "app")):
            with self.subTest(power_on=key):
                self.assertEqual(self.kb.power_on([key]), want)


if __name__ == "__main__":
    unittest.main()

#!/usr/bin/env python3
"""Redragon K656 Pro, `default` image: LED current safety of the multiplex.

Only the PWM duty limits the LED current on this keyboard (an LED is on while
its column is low and its PWM pin is high). These tests check what eyes cannot:
the pulse of each slot, one column at a time, the slot end, the key scan, the
radio frames (tick held off) and the ISP entry. Colours, keys and indicator
patterns are checked on the board.

    meson compile -C build redragon-k656-pro_default_smk.hex
    python3 -m unittest test_k656_default_leds        (from tests/)

Override the image with SMK_K656_FIRMWARE.
"""

import os
import re
import unittest

from sim import Sim, find_board_firmware, set_report_isp_setup
from devices import K656Sim, K656_COL_PIN, P0, P1, P2, P3, P7, PORT_CR
from test_k530_leds import return_site

FIRMWARE = os.environ.get("SMK_K656_FIRMWARE") or find_board_firmware("redragon-k656-pro", "default")

PERIOD = 2047                 # indicators.c LED_PERIOD
KEY_MAX, IND_VALUE = 1020, 1024
SLOT_RELOAD = 0x10000 - 360   # Timer 2: 180 us from the PWM start
PWM_EN, PWM_MOD, PWM_SS = 0x80, 0x10, 0x08
CON, PERDL, PERDH = 0xFF80, 0xFF98, 0xFF9C
DUTY1L, DUTY1H, DUTY2L, DUTY2H = 0xFFA0, 0xFFB8, 0xFFD0, 0xFFE8
RCAP2L, RCAP2H, IEN0, ET2 = 0xCA, 0xCB, 0xA8, 0x20
# Stock DUTY1 per channel 0-17 (PWM00-05, 10-15, 20-25).
START = [0x35, 0x36, 0x37, 0x32, 0x33, 0x34, 0x2C, 0x2D, 0x2E, 0x2F, 0x30, 0x31,
         0x26, 0x27, 0x28, 0x29, 0x2A, 0x2B]
# Indicator channels: c4 R5 = PWM00-02, c14 R2 = PWM10-12, c14 R3 = PWM13-15.
IND_CHANNELS = {4: {0, 1, 2}, 14: {6, 7, 8, 9, 10, 11}}

COLUMNS = {**K656_COL_PIN, 19: (P0, 6), 20: (P0, 7)}
SLOTS = 19
# Instructions from the tick entry to the columns going high: at most 5 clocks
# each at 24 MHz, 150 = 31 us. The next pulse would start 347 us after the PWM
# start, the slot ends 180 us after it.
MAX_INST_TO_DARK = 150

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


def pwm_pins_high(regs):
    return [p for p in (P1, P2, P3) if regs[p] & regs[PORT_CR[p]] & 0x3F]


class TestK656DefaultLeds(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.kb = K656Sim(firmware=FIRMWARE)

    @classmethod
    def tearDownClass(cls):
        cls.kb.close()

    def setUp(self):
        kb = self.kb
        kb.matrix = kb.new_matrix()
        kb.set_pin(P7, 0xFF)
        kb.set_cable(True)
        kb.set_switch(1, 1)
        kb.boot()
        kb.mark_usb_configured()

    def regs(self):
        kb = self.kb
        return kb.parse_dump("".join(kb.cmd(c) for c in REGS.split(";")))

    def regs_at(self, addr, n):
        kb = self.kb
        kb.batch(["delete", "break 0x%x" % addr])
        stops = []
        for _ in range(n):
            self.assertEqual(kb.stopped_at(kb.run()), addr)
            stops.append(self.regs())
        kb.cmd("delete")
        return stops

    def set_key_values(self, r, g, b):
        a = self.kb._a("k656_key_val")
        self.kb.cmd("set mem xram 0x%x %s" % (a, " ".join("0x%02x 0x%02x" % (v & 0xFF, v >> 8) for v in (r, g, b))))

    def check_pwm_start(self, regs, where, key_want):
        self.assertEqual([regs[PERDL + g] | regs[PERDH + g] << 8 for g in range(3)], [PERIOD] * 3, where)
        self.assertEqual([c for c in range(18) if regs[CON + c] & PWM_MOD], [], f"{where}: inverted output")
        self.assertEqual(len(pwm_on(regs)), 18, where)
        low = columns_low(regs)
        self.assertEqual(len(low), 1, f"{where}: columns {low} low")
        col = low.pop()
        self.assertLess(col, SLOTS, where)
        self.assertEqual(regs[RCAP2L] | regs[RCAP2H] << 8, SLOT_RELOAD, f"{where}: slot length")
        for c in range(18):
            d1 = regs[DUTY1L + c] | regs[DUTY1H + c] << 8
            d2 = regs[DUTY2L + c] | regs[DUTY2H + c] << 8
            self.assertEqual(d1, START[c], f"{where}, channel {c}: DUTY1")
            v = d2 - d1
            limit = IND_VALUE if c in IND_CHANNELS.get(col, ()) else KEY_MAX
            self.assertTrue(0 <= v <= limit, f"{where}, column {col}, channel {c}: value {v}")
            if c not in IND_CHANNELS.get(col, ()) and v:
                self.assertIn(v, key_want, f"{where}, column {col}, channel {c}")
        return col

    def test_pulse_per_slot(self):
        """Each PWM start: stock DUTY1, one pulse of at most 1020 (keys) or
        1024 (indicators) counts in a 2047 period, one column low, every
        column 0-18 in one frame. Also with key values out of range (> 1020
        must give a dark key, never a longer pulse)."""
        site = return_site(self.kb, "indicators_update_step")
        for name, vals, want in (("level 4", (1020, 1020, 1020), {1020}),
                                 ("out of range", (1021, 0xFFFF, 1020), {1020})):
            self.set_key_values(*vals)
            cols = [self.check_pwm_start(r, f"{name}, start {i}", want) for i, r in enumerate(self.regs_at(site, 2 * SLOTS))]
            self.assertEqual(set(cols), set(range(SLOTS)), name)

    def test_slot_end(self):
        """After each PWM start the next tick sets every column high within
        MAX_INST_TO_DARK instructions of its entry (LED slot or key scan)."""
        kb = self.kb
        site = return_site(kb, "indicators_update_step")
        tick, dark = kb._a("systick_interrupt_handler"), kb._a("user_matrix_cols_deselect_all")
        for i in range(2 * SLOTS):
            kb.batch(["delete", "break 0x%x" % site])
            self.assertEqual(kb.stopped_at(kb.run()), site)
            kb.batch(["delete", "break 0x%x" % tick])
            self.assertEqual(kb.stopped_at(kb.run()), tick)
            n0 = self.inst()
            kb.batch(["delete", "break 0x%x" % dark])
            self.assertEqual(kb.stopped_at(kb.run()), dark)
            self.assertLessEqual(self.inst() - n0, MAX_INST_TO_DARK, f"slot {i}")
        kb.cmd("delete")

    def inst(self):
        return int(re.search(r"Inst= (\d+)", self.kb.cmd("state")).group(1))

    def test_key_scan_dark(self):
        """Every row read of the key scan: PWM off, at most the scanned column low."""
        for i, regs in enumerate(self.regs_at(self.kb._a("user_matrix_read_rows"), 3 * self.kb.SCAN_READS)):
            self.assertEqual(pwm_on(regs), [], f"row read {i}: PWM on")
            self.assertEqual(pwm_pins_high(regs), [], f"row read {i}")
            self.assertLessEqual(len(columns_low(regs)), 1, f"row read {i}")

    def test_radio_frames_dark(self):
        """While the tick is held off for a radio exchange (ET2 = 0), every
        delay in it runs with the PWM off and all columns high."""
        kb = self.kb
        scans = kb._a("k656_scans")
        kb.cmd("set mem xram 0x%x 0x%02x 0x%02x" % (scans, 1080 & 0xFF, 1080 >> 8))
        kb.batch(["delete", "break 0x%x" % kb._a("delay_us")])
        held = 0
        for i in range(3000):
            self.assertEqual(kb.stopped_at(kb.run()), kb._a("delay_us"))
            if kb.get_sfr(IEN0) & ET2:
                continue
            regs = self.regs()
            self.assertEqual(pwm_on(regs), [], f"delay {i}, tick held off: PWM on")
            self.assertEqual(columns_low(regs), set(), f"delay {i}, tick held off: columns low")
            held += 1
            if held >= 200:
                break
        kb.cmd("delete")
        self.assertGreaterEqual(held, 200, "no radio exchange seen")


class TestK656DefaultIspDark(unittest.TestCase):
    def test_isp_entry_dark(self):
        """Report 5 with a column low and the PWM running: at the bootloader
        entry the PWM is off and every column high."""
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


if __name__ == "__main__":
    unittest.main()

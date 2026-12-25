#!/usr/bin/env python3
"""Redragon K656 Pro, `default` image: brick and LED safety of the idle sleep
(user_sleep.c).

Checks: no power-down with the cable in or in USB mode, a power-down on battery
in wireless after the timeout, no lit LED on the way down and up (all columns are
low in the sleep, so every PWM pin must be low first), and the tick, PWM and
columns running again after a key edge. Keys, radio and current are checked on
the board.

    meson compile -C build redragon-k656-pro_default_smk.hex
    python3 -m unittest test_k656_sleep        (from tests/)

Override the image with SMK_K656_FIRMWARE. Works on release images too: no
module-static symbols. The simulator leaves power-down only by reset, so the
tests stop at the PCON.PD write, step over it and raise INT4 (as test_sleep_core).
The radio task is off (silent radio), the mode is set by hand.
"""

import unittest

import test_k656_default_leds as leds
from test_k656_default_leds import CAP, DUTY1H, DUTY1L, DUTY2H, DUTY2L, EPWM0, IEN1, SLOTS
from devices import P0, P1, P2, P3, P4, P5, P7
from sim import read_intel_hex

setUpModule = leds.setUpModule

P6 = 0xC0
MODE_USB, MODE_24G, MODE_BT = 0, 1, 2
TIMEOUT_S, STEP_TICKS = 180, 1042   # kbdef.h SLEEP_TIMEOUT, TIMER_TICKS(1000)
IEN0, EX4, EXF0, EXF1, IENC = 0xA8, 0x02, 0xB6, 0xE8, 0xBA
PCR = {P0: 0xE9, P1: 0xEA, P2: 0xEB, P3: 0xEC, P4: 0xED, P5: 0xEE, P6: 0xEF, P7: 0xD9}
CR = {P0: 0xE1, P1: 0xE2, P2: 0xE3, P3: 0xE4, P4: 0xE5, P5: 0xE6, P6: 0xE7, P7: 0xD1}
BOOST = 0x40   # P7.6

# Pins at the halt (re/k656/NOTES.md 15): port -> (output low, input with pull-up,
# input without pull-up).
PARKED = {
    P0: (0xE3, 0x00, 0x1C),   # D+/D-, columns 18-20; MOT, MISO, MOSI
    P1: (0x3F, 0x00, 0x00),
    P2: (0x3F, 0x00, 0x00),
    P3: (0x3F, 0x00, 0x00),
    P4: (0x6D, 0x00, 0x92),   # columns 12-16; ACK, cable detect, SCK
    P5: (0xE7, 0x18, 0x00),   # columns 8-11, mode switch; rows 4-5
    P6: (0xFF, 0x00, 0x00),
    P7: (0xD0, 0x0F, 0x20),   # column 17, boost, charge status; rows 0-3; CS
}


class SleepCase(unittest.TestCase):
    def boot(self, mode, cable):
        kb = self.kb = leds.boot_default(self)
        kb.set_cable(cable)
        # conn_mode: the operand of k656_wireless_mode()'s first instruction
        code = read_intel_hex(leds.FIRMWARE)
        a = kb._a("k656_wireless_mode")
        self.assertEqual(code[a], 0x90, "k656_wireless_mode() does not start with mov dptr")
        kb.cmd("set mem xram 0x%x 0x%02x" % (code[a + 1] << 8 | code[a + 2], mode))
        # orl PCON,#PD in power.c
        at = [i for i in code if [code.get(i + n) for n in range(3)] == [0x43, 0x87, 0x02]]
        self.assertEqual(len(at), 1, "one power-down instruction")
        self.halt = at[0]
        self.powerdown = kb._a("power_enter_powerdown")
        kb.run_main_loops(3)

    def idle(self, seconds, stop):
        """`seconds` idle seconds: the time base jumps 1 s per main loop. True if
        `stop` was reached."""
        kb, loop, ticks = self.kb, self.kb._a("kb_update_switches"), self.kb._a("timer_ticks")
        kb.batch(["delete", "break 0x%x" % stop, "break 0x%x" % loop])
        for _ in range(seconds):
            lo, hi = kb.get_xram(ticks, 2)
            t = (lo | hi << 8) + STEP_TICKS & 0xFFFF
            kb.cmd("set mem xram 0x%x 0x%02x 0x%02x" % (ticks, t & 0xFF, t >> 8))
            pc = kb.stopped_at(kb.run())
            if pc == stop:
                kb.cmd("delete")
                return True
            self.assertEqual(pc, loop)
        kb.cmd("delete")
        return False

    def run_to(self, addr):
        kb = self.kb
        self.assertEqual(kb.stopped_at(kb.batch(["delete", "break 0x%x" % addr, "run"])[-1]), addr)
        kb.cmd("delete")

    def return_address(self):
        """At a function's first instruction: where it returns to."""
        kb = self.kb
        sp = kb.get_sfr(0x81)
        lo, hi = kb.get_iram(sp - 1, 2)
        return lo | hi << 8

    def assert_dark(self, regs, where):
        """No LED can be on: no column low, or every PWM off and its pin low."""
        if leds.columns_low(regs):
            self.assertEqual(leds.pwm_on(regs), [], f"{where}: a column low with a PWM on")
            for p in (P1, P2, P3):
                self.assertEqual(regs[p] & regs[CR[p]] & 0x3F, 0, f"{where}: a column low with a PWM pin high")

    def step_dark(self, end, limit=4000):
        """Single steps to `end`, assert_dark() after each one."""
        kb = self.kb
        for n in range(1, limit):
            pc = kb.stopped_at(kb.cmd("step"))
            regs = leds.read_regs(kb)
            self.assert_dark(regs, "step %d at %#x" % (n, pc))
            if pc == end:
                return n
        self.fail("%#x not reached in %d steps" % (end, limit))


class TestK656NoSleep(SleepCase):
    def check(self, mode, cable):
        self.boot(mode, cable)
        self.assertFalse(self.idle(TIMEOUT_S + 20, self.powerdown), "power-down entered")

    def test_cable_in_24g(self):
        self.check(MODE_24G, True)

    def test_cable_in_bluetooth(self):
        self.check(MODE_BT, True)

    def test_usb_mode(self):
        self.check(MODE_USB, False)

    def test_cable_out_starts_the_count_again(self):
        self.boot(MODE_24G, False)
        self.assertFalse(self.idle(TIMEOUT_S - 10, self.powerdown))
        self.kb.set_cable(True)
        self.assertFalse(self.idle(20, self.powerdown), "power-down with the cable in")
        self.kb.set_cable(False)
        self.assertFalse(self.idle(TIMEOUT_S - 5, self.powerdown), "the idle time went on with the cable in")


class TestK656Sleep(SleepCase):
    def to_sleep_task(self):
        """Idle on battery up to sleep_task()'s tick_pause()."""
        self.boot(MODE_24G, False)
        self.assertFalse(self.idle(TIMEOUT_S - 5, self.kb._a("tick_pause")), "sleep before the timeout")
        self.assertTrue(self.idle(10, self.kb._a("tick_pause")), "no sleep at the timeout")

    def to_halt(self):
        self.to_sleep_task()
        self.run_to(self.halt)

    def wake(self):
        """At the halt: step over the PCON.PD write, a key edge raises INT4."""
        self.kb.cmd("pc 0x%x" % (self.halt + 3))
        self.kb.set_sfr(EXF1, 0xFF)

    def test_dark_on_the_way_down(self):
        self.to_sleep_task()
        kb = self.kb
        # PWM and columns off before the radio frame
        self.run_to(kb._a("k656_wireless_sleep_prepare"))
        after = self.return_address()
        regs = leds.read_regs(kb)
        self.assertEqual(leds.columns_low(regs), set())
        self.assertEqual(leds.pwm_on(regs), [])
        self.assertEqual(regs[IEN1] & EPWM0, 0)
        self.run_to(after)
        self.assertGreater(self.step_dark(self.halt), 50)

    def test_parked_pins(self):
        self.to_halt()
        regs = leds.read_regs(self.kb)
        # The simulator's 8051 core has TCON at P5's address and sets TCON.1 (IE0) here
        # by itself, when P4.2 (its INT0 pin) goes low: P5.1, column 9.
        regs[P5] &= ~0x02
        self.assertEqual(leds.columns_low(regs), set(leds.COLUMNS))
        self.assertEqual(leds.pwm_on(regs), [])
        for port, (low, pull, free) in PARKED.items():
            where = "port SFR %#x" % port
            self.assertEqual(regs[CR[port]] & (low | pull | free), low, f"{where}: directions")
            self.assertEqual(regs[port] & regs[CR[port]] & low, 0, f"{where}: an output is high")
            self.assertEqual(regs[PCR[port]] & (low | pull | free), pull, f"{where}: pull-ups")
        self.assertTrue(regs[IEN0] & EX4, "INT4 not armed")
        self.assertTrue(regs[IEN0] & 0x80, "EA off")
        self.assertEqual((regs[IENC], regs[EXF0]), (0xF3, 0xC0), "INT4: six rows, both edges")

    def test_dark_on_the_way_up(self):
        self.to_halt()
        self.wake()
        self.run_to(self.kb._a("user_sleep_wake"))
        self.assert_dark(leds.read_regs(self.kb), "before user_sleep_wake")
        self.assertGreater(self.step_dark(self.kb._a("tick_resume")), 50)

    def test_runs_again_after_a_row_edge(self):
        """The tick, the PWM and the columns as before the sleep, each pulse within
        the cap; then the idle time starts from 0, and a second sleep works."""
        self.to_halt()
        kb = self.kb
        self.wake()
        kb.run_main_loops(2)
        regs = leds.read_regs(kb)
        self.assertEqual(len(leds.pwm_on(regs)), 18, "PWM")
        self.assertTrue(regs[IEN1] & EPWM0, "tick interrupt")
        self.assertFalse(regs[IEN0] & EX4, "INT4 left on")
        self.assertTrue(regs[P7] & BOOST, "boost off on battery")
        for port, bits in ((P5, 0x60), (P7, 0x80)):   # mode switch, charge status
            self.assertEqual(regs[CR[port]] & bits, 0)
            self.assertEqual(regs[PCR[port]] & bits, bits)

        isr, cols = kb._a("pwm_interrupt_handler"), []
        kb.batch(["delete", "break 0x%x" % isr])
        for i in range(2 * SLOTS):
            self.assertEqual(kb.stopped_at(kb.run()), isr)
            regs = leds.read_regs(kb)
            low = leds.columns_low(regs)
            self.assertLessEqual(len(low), 1, f"slot {i}")
            cols += low
            for c in range(18):
                d1 = regs[DUTY1L + c] | regs[DUTY1H + c] << 8
                d2 = regs[DUTY2L + c] | regs[DUTY2H + c] << 8
                self.assertTrue(d1 <= d2 <= d1 + CAP, f"slot {i}, channel {c}: pulse {d1}-{d2}")
        self.assertEqual(set(cols[-SLOTS:]), set(range(SLOTS)))
        kb.run_main_loops(1)

        self.assertFalse(self.idle(TIMEOUT_S - 5, self.powerdown), "slept again too early")
        self.assertTrue(self.idle(10, self.powerdown), "no second sleep")


if __name__ == "__main__":
    unittest.main()

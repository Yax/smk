#!/usr/bin/env python3
"""Redragon K656 Pro, `default` image: LED current safety of the multiplex.

Only the PWM duty limits the LED current on this keyboard (an LED is on while
its column is low and its PWM pin is high). Checks: no pulse longer than the
cap, and everything off at the bootloader entry and at a flash write. Colours, keys, debounce and
radio are checked on the board.

    meson compile -C build redragon-k656-pro_default_smk.hex
    python3 -m unittest test_k656_default_leds        (from tests/)

Override the image with SMK_K656_FIRMWARE.
"""

import os
import unittest

from sim import Sim, find_board_firmware, read_intel_hex, set_report_isp_setup
from devices import K656Sim, K656_COL_PIN, P0, P7, PORT_CR

FIRMWARE = os.environ.get("SMK_K656_FIRMWARE") or find_board_firmware("redragon-k656-pro", "default")

SLOTS = 19        # kbdef.h LED_SLOTS
PERIOD = 1440     # kbdef.h LED_SLOT_PERIOD
CAP = 796         # 796 / (19 x 1440) = 2.91 %, stock's maximum
START_MAX = 89    # DUTY1 of the last channel
PWM_EN, PWM_MOD, PWM_SS = 0x80, 0x10, 0x08
CON, PERDL, PERDH = 0xFF80, 0xFF98, 0xFF9C
DUTY1L, DUTY1H, DUTY2L, DUTY2H = 0xFFA0, 0xFFB8, 0xFFD0, 0xFFE8
FX_HORIZONTAL, FX_SOLID = 1, 3   # smk/led_effect.h
PAINT_LOOPS = 80  # main loops for two whole frames of 114 positions, 4 per loop
IEN1, EPWM0, RSTSTAT = 0xA9, 0x02, 0xB1
IPH1, IPL1 = 0xB5, 0xB9

COLUMNS = {**K656_COL_PIN, 19: (P0, 6), 20: (P0, 7)}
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


def boot_default(case):
    """The image at the main loop: switch in the middle, cable in, radio task off
    (the silent radio of the simulator would block the main loop)."""
    kb = K656Sim(firmware=FIRMWARE)
    case.addCleanup(kb.close)
    kb.matrix = kb.new_matrix()
    kb.set_pin(P7, 0xFF)
    kb.set_cable(True)
    kb.set_switch(1, 1)
    kb.cmd("set mem rom 0x%x 0x22" % kb._a("k656_wireless_task"))   # RET
    kb.boot()
    kb.mark_usb_configured()
    return kb


def call(kb, name, arg):
    """From a stop at kb_update_switches (main loop): run `name`(arg), then go on
    there. Stands in for an LED key."""
    f, back = kb._a(name), kb._a("kb_update_switches")
    kb.cmd("set mem rom 0x9000 0x75 0x82 0x%02x 0x12 0x%02x 0x%02x 0x02 0x%02x 0x%02x"
           % (arg, f >> 8, f & 0xFF, back >> 8, back & 0xFF))   # MOV DPL,#arg; LCALL; LJMP
    kb.cmd("pc 0x9000")


def read_regs(kb):
    return kb.parse_dump("".join(kb.cmd(c) for c in REGS.split(";")))


class TestK656DefaultLedCap(unittest.TestCase):
    def test_duty_cap(self):
        """White at level 4 (the start value), an animated effect at level 4, then
        a brightness out of range: at each PWM0 interrupt the 18 pulses in the
        registers are at most CAP counts of PERIOD and one column at most is
        low. Every column comes once per frame, and the cap is reached."""
        kb = boot_default(self)
        isr = kb._a("pwm_interrupt_handler")
        level = kb._a("user_settings") + 1   # led_brightness

        for name, fx, brightness in (("white, level 4", None, None),
                                     ("horizontal, level 4", FX_HORIZONTAL, 4),
                                     ("solid, level 255", FX_SOLID, 255)):
            if fx is not None:
                kb.cmd("set mem xram 0x%x 0x%02x" % (level, brightness))
                call(kb, "k656_backlight_effect", fx)
                kb.run_main_loops(PAINT_LOOPS)
            kb.batch(["delete", "break 0x%x" % isr])
            cols, longest = [], 0
            for i in range(2 * SLOTS + 2):
                self.assertEqual(kb.stopped_at(kb.run()), isr)
                regs = read_regs(kb)
                where = f"{name}, slot {i}"
                self.assertEqual([regs[PERDL + g] | regs[PERDH + g] << 8 for g in range(3)], [PERIOD] * 3, where)
                self.assertEqual([c for c in range(18) if regs[CON + c] & PWM_MOD], [], f"{where}: inverted output")
                low = columns_low(regs)
                self.assertLessEqual(len(low), 1, f"{where}: columns {low} low")
                cols += low
                for c in range(18):
                    d1 = regs[DUTY1L + c] | regs[DUTY1H + c] << 8
                    d2 = regs[DUTY2L + c] | regs[DUTY2H + c] << 8
                    self.assertTrue(0 < d1 <= START_MAX, f"{where}, channel {c}: DUTY1 {d1}")
                    self.assertTrue(d1 <= d2 <= d1 + CAP, f"{where}, channel {c}: pulse {d1}-{d2}")
                    longest = max(longest, d2 - d1)
            self.assertEqual(set(cols[-SLOTS:]), set(range(SLOTS)), name)
            self.assertEqual(longest, CAP, name)
            kb.run_main_loops(1)   # back to the main loop for the next call()


class TestK656DefaultIspDark(unittest.TestCase):
    def test_isp_entry_dark(self):
        """Report 5 with a column low and the PWM running: at the bootloader
        entry the PWM and its interrupt are off, every column is high, the
        interrupt priorities are back at their reset value and so is the
        watchdog period (the bootloader kicks for that)."""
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
            # the running tick's priorities: PWM0 3 (USB 1 is not needed here)
            f"set mem sfr 0x{IPH1:x} 0x{EPWM0:02x}",
            f"set mem sfr 0x{IPL1:x} 0x{EPWM0:02x}",
            f"set mem rom 0x9000 0x12 0x{sim.USB_TASK >> 8:02x} 0x{sim.USB_TASK & 0xFF:02x}",
            "pc 0x9000",
            f"break 0x{sim.ISP_BOOTLOADER:x}",
            "run",
            "dump sfr 0x80 0xff",
            "dump xram 0xff80 0xff91",
        ]
        out = sim.run(cmds)
        self.assertEqual(sim.stopped_at(out), sim.ISP_BOOTLOADER, out[-2000:])
        # From the last stop on: uCsim's echo of the commands can lose text at a
        # buffer edge (it did with one length of the image path).
        regs = K656Sim.parse_dump(out[out.rindex("Stop at"):])
        self.assertEqual(pwm_on(regs), [], "PWM on at the ISP entry")
        self.assertEqual(columns_low(regs), set(), "a column low at the ISP entry")
        self.assertEqual(regs[IEN1] & EPWM0, 0, "PWM0 interrupt on at the ISP entry")
        self.assertEqual((regs[IPH1], regs[IPL1]), (0, 0), "interrupt priorities at the ISP entry")
        self.assertEqual(regs[RSTSTAT] & 0x07, 0, "watchdog period at the ISP entry")


class TestK656DefaultSettingsSave(unittest.TestCase):
    """The settings record: written only after an LED key and its wait, only in its
    own sector, and with the LEDs off. (The simulator does not run the flash
    operation, so save, power off, load is checked on the board.)"""

    SECTOR = range(0xEC00, 0xEE00)
    IB_CON1, IB_CON5, XPAGE, IB_OFFSET = 0xF2, 0xF6, 0xF7, 0xFB
    ERASE, PROGRAM = 0xE6, 0x6E
    SAVE_TICKS = 5208   # TIMER_TICKS(5000)

    def commit_pc(self):
        """Right after flash.c's ssp_run() has written the last key (mov
        IB_CON5,#0x06): every erase and program passes here. One place only in
        the whole image, or the test fails."""
        code = read_intel_hex(FIRMWARE)
        at = [a for a in code if [code.get(a + i) for i in range(3)] == [0x75, self.IB_CON5, 0x06]]
        self.assertEqual(len(at), 1, "ssp_run commit")
        return at[0] + 3

    def commits(self, kb, loops):
        """Run `loops` main loops; [(op, address)] of the flash commits, each
        checked: inside the settings sector, columns high, PWM and tick off."""
        commit, loop = self.commit_pc(), kb._a("kb_update_switches")
        ops = []
        kb.batch(["delete", "break 0x%x" % commit, "break 0x%x" % loop])
        while loops:
            pc = kb.stopped_at(kb.run())
            if pc == loop:
                loops -= 1
                continue
            self.assertEqual(pc, commit)
            regs = read_regs(kb)
            op, addr = regs[self.IB_CON1], regs[self.XPAGE] << 8 | regs[self.IB_OFFSET]
            where = f"flash op {op:#x} at {addr:#x}"
            self.assertIn(op, (self.ERASE, self.PROGRAM), where)
            self.assertIn(addr, self.SECTOR, where)
            self.assertEqual(columns_low(regs), set(), f"{where}: a column is low")
            self.assertEqual(pwm_on(regs), [], f"{where}: PWM on")
            self.assertEqual(regs[IEN1] & EPWM0, 0, f"{where}: tick interrupt on")
            ops.append((op, addr))
        kb.cmd("delete")
        return ops

    def advance(self, kb, ticks):
        a = kb._a("timer_ticks")
        lo, hi = kb.get_xram(a, 2)
        t = (lo | hi << 8) + ticks & 0xFFFF
        kb.cmd("set mem xram 0x%x 0x%02x 0x%02x" % (a, t & 0xFF, t >> 8))

    def test_no_write_at_boot(self):
        """Empty settings sector: the defaults in RAM, and no flash operation from
        reset on, nor 10 s later."""
        kb = boot_default(self)
        kb.cmd("set mem rom 0x%x 0xff 0xff 0xff 0xff" % self.SECTOR.start)
        commit, loop = self.commit_pc(), kb._a("kb_update_switches")
        out = kb.batch(["delete", "reset", "break 0x%x" % commit, "break 0x%x" % loop, "run"])[-1]
        self.assertEqual(kb.stopped_at(out), loop, "flash operation at boot")
        self.assertEqual(kb.get_xram(kb._a("user_settings"), 4), [FX_SOLID, 4, 2, 15], "defaults")
        self.assertEqual(self.commits(kb, 50), [])
        self.advance(kb, 2 * self.SAVE_TICKS)
        self.assertEqual(self.commits(kb, 50), [])

    def test_load(self):
        """A record in flash is loaded and clamped; one with a wrong sum gives the
        defaults. No flash operation in either case."""
        kb = boot_default(self)
        commit, loop = self.commit_pc(), kb._a("kb_update_switches")
        for payload, bad_sum, want in (([1, 2, 0, 7], 0, [1, 2, 0, 7]),
                                       ([0xFE, 0xFE, 0xFE, 0xFE], 0, [FX_SOLID, 4, 4, 15]),
                                       ([1, 2, 0, 7], 1, [FX_SOLID, 4, 2, 15])):
            payload = payload + [0] * 5   # sizeof(user_settings_t) = 9
            rec = [0x5A, 0xA4, len(payload)] + payload + [sum(payload) + bad_sum & 0xFF]
            kb.cmd("set mem rom 0x%x %s" % (self.SECTOR.start, " ".join("0x%02x" % b for b in rec)))
            out = kb.batch(["delete", "reset", "break 0x%x" % commit, "break 0x%x" % loop, "run"])[-1]
            self.assertEqual(kb.stopped_at(out), loop, "flash operation at boot")
            self.assertEqual(kb.get_xram(kb._a("user_settings"), 4), want)

    def test_save_after_led_key(self):
        kb = boot_default(self)
        call(kb, "k656_backlight_hue", 1)
        self.assertEqual(self.commits(kb, 20), [], "flash operation before the wait is over")
        self.advance(kb, self.SAVE_TICKS)
        ops = self.commits(kb, 20)
        self.assertEqual([a for op, a in ops if op == self.ERASE], [self.SECTOR.start], "one erase")
        self.assertEqual([a for op, a in ops if op == self.PROGRAM],
                         list(range(self.SECTOR.start, self.SECTOR.start + len(ops) - 1)), "one record")
        self.assertGreater(len(ops), 5)
        # the tick runs again; nothing is left to save; a change taken back saves nothing
        self.assertEqual(len(pwm_on(read_regs(kb))), 18, "PWM after the save")
        self.advance(kb, self.SAVE_TICKS)
        self.assertEqual(self.commits(kb, 20), [])
        for up in (1, 0):
            call(kb, "k656_backlight_hue", up)
            kb.run_main_loops(2)
        self.advance(kb, self.SAVE_TICKS)
        self.assertEqual(self.commits(kb, 20), [], "a change taken back")


if __name__ == "__main__":
    unittest.main()

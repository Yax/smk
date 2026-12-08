#!/usr/bin/env python3
"""Redragon K530 Pro wireless idle sleep (user_sleep.c, k530_sleep.h) of the
`default` image (SMK_K530_FIRMWARE), driven through the patched uCsim: RF
sleep after K530_SLEEP_IDLE_S (kbdef.h) in the wireless transport, never in
USB.

Run from tests/ (inside `nix develop`, after building firmware):

    meson compile -C build redragon-k530-pro_default_smk.hex
    python3 -m unittest -v test_k530_sleep

The simulator limits and their workarounds are those of test_sleep_core
(the halt at PCON.PD, INT4 on EXF1 = 0xFF). The model does not raise INT4
from the pin levels: a key wake is EXF1 set by the test.
"""

import re
import unittest
from pathlib import Path

from sim import Sim, find_board_firmware
from devices import K530Sim, P0, P1, P2, P3, P4, P5, P7
from test_sleep_core import SleepSim
from test_k530_wireless import run_scans, sent, keys, EMPTY, Q, W, KC

DEFAULT = find_board_firmware("redragon-k530-pro")

# SFRs (src/sino51lib/sh68f90/sh68f90.h)
P6 = 0xC0
PORTS = {"P0": P0, "P1": P1, "P2": P2, "P3": P3, "P4": P4, "P5": P5, "P6": P6, "P7": P7}
CR = {"P0": 0xE1, "P1": 0xE2, "P2": 0xE3, "P3": 0xE4, "P4": 0xE5, "P5": 0xE6, "P6": 0xE7, "P7": 0xD1}
PCR = {"P0": 0xE9, "P1": 0xEA, "P2": 0xEB, "P3": 0xEC, "P4": 0xED, "P5": 0xEE, "P6": 0xEF, "P7": 0xD9}
IEN0, IEN1, CLKCON, PLLCON, REGCON = 0xA8, 0xA9, 0xB2, 0xBC, 0x8F
EXF0, EXF1, IENC, USBCON = 0xB6, 0xE8, 0xBA, 0x91

EX4 = 0x02
HFON, REGEN = 0x08, 0x01
ENUSB = 0x80

POWER_WAKE_INT4 = 0x01
USER_SLEEP_RF = 1

# kbdef.h pin masks
KB_C = {"P2": 0x3E, "P3": 0x3F, "P5": 0x07}
LED_SINKS = {"P0": 0x1C, "P4": 0x7B, "P5": 0x80, "P6": 0xFF}
ROWS = {"P7": 0x0F, "P5": 0x18}           # rows P7.1-P7.3 + P7.0, P5.3-P5.4
NO_PULLUP_INPUTS = {"P5": 0x60, "P1": 0x01}   # P5.5, P5.6, P1.0
LINK_OUT = {"P0": 0xA0, "P4": 0x80, "P7": 0x10}   # MOT, MOSI, SCK, CS
LINK_IN = {"P0": 0x40, "P4": 0x04}                # MISO, ACK

# k530_sleep_state_t offsets
COUNT, MODE, WAKE, ROWS_REC, PINS = range(5)

# Wireless idle sleep of `default` (kbdef.h): the timeout in LED frames, as the firmware derives it.
KBDEF = Path(__file__).resolve().parent.parent / "src/keyboards/redragon-k530-pro/kbdef.h"


def kbdef_int(name):
    return int(re.search(r"^#define\s+%s\s+(\d+)" % name, KBDEF.read_text(), re.M).group(1))


IDLE_S, FRAME_US = kbdef_int("K530_SLEEP_IDLE_S"), kbdef_int("K530_LED_FRAME_US")
TIMEOUT_FRAMES = (IDLE_S * 1000000 + FRAME_US // 2) // FRAME_US
FLASH_WRITES = ("flash_erase", "flash_program_byte", "flash_program_from", "nvm_save")
LINK_CMDS = (0x01, 0x06, 0x0B, 0x0C)   # link, USB mode, wake, wake nudge
MOT = 0x20                             # P0.5


def setUpModule():
    if DEFAULT is None:
        raise unittest.SkipTest("build redragon-k530-pro_default_smk.hex")
    reason = Sim(firmware=DEFAULT).available()
    if reason:
        raise unittest.SkipTest(reason)


class K530SleepSim(K530Sim, SleepSim):
    """K530Sim (board pins, boot) with the sleep helpers of test_sleep_core."""

    def cfg_addr(self):
        return self.sym_("k530_sleep_cfg")

    def state(self):
        return self.get_xram(self.sym_("k530_sleep_state"), 5)

    def regs(self, addrs):
        return {a: self.get_sfr(a) for a in addrs}

    def ports(self):
        """{(port name, kind): value} for the latch, CR and PCR of P0-P7."""
        keys = [(p, k) for p in PORTS for k in ("L", "CR", "PCR")]
        addr = {"L": PORTS, "CR": CR, "PCR": PCR}
        vals = self.regs([addr[k][p] for p, k in keys])
        return {(p, k): vals[addr[k][p]] for p, k in keys}

    def rf_request(self):
        self.cmd("set mem xram 0x%x 0x00" % self.static("sleep", "activity_seen"))
        self.cmd("set mem xram 0x%x 0x01" % self.static("sleep", "sleep_requested"))


class DefaultCase(unittest.TestCase):
    """The `default` image booted on the K1 2.4G link; wireless unless the
    class sets a cable and SOFs."""
    sof, cable = False, False

    def setUp(self):
        kb = self.kb = K530SleepSim(firmware=DEFAULT)
        kb.matrix.clear()
        kb.set_usb_sof(self.sof)
        kb.set_cable(self.cable)
        kb.set_k1(1, 1)
        kb.boot()
        kb.set_k1(1, 1)
        self.first = sent(run_scans(kb, 1))
        kb.loops(2)   # back at the top of the main loop: no frame cut by the next run

    def tearDown(self):
        self.kb.close()

    def set_inactivity(self, n):
        kb = self.kb
        kb.cmd("set mem xram 0x%x 0x%02x 0x%02x" % (kb.static("sleep", "inactivity"), n & 0xFF, n >> 8))

    def inactivity(self):
        lo, hi = self.kb.get_xram(self.kb.static("sleep", "inactivity"), 2)
        return lo | hi << 8

    def to_sleep(self, scans=60):
        """One LED frame short of the timeout; run scans (keys held) to the halt.
        Returns the frames sent on the way."""
        kb = self.kb
        self.set_inactivity(TIMEOUT_FRAMES - 1)
        f = sent(run_scans(kb, scans, stop=kb.halt, forbid=FLASH_WRITES))
        self.assertEqual(kb.last_stop, kb.halt, "no sleep")
        return f

    def mot_low(self):
        kb = self.kb
        return bool(kb.get_sfr(CR["P0"]) & MOT) and not kb.get_sfr(P0) & MOT

    def wake_to_first_frame(self, scans=40):
        """At the halt: a key edge (EXF1). Runs the wake and the scans one by
        one, checking that MOT stays low until the first frame; returns the
        frames of the scan that sent the first one plus the next 3 slots."""
        kb = self.kb
        kb.wake(EXF1, 0xFF)
        for _ in range(scans):
            f = sent(run_scans(kb, 1, forbid=FLASH_WRITES))
            if f:
                return f + sent(run_scans(kb, 24, forbid=FLASH_WRITES))
            self.assertTrue(self.mot_low(), "MOT not held low before the first frame")
        self.fail("no frame after the wake")


class TestDefaultImage(DefaultCase):
    sof, cable = True, True

    def test_default_usb_never_sleeps(self):
        """USB transport: no sleep, even with the timeout run out."""
        kb = self.kb
        self.assertEqual(kb.get_xram(kb.sym_("wl_transport"))[0], 1)
        self.set_inactivity(TIMEOUT_FRAMES - 1)
        kb.rf_request()
        run_scans(kb, 60, stop=kb.sym_("power_enter_powerdown"))
        self.assertIsNone(kb.last_stop, "power_enter_powerdown reached in USB")
        self.assertLess(self.inactivity(), TIMEOUT_FRAMES)


class TestDefaultWirelessSleep(DefaultCase):
    def test_timeout_53_s(self):
        """TIMEOUT_FRAMES LED frames = 53 s at the frame period of kbdef.h, and the
        firmware sleeps at exactly that count."""
        self.assertAlmostEqual(TIMEOUT_FRAMES * FRAME_US / 1e6, 53.0, delta=0.53)
        kb = self.kb
        self.set_inactivity(TIMEOUT_FRAMES - 3)
        run_scans(kb, 15, stop=kb.halt)     # about one frame
        self.assertIsNone(kb.last_stop, "slept before the timeout")
        self.assertLess(self.inactivity(), TIMEOUT_FRAMES)
        run_scans(kb, 90, stop=kb.halt)
        self.assertEqual(kb.last_stop, kb.halt, "no sleep at the timeout")
        self.assertEqual(self.inactivity(), TIMEOUT_FRAMES)
        self.assertEqual(kb.get_xram(kb.static("user_sleep", "last_mode"))[0], USER_SLEEP_RF)

    def test_idle_sleep_sends_nothing(self):
        self.assertEqual(self.to_sleep(), [])

    def test_held_key_sleeps_after_empty_report(self):
        """A key held past the timeout: the empty key frame, then the sleep, armed
        on both edges of the rows (a held key does not wake it again)."""
        kb = self.kb
        kb.matrix.press(*Q)
        self.assertEqual(sent(run_scans(kb, 20)), [keys(slots=[KC[Q]])])
        self.assertEqual(self.to_sleep(), [EMPTY])
        r = kb.regs([EXF0, IENC, IEN0])
        self.assertEqual(r[EXF0], 0xC0, "INT4 not on both edges")
        self.assertEqual(r[IENC], 0xF3)
        self.assertTrue(r[IEN0] & EX4)

    def test_wake_by_press(self):
        kb = self.kb
        self.to_sleep()
        kb.matrix.press(*W)
        f = self.wake_to_first_frame()
        self.assertEqual(f[0], keys(slots=[KC[W]]))
        self.assertEqual([b for b in f if b[2] in LINK_CMDS], [])
        self.assertEqual(kb.state()[COUNT], 1)
        self.assertEqual(kb.get_xram(kb.sym_("wl_transport"))[0], 2)
        self.assertEqual(kb.get_xram(kb.sym_("wl_link"))[0], 0)

    def test_wake_reads_the_battery(self):
        """After a wake on battery the main loop takes one battery reading
        (indicators.c battery_task): the LPD level lands in bat_last_k, the
        boost is back on, and the key of the wake is still sent."""
        kb = self.kb
        a = kb._a("battery_lpd_below")
        # return LPDSEL >= 5 (the simulator has no detector): VUSB below level 5
        kb.cmd("set mem rom 0x%x 0xe5 0x89 0x24 0xfb 0xe4 0x33 0xf5 0x82 0x22" % a)
        self.assertEqual(kb.get_xram(kb.sym_("bat_last_k"))[0], 16, "the reading of the start on battery (no LPDF: above every level)")
        self.to_sleep()
        kb.matrix.press(*W)
        f = self.wake_to_first_frame()
        self.assertEqual(f[0], keys(slots=[KC[W]]))
        # The test sleeps within the dark time of the start reading (64 LED
        # subframes): the wake reading waits for its end.
        run_scans(kb, 120, forbid=FLASH_WRITES)
        self.assertEqual(kb.get_xram(kb.sym_("bat_last_k"))[0], 5)
        self.assertEqual(kb.get_sfr(0xB3), 0, "LPD left on")
        self.assertTrue(kb.get_sfr(0xF8) & 0x40, "P7.6 high again on battery")

    def test_wake_by_release_of_held_key(self):
        """Q held into the sleep, released in it: the first frame has no key."""
        kb = self.kb
        kb.matrix.press(*Q)
        run_scans(kb, 20)
        self.assertEqual(self.to_sleep(), [EMPTY])
        kb.matrix.release(*Q)
        f = self.wake_to_first_frame()
        self.assertEqual(f[0], EMPTY)
        self.assertEqual([b for b in f if b[2] in LINK_CMDS], [])

    def test_held_key_and_new_key(self):
        """Q held into the sleep, W pressed in it: the first frame has both."""
        kb = self.kb
        kb.matrix.press(*Q)
        run_scans(kb, 20)
        self.to_sleep()
        kb.matrix.press(*W)
        f = self.wake_to_first_frame()
        self.assertEqual(f[0], keys(slots=[KC[Q], KC[W]]))
        self.assertEqual([b for b in f if b[2] in LINK_CMDS], [])


class TestDefaultChargerSleep(DefaultCase):
    cable = True    # cable power without a host (no SOF): wireless transport

    def test_wireless_on_cable_sleeps(self):
        self.assertEqual(self.kb.get_xram(self.kb.sym_("wl_transport"))[0], 2)
        self.to_sleep()


class TestDefaultSleepState(DefaultCase):
    """Entry and wake state of the RF sleep (ported from the bench image's
    tests to `default`)."""

    def test_cfg_defaults(self):
        """k530_sleep_cfg as `default` runs it: RF allowed, both edges, rows +
        P7.0, MOT low after the wake, D+/D- low, K1a pull-up off."""
        kb = self.kb
        self.assertEqual(kb.get_xram(kb.cfg_addr(), 9), [0x02, 1, 0xC0, 0xC0, 1, 0, 1, 1, 1])

    def assert_parked(self, p):
        """Pins at the halt, common to USB and RF sleep (p = ports())."""
        for port, mask in list(KB_C.items()) + list(LED_SINKS.items()):
            with self.subTest(port=port, mask=mask):
                self.assertEqual(p[(port, "CR")] & mask, mask, "%s columns/sinks not outputs" % port)
                self.assertEqual(p[(port, "L")] & mask, 0, "%s columns/sinks not low" % port)
                self.assertEqual(p[(port, "PCR")] & mask, 0, "%s columns/sinks pull-up on" % port)
        for port, mask in ROWS.items():
            self.assertEqual(p[(port, "CR")] & mask, 0, "%s rows not inputs" % port)
            self.assertEqual(p[(port, "PCR")] & mask, mask, "%s rows without pull-up" % port)
        self.assertEqual(p[("P5", "CR")] & 0x60, 0)
        self.assertEqual(p[("P5", "PCR")] & 0x60, 0, "P5.5/P5.6 pull-up on")
        self.assertEqual(p[("P1", "CR")] & 0x01, 0, "P1.0 not an input")
        for port, mask in LINK_OUT.items():
            self.assertEqual(p[(port, "CR")] & mask, 0, "%s link line driven" % port)
            self.assertEqual(p[(port, "PCR")] & mask, 0, "%s link line pull-up on" % port)
        for port, mask in LINK_IN.items():
            self.assertEqual(p[(port, "CR")] & mask, 0, "%s MISO/ACK output" % port)
        self.assertEqual(p[("P7", "CR")] & 0xC0, 0xC0, "P7.6/P7.7 not outputs")
        self.assertEqual(p[("P7", "L")] & 0x40, 0, "P7.6 not 0")
        self.assertEqual(p[("P7", "L")] & 0x80, 0x80, "P7.7 not 1")

    def test_rf_sleep_entry_state(self):
        kb = self.kb
        self.to_sleep()
        r = kb.regs([EXF0, IEN1, USBCON, REGCON, CLKCON, IENC, IEN0])
        self.assertEqual(r[EXF0], 0xC0)
        self.assertEqual(r[IEN1], 0x00)
        self.assertFalse(r[USBCON] & ENUSB)
        self.assertFalse(r[REGCON] & REGEN)
        self.assertFalse(r[CLKCON] & HFON)
        self.assertEqual(r[IENC], 0xF3)
        self.assertTrue(r[IEN0] & EX4)
        p = kb.ports()
        self.assert_parked(p)
        self.assertEqual(p[("P1", "PCR")] & 0x01, 0, "P1.0 pull-up on (k1a_pullup_off 1)")
        self.assertEqual(p[("P0", "CR")] & 0x03, 0x03, "D+/D- not outputs")
        self.assertEqual(p[("P0", "L")] & 0x03, 0x00, "D+/D- not low")

    def test_state_record_and_interrupts_after_wake(self):
        """After a key wake: the wake record (count, RF, INT4), EX4 off and
        IEN1 back to its boot value."""
        kb = self.kb
        ien1 = kb.get_sfr(IEN1)
        self.to_sleep()
        kb.matrix.press(*W)
        self.wake_to_first_frame()
        s = kb.state()
        self.assertEqual(s[COUNT], 1)
        self.assertEqual(s[MODE], USER_SLEEP_RF)
        self.assertEqual(s[WAKE], POWER_WAKE_INT4)
        self.assertFalse(kb.get_sfr(IEN0) & EX4, "EX4 left on")
        self.assertEqual(kb.get_sfr(IEN1), ien1, "IEN1 not restored")


if __name__ == "__main__":
    unittest.main()

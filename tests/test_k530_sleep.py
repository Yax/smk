#!/usr/bin/env python3
"""Redragon K530 Pro sleep hooks (user_sleep.c, k530_sleep.h) and the BK3632
transmit-only wake frames, driven through the patched uCsim.

Images: `rfbridge` (SMK_K530_RFBRIDGE_FIRMWARE) has the hooks built in with
every sleep off (allow = 0); the tests arm them by writing k530_sleep_cfg in
XRAM. `default` (SMK_K530_FIRMWARE) has the wireless idle sleep only: RF sleep
after K530_SLEEP_IDLE_S (kbdef.h) in the wireless transport, never in USB.

Run from tests/ (inside `nix develop`, after building firmware):

    meson compile -C build redragon-k530-pro_rfbridge_smk.hex redragon-k530-pro_default_smk.hex
    python3 -m unittest -v test_k530_sleep

USB sleep: the device is marked configured and a SUSPIF reaches the USB
vector. RF sleep: allow = FORCE_RF | ALLOW_RF and sleep_requested set by
hand (the rfbridge image runs no tick, so nothing else requests it).
The simulator limits and their workarounds are those of test_sleep_core
(the halt at PCON.PD, SUSPIF/RESMIF with a setup packet, INT4 on EXF1 = 0xFF).
The model does not raise INT4 from the pin levels: a key wake is EXF1 set by
the test, and the row levels the firmware reads are staged on the pins.
"""

import re
import unittest
from pathlib import Path

from sim import Sim, find_board_firmware
from devices import K530Sim, P0, P1, P2, P3, P4, P5, P7
from test_sleep_core import SleepSim, SETUP_BUF, GET_STATUS_DEVICE
from test_k530_wireless import run_scans, sent, keys, EMPTY, Q, W, KC

RFBRIDGE = find_board_firmware("redragon-k530-pro", "rfbridge")
DEFAULT = find_board_firmware("redragon-k530-pro")

# SFRs (src/sino51lib/sh68f90/sh68f90.h)
P6 = 0xC0
PORTS = {"P0": P0, "P1": P1, "P2": P2, "P3": P3, "P4": P4, "P5": P5, "P6": P6, "P7": P7}
CR = {"P0": 0xE1, "P1": 0xE2, "P2": 0xE3, "P3": 0xE4, "P4": 0xE5, "P5": 0xE6, "P6": 0xE7, "P7": 0xD1}
PCR = {"P0": 0xE9, "P1": 0xEA, "P2": 0xEB, "P3": 0xEC, "P4": 0xED, "P5": 0xEE, "P6": 0xEF, "P7": 0xD9}
IEN0, IEN1, CLKCON, PLLCON, REGCON = 0xA8, 0xA9, 0xB2, 0xBC, 0x8F
EXF0, EXF1, IENC, USBCON, USBIF1 = 0xB6, 0xE8, 0xBA, 0x91, 0x92
DPL = 0x82

ET2, EX4 = 0x01, 0x02
EUSB = 0x01
FS, HFON, PLLON, REGEN = 0x04, 0x08, 0x02, 0x01
GOSUSP, ENUSB = 0x01, 0x80
SUSPIF, RESMIF, PUPIF = 0x02, 0x04, 0x80

POWER_WAKE_INT4, POWER_WAKE_USB_PLUG = 0x01, 0x08
USER_SLEEP_NONE, USER_SLEEP_RF, USER_SLEEP_USB = 0, 1, 2

# kbdef.h pin masks
KB_C = {"P2": 0x3E, "P3": 0x3F, "P5": 0x07}
LED_SINKS = {"P0": 0x1C, "P4": 0x7B, "P5": 0x80, "P6": 0xFF}
ROWS = {"P7": 0x0F, "P5": 0x18}           # rows P7.1-P7.3 + P7.0, P5.3-P5.4
NO_PULLUP_INPUTS = {"P5": 0x60, "P1": 0x01}   # P5.5, P5.6, P1.0
LINK_OUT = {"P0": 0xA0, "P4": 0x80, "P7": 0x10}   # MOT, MOSI, SCK, CS
LINK_IN = {"P0": 0x40, "P4": 0x04}                # MISO, ACK

# k530_sleep_cfg_t / k530_sleep_state_t offsets
ALLOW, USB_HFON, TRIG_USB, TRIG_RF, P70, RF_BEFORE, RF_AFTER, USB_PINS_LOW, K1A_OFF = range(9)
COUNT, MODE, WAKE, ROWS_REC, PINS = range(5)
ALLOW_USB, ALLOW_RF, FORCE_RF = 0x01, 0x02, 0x04

# Wireless idle sleep of `default` (kbdef.h): the timeout in LED frames, as the firmware derives it.
KBDEF = Path(__file__).resolve().parent.parent / "src/keyboards/redragon-k530-pro/kbdef.h"


def kbdef_int(name):
    return int(re.search(r"^#define\s+%s\s+(\d+)" % name, KBDEF.read_text(), re.M).group(1))


IDLE_S, FRAME_US = kbdef_int("K530_SLEEP_IDLE_S"), kbdef_int("K530_LED_FRAME_US")
TIMEOUT_FRAMES = (IDLE_S * 1000000 + FRAME_US // 2) // FRAME_US
FLASH_WRITES = ("flash_erase", "flash_program_byte", "flash_program_from", "nvm_save")
LINK_CMDS = (0x01, 0x06, 0x0B, 0x0C)   # link, USB mode, wake, wake nudge
MOT = 0x20                             # P0.5

FRAME_0B = [0xAA, 0x03, 0x0B, 0x00, 0x00, 0x9D]
FRAME_0C = [0xAA, 0x03, 0x0C, 0x00, 0x00, 0x9C]


def setUpModule():
    if RFBRIDGE is None or DEFAULT is None:
        raise unittest.SkipTest("build redragon-k530-pro_rfbridge_smk.hex and _default_smk.hex")
    reason = Sim(firmware=RFBRIDGE).available()
    if reason:
        raise unittest.SkipTest(reason)


class K530SleepSim(K530Sim, SleepSim):
    """K530Sim (board pins, boot) with the sleep helpers of test_sleep_core."""

    def cfg_addr(self):
        return self.sym_("k530_sleep_cfg")

    def set_cfg(self, **kw):
        names = {"allow": ALLOW, "usb_hfon": USB_HFON, "int4_trig_usb": TRIG_USB,
                 "int4_trig_rf": TRIG_RF, "int4_p70": P70, "rf_before": RF_BEFORE,
                 "rf_after": RF_AFTER, "rf_usb_pins_low": USB_PINS_LOW, "k1a_pullup_off": K1A_OFF}
        for k, v in kw.items():
            self.cmd("set mem xram 0x%x 0x%02x" % (self.cfg_addr() + names[k], v))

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

    def spi_until(self, stop):
        """Run to `stop`; return the bytes written by bb_spi_tx_byte on the way."""
        tx = self._a("bb_spi_tx_byte")
        out = self.batch(["delete", "break 0x%x" % tx, "break 0x%x" % stop, "run"])[-1]
        got = []
        try:
            while self.stopped_at(out) == tx:
                got.append(self.get_sfr(DPL))
                out = self.cmd("run")
            if self.stopped_at(out) != stop:
                raise AssertionError("stopped at %r, expected 0x%x" % (self.stopped_at(out), stop))
        finally:
            self.cmd("delete")
        return got

    def rf_request(self):
        self.cmd("set mem xram 0x%x 0x00" % self.static("sleep", "activity_seen"))
        self.cmd("set mem xram 0x%x 0x01" % self.static("sleep", "sleep_requested"))

    def resume_wake(self):
        """At the halt of a USB sleep: the host resumes the bus."""
        self.wake()
        self.usb_irq(RESMIF)
        self.run_to(self.sym_("user_sleep_wake"))

    def wake_done(self):
        """From inside the wake path: back to the main loop (user_sleep_wake done)."""
        self.loops(1)


class K530SleepCase(unittest.TestCase):
    firmware = None

    def setUp(self):
        self.kb = K530SleepSim(firmware=self.firmware or RFBRIDGE)
        self.kb.boot()
        self.kb.mark_usb_configured()
        self.kb.loops(2)   # rfbridge_task's first pass: link idle, time base on
        self.boot_ports = self.kb.ports()
        self.boot_ien1 = self.kb.get_sfr(IEN1)

    def tearDown(self):
        self.kb.close()

    def assert_no_powerdown(self, loops=50):
        kb = self.kb
        pd, loop = kb.sym_("power_enter_powerdown"), kb._a("kb_update_switches")
        kb.usb_irq(SUSPIF)
        out = kb.batch(["delete", "break 0x%x" % pd, "break 0x%x %d" % (loop, loops), "run"])[-1]
        kb.cmd("delete")
        self.assertEqual(kb.stopped_at(out), loop, "power_enter_powerdown reached")

    def usb_sleep(self, **cfg):
        self.kb.set_cfg(allow=ALLOW_USB, **cfg)
        self.kb.usb_sleep_to_halt()

    def rf_sleep(self, **cfg):
        self.kb.set_cfg(allow=FORCE_RF | ALLOW_RF, **cfg)
        self.kb.rf_request()
        self.kb.run_to(self.kb.halt)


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


class TestK530SleepEntry(K530SleepCase):
    def test_cfg_defaults(self):
        kb = self.kb
        self.assertEqual(kb.get_xram(kb.cfg_addr(), 9), [0x00, 1, 0xC0, 0x00, 1, 0, 1, 1, 1])

    def test_allow_zero_never_sleeps(self):
        self.kb.set_cfg(allow=0)
        self.assert_no_powerdown()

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

    def test_usb_sleep_entry_state(self):
        kb = self.kb
        self.usb_sleep()
        r = kb.regs([IENC, EXF0, IEN0, IEN1, USBCON, CLKCON, PLLCON, REGCON])
        self.assertEqual(r[IENC], 0xF3)
        self.assertEqual(r[EXF0], 0xC0)
        self.assertTrue(r[IEN0] & EX4)
        self.assertEqual(r[IEN1], EUSB)
        self.assertTrue(r[USBCON] & GOSUSP)
        self.assertTrue(r[CLKCON] & HFON)
        self.assertFalse(r[CLKCON] & FS)
        self.assertFalse(r[PLLCON] & PLLON)
        self.assertTrue(r[REGCON] & REGEN)
        p = kb.ports()
        self.assert_parked(p)
        self.assertEqual(p[("P1", "PCR")] & 0x01, 0, "P1.0 pull-up on (k1a_pullup_off 1)")

    def test_usb_sleep_options(self):
        kb = self.kb
        for cfg, check in (({"usb_hfon": 0}, lambda: not kb.get_sfr(CLKCON) & HFON),
                           ({"int4_p70": 0}, lambda: kb.get_sfr(IENC) == 0xF2),
                           ({"int4_trig_usb": 0x40}, lambda: kb.get_sfr(EXF0) == 0x40),
                           ({"k1a_pullup_off": 0}, lambda: kb.get_sfr(PCR["P1"]) & 0x01 == 1)):
            with self.subTest(cfg=cfg):
                self.usb_sleep(**cfg)
                self.assertTrue(check(), "option %s not applied at the halt" % cfg)
                kb.resume_wake()
                kb.wake_done()
                kb.set_cfg(usb_hfon=1, int4_p70=1, int4_trig_usb=0xC0, k1a_pullup_off=1)

    def test_rf_sleep_entry_state(self):
        kb = self.kb
        self.rf_sleep()
        r = kb.regs([EXF0, IEN1, USBCON, REGCON, CLKCON, IENC, IEN0])
        self.assertEqual(r[EXF0], 0x00)
        self.assertEqual(r[IEN1], 0x00)
        self.assertFalse(r[USBCON] & ENUSB)
        self.assertFalse(r[REGCON] & REGEN)
        self.assertFalse(r[CLKCON] & HFON)
        self.assertEqual(r[IENC], 0xF3)
        self.assertTrue(r[IEN0] & EX4)
        p = kb.ports()
        self.assert_parked(p)
        self.assertEqual(p[("P0", "CR")] & 0x03, 0x03, "D+/D- not outputs")
        self.assertEqual(p[("P0", "L")] & 0x03, 0x00, "D+/D- not low")
        kb.int4_wake()
        kb.wake_done()
        self.rf_sleep(rf_usb_pins_low=0)
        self.assertEqual(kb.get_sfr(CR["P0"]) & 0x03, 0, "D+/D- driven with rf_usb_pins_low 0")

    def test_rf_before_0b(self):
        kb = self.kb
        kb.set_cfg(allow=FORCE_RF | ALLOW_RF, rf_before=1)
        kb.rf_request()
        self.assertEqual(kb.spi_until(kb.halt), FRAME_0B)
        kb.int4_wake()
        kb.wake_done()
        kb.set_cfg(rf_before=0, rf_after=0)
        kb.rf_request()
        self.assertEqual(kb.spi_until(kb.halt), [])


class TestK530SleepWake(K530SleepCase):
    def test_rf_after_actions(self):
        kb = self.kb
        loop = kb._a("kb_update_switches")
        for after, frame in ((1, []), (2, FRAME_0B), (3, FRAME_0C), (0, [])):
            with self.subTest(rf_after=after):
                self.rf_sleep(rf_after=after)
                kb.wake(EXF1, 0xFF)
                self.assertEqual(kb.spi_until(loop), frame)
                p0cr, p0 = kb.get_sfr(CR["P0"]), kb.get_sfr(P0)
                if after == 1:
                    self.assertTrue(p0cr & 0x20, "MOT not an output")
                    self.assertFalse(p0 & 0x20, "MOT not low")
                else:
                    self.assertFalse(p0cr & 0x20, "MOT driven after rf_after %d" % after)
                # the next frame (here the next MOT_LOW case) starts from idle
                kb.cmd("set mem sfr 0x%02x 0x%02x" % (CR["P0"], p0cr & ~0x20))
                kb.cmd("set mem sfr 0x%02x 0x%02x" % (P0, p0 | 0x20))

    def test_usb_wake_leaves_link_alone(self):
        kb = self.kb
        self.usb_sleep(rf_after=1)
        kb.int4_wake()
        self.assertEqual(kb.spi_until(kb._a("kb_update_switches")), [])
        self.assertFalse(kb.get_sfr(CR["P0"]) & 0x20, "MOT driven after a USB wake")

    def assert_run_state(self, cable):
        kb = self.kb
        p = kb.ports()
        for key, boot in self.boot_ports.items():
            now = p[key]
            if key == ("P7", "L"):
                # P7.6/P7.7 checked below; P7.5 is an input (cable detect) whose
                # latch the model follows the pin with.
                now, boot = now & 0x1F, boot & 0x1F
            with self.subTest(reg=key):
                self.assertEqual(now, boot, "%s %s 0x%02x, boot 0x%02x" % (key + (now, boot)))
        self.assertEqual(p[("P7", "L")] & 0x40, 0 if cable else 0x40, "P7.6 != !P7.5")
        self.assertEqual(p[("P7", "L")] & 0x80, 0x80, "P7.7 (unused) not high")
        self.assertFalse(kb.get_sfr(IEN0) & EX4, "EX4 left on")
        self.assertEqual(kb.get_sfr(IEN1), self.boot_ien1, "IEN1 not restored")

    def test_wake_restores_run_state(self):
        kb = self.kb
        self.assertTrue(self.boot_ien1 & 0x08, "EPWM2 (bridge time base) off at boot")
        self.usb_sleep()
        kb.int4_wake()
        kb.wake_done()
        self.assert_run_state(cable=True)
        self.rf_sleep(rf_after=0)
        kb.set_cable(False)
        kb.int4_wake()
        kb.wake_done()
        self.assert_run_state(cable=False)

    def test_state_record(self):
        kb = self.kb
        self.assertEqual(kb.state()[COUNT], 0)
        self.usb_sleep()
        kb.int4_wake()
        kb.wake_done()
        s = kb.state()
        self.assertEqual(s[COUNT], 1)
        self.assertEqual(s[MODE], USER_SLEEP_USB)
        self.assertTrue(s[WAKE] & POWER_WAKE_INT4, "wake 0x%02x" % s[WAKE])
        self.assertEqual(s[ROWS_REC], 0x1F)
        self.assertEqual(s[PINS] & 0x01, 1, "pins bit0 != cable")
        self.assertEqual(s[PINS] >> 1 & 1, kb.get_sfr(P7) >> 6 & 1, "pins bit1 != P7.6")
        # RF sleep with a key held on each row at the wake
        for row, (port, bit) in enumerate(((P7, 1), (P7, 2), (P7, 3), (P5, 3), (P5, 4))):
            with self.subTest(row=row):
                self.rf_sleep(rf_after=0)
                kb.set_pin(port, 0xFF & ~(1 << bit))
                kb.int4_wake()
                kb.wake_done()
                kb.set_pin(port, 0xFF)
                s = kb.state()
                self.assertEqual(s[COUNT], 2 + row)
                self.assertEqual(s[MODE], USER_SLEEP_RF)
                self.assertEqual(s[WAKE], POWER_WAKE_INT4)
                self.assertEqual(s[ROWS_REC], 0x1F & ~(1 << row))

    def test_key_held_at_rf_sleep_entry_wakes_once(self):
        kb = self.kb
        kb.set_pin(P7, 0xFF & ~0x02)   # Esc (row 0, P7.1) held
        kb.set_cfg(allow=FORCE_RF | ALLOW_RF, rf_after=0)
        kb.rf_request()
        kb.run_to(kb.static("power", "clock_tree_stop"))
        pc, _ = kb.key_during_entry(held=True)
        self.assertEqual(pc, kb.sym_("user_sleep_wake"), "held key: wake path not reached")
        kb.loops(20)
        self.assertEqual(kb.state()[COUNT], 1)
        self.assertEqual(kb.state()[ROWS_REC], 0x1E)
        self.assertFalse(kb.get_sfr(IEN0) & EX4)

    def _unplug_wake(self, allow):
        kb = self.kb
        kb.set_cfg(allow=allow)
        kb.usb_sleep_to_halt()
        kb.set_cable(False)
        kb.wake()
        kb.usb_irq(PUPIF)
        kb.run_to(kb.sym_("user_sleep_wake"))
        kb.wake_done()
        self.assertEqual(kb.get_sfr(P7) & 0x40, 0x40, "P7.6 not 1 on battery")
        self.assertTrue(kb.state()[WAKE] & POWER_WAKE_USB_PLUG, "wake 0x%02x" % kb.state()[WAKE])
        kb.loops(1)
        return kb.get_xram(kb.static("user_sleep", "last_mode"))[0]

    def test_unplug_wake_sets_p76_for_battery(self):
        self.assertEqual(self._unplug_wake(ALLOW_USB), USER_SLEEP_NONE)

    def test_unplug_wake_rf_allowed(self):
        self.assertEqual(self._unplug_wake(ALLOW_USB | ALLOW_RF), USER_SLEEP_RF)

    def test_ten_usb_cycles_state_stable(self):
        kb = self.kb
        first = None
        for i in range(10):
            self.usb_sleep()
            kb.resume_wake()
            kb.wake_done()
            snap = (kb.ports(), kb.get_sfr(IEN1), kb.get_sfr(IEN0) & (ET2 | EX4))
            if first is None:
                first = snap
            with self.subTest(cycle=i):
                self.assertEqual(snap, first)
        self.assertEqual(kb.state()[COUNT], 10)


if __name__ == "__main__":
    unittest.main()

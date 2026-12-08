#!/usr/bin/env python3
"""Redragon K530 Pro, default image: the host lock LEDs go to the BK3632
(layouts/default/wireless.c, peripherals/bk3632/bk3632_tx.c). The CAP LED is
driven by the BK3632; stock tells it the host LEDs, transmit-only:
cmd 0x06 [1, 0] on USB entry, then cmd 0x07 [leds, 0] on each change (the
simulator boots with cable and SOF, so the first pass enters USB).

The frames are read at the byte writer (bk3632_tx_byte, its uint8_t argument
in DPL) and, for one frame, bit by bit on the MOSI pin at each SCK rising edge.
Frames that were proven on the board (redragon re/NOTES.md, "Hardware results
with the rfbridge image"): AA 03 06 01 00 A1 and AA 03 07 02 00 9F (CAP on).

Run from the repo root (inside `nix develop`, after building firmware):

    meson compile -C build redragon-k530-pro_default_smk.hex
    python3 -m unittest discover -s tests -p test_k530_host_leds.py

Override the image with SMK_K530_FIRMWARE.
"""

import re
import unittest
from pathlib import Path

from sim import Sim, find_board_firmware, read_intel_hex
from devices import K530Sim, P0
from test_k530_leds import code_refs_to

FIRMWARE = find_board_firmware("redragon-k530-pro")

USB_MODE = [0xAA, 0x03, 0x06, 0x01, 0x00, 0xA1]
LEDS_OFF = [0xAA, 0x03, 0x07, 0x00, 0x00, 0xA1]
LEDS_CAPS = [0xAA, 0x03, 0x07, 0x02, 0x00, 0x9F]

# SH68F90 SFRs (src/sino51lib/sh68f90/sh68f90.h)
P4, P7 = 0xB0, 0xF8
P0CR, P4CR, P7CR = 0xE1, 0xE5, 0xD1
P0PCR, P4PCR, P7PCR = 0xE9, 0xED, 0xD9
DPL, DPH = 0x82, 0x83

# SH68F90 USB SFRs / bits (sim.Sim, test_usb_ep0.py)
USBIF1, USBIF2, EP0CON, OEP0CNT = 0x92, 0x93, 0x97, 0x9E
SETUPIF, OEP0IF = 0x10, 0x10
OEP0RDY, OEP0STL, IEP0STL = 0x01, 0x02, 0x08
EP0_OUT_BUF = 0x1100
SLED, SLED_END = 0x9000, 0x900E   # 16-NOP sled, as sim.Sim


def code_symbols(map_path):
    """{name: (addr, module)} of the code-area symbols in an SDCC .map."""
    pat = re.compile(r"^C:\s+([0-9A-Fa-f]+)\s+_(\S+)\s+(\S+)")
    syms = {}
    with open(map_path) as f:
        for line in f:
            m = pat.match(line)
            if m:
                syms[m.group(2)] = (int(m.group(1), 16), m.group(3))
    return syms


def _irq(kb, usbif1=0, usbif2=0):
    """Raise USB interrupt flags while the CPU sits on a NOP sled, and run to
    the sled's end: the USB ISR runs in between (as sim.Sim._ctrl)."""
    kb.cmd("set mem rom 0x%x %s" % (SLED, " ".join(["0x00"] * 16)))
    if usbif2:
        kb.set_sfr(USBIF2, usbif2)
    if usbif1:
        kb.set_sfr(USBIF1, usbif1)
    kb.cmd("pc 0x%x" % SLED)
    out = kb.batch(["delete", "break 0x%x" % SLED_END, "run"])[-1]
    kb.cmd("delete")
    return kb.stopped_at(out)


def _xram(kb, addr, data):
    kb.cmd("set mem xram 0x%x %s" % (addr, " ".join("0x%02x" % b for b in data)))


def control_setup(kb, setup):
    """Deliver a SETUP packet to EP0 (as test_usb_ep0.Session.setup)."""
    _xram(kb, EP0_OUT_BUF, setup)
    kb.set_sfr(EP0CON, kb.get_sfr(EP0CON) & ~(OEP0RDY | OEP0STL | IEP0STL))
    return _irq(kb, usbif1=SETUPIF)


def control_out(kb, data):
    """Deliver an OUT data-stage packet to EP0 (as test_usb_ep0.Session.out)."""
    ep0con = kb.get_sfr(EP0CON)
    assert ep0con & OEP0RDY, f"the host's OUT would be NAKed: EP0CON=0x{ep0con:02x}"
    _xram(kb, EP0_OUT_BUF, list(data) + [0] * (8 - len(data)))
    kb.set_sfr(EP0CON, ep0con & ~OEP0RDY)
    kb.set_sfr(OEP0CNT, len(data))
    return _irq(kb, usbif2=OEP0IF)


P4_7_BIT = 0xB0 + 7   # SCK
SETB = 0xD2

# Link lines: MOT P0.5, MOSI P0.7, SCK P4.7, CS P7.4; MISO P0.6, ACK P4.2.
LINES = {P0CR: 0xA0, P4CR: 0x80, P7CR: 0x10}
INPUTS_ONLY = {P0CR: 0x40, P4CR: 0x04}

# Functions of the NuPhy driver that read MISO, wait on ACK or start a link.
# None of them may run in this image.
FORBIDDEN = ("bb_spi_xfer", "bb_spi_recv", "bb_spi_xfer_byte", "rf_init", "rf_set_link",
             "rf_set_link_mode", "rf_get_status", "rf_apply_usb_mode", "rf_wake", "rf_wake_nudge",
             "rf_sleep", "rf_send_report", "rf_link_supervisor")

# SET_REPORT(Output, ID 0, iface 0), 1 byte: the keyboard LED report.
SET_REPORT_LEDS = [0x21, 0x09, 0x00, 0x02, 0x00, 0x00, 0x01, 0x00]

KB = None


def setUpModule():
    global KB
    if FIRMWARE is None:
        raise unittest.SkipTest("no redragon-k530-pro default firmware .hex "
                                "(build it: meson compile -C build redragon-k530-pro_default_smk.hex)")
    reason = Sim(firmware=FIRMWARE).available()
    if reason:
        raise unittest.SkipTest(reason)
    KB = K530Sim(firmware=FIRMWARE)


def tearDownModule():
    if KB is not None:
        KB.close()


def capture(kb, loops=1):
    """Run `loops` main loop passes (from a stop at kb_update_switches to the
    loops-th next one). Returns the frames sent, one dict each:
    bytes (bk3632_tx_byte arguments), delays (delay_us arguments between
    bk3632_tx_send and the first byte), dirs (P0CR/P4CR/P7CR at the first byte),
    latches (P0/P7 at the first byte). Fails on any FORBIDDEN function."""
    send, tx, dly = kb._a("bk3632_tx_send"), kb._a("bk3632_tx_byte"), kb._a("delay_us")
    loop = kb._a("kb_update_switches")
    bad = {kb.sym[n]: n for n in FORBIDDEN if n in kb.sym}
    frames = []
    out = kb.batch(["delete"] + ["break 0x%x" % a for a in (send, tx, dly, *bad)]
                   + ["break 0x%x %d" % (loop, loops), "run"])[-1]
    try:
        while True:
            pc = kb.stopped_at(out)
            if pc == loop:
                break
            if pc in bad:
                raise AssertionError("%s() ran" % bad[pc])
            if pc == send:
                frames.append({"bytes": [], "delays": [], "dirs": None, "latches": None})
            elif pc == dly:
                if frames and not frames[-1]["bytes"]:
                    lo, hi = kb.get_sfr(DPL), kb.get_sfr(DPH)
                    frames[-1]["delays"].append(lo | hi << 8)
            elif pc == tx:
                if not frames:
                    raise AssertionError("bk3632_tx_byte() outside bk3632_tx_send()")
                f = frames[-1]
                f["bytes"].append(kb.get_sfr(DPL))
                if f["dirs"] is None:
                    f["dirs"] = {r: kb.get_sfr(r) for r in (P0CR, P4CR, P7CR)}
                    f["latches"] = {r: kb.get_sfr(r) for r in (P0, P7)}
            else:
                raise AssertionError("capture stopped at %r" % (pc,))
            out = kb.cmd("run")
    finally:
        kb.cmd("delete")
    return frames


def mosi_bits(kb, loops=1):
    """MOSI (P0.7) at each SCK rising edge (the SETB P4.7 instructions in
    bk3632_tx_byte) over `loops` main loop passes, as bytes."""
    rom = read_intel_hex(FIRMWARE)
    start = kb._a("bk3632_tx_byte")
    end = kb._a("bk3632_tx_send")   # the next function (bk3632_tx.c order)
    assert end > start
    setbs = [a for a in range(start, end) if rom.get(a) == SETB and rom.get(a + 1) == P4_7_BIT]
    assert setbs, "no SETB P4.7 in bk3632_tx_byte"
    loop = kb._a("kb_update_switches")
    bits = []
    out = kb.batch(["delete"] + ["break 0x%x" % a for a in setbs]
                   + ["break 0x%x %d" % (loop, loops), "run"])[-1]
    try:
        while kb.stopped_at(out) in setbs:
            bits.append(kb.get_sfr(P0) >> 7 & 1)
            out = kb.cmd("run")
        assert kb.stopped_at(out) == loop, out
    finally:
        kb.cmd("delete")
    assert len(bits) % 8 == 0, "%d SCK pulses: not whole bytes" % len(bits)
    return [int("".join(map(str, bits[i:i + 8])), 2) for i in range(0, len(bits), 8)]


def host_sets_leds(kb, value):
    """SET_REPORT(Output) with the LED byte through the real control transfer,
    then back to the main loop (stopped at kb_update_switches)."""
    assert control_setup(kb, SET_REPORT_LEDS) == SLED_END
    assert control_out(kb, [value]) == SLED_END
    kb.cmd("pc 0x%x" % kb._a("kb_update_switches"))


class TestK530HostLeds(unittest.TestCase):
    def setUp(self):
        KB.matrix.clear()
        KB.boot()   # stops at the first kb_update_switches, before kb_update()

    def assert_idle(self, when):
        """MOT/CS/SCK/MOSI inputs with pull-up; MISO/ACK never outputs."""
        for cr, mask in LINES.items():
            self.assertEqual(KB.get_sfr(cr) & mask, 0, "%s: CR 0x%02x drives a link line" % (when, cr))
        for pcr, mask in ((P0PCR, 0xA0), (P4PCR, 0x80), (P7PCR, 0x10)):
            self.assertEqual(KB.get_sfr(pcr) & mask, mask, "%s: PCR 0x%02x: link pull-up off" % (when, pcr))
        for cr, mask in INPUTS_ONLY.items():
            self.assertEqual(KB.get_sfr(cr) & mask, 0, "%s: MISO/ACK is an output" % when)

    def test_first_pass_usb_mode_then_leds(self):
        """After enumeration: cmd 0x06 [1, 0] once, then the current host LEDs
        (none yet), as stock does on USB entry."""
        self.assert_idle("boot")
        frames = capture(KB)
        self.assertEqual([f["bytes"] for f in frames], [USB_MODE, LEDS_OFF])
        for f in frames:
            # MOT low -> 3 us -> CS low -> 53 us -> bytes
            self.assertEqual(f["delays"], [3, 53])
            for cr, mask in LINES.items():
                self.assertEqual(f["dirs"][cr] & mask, mask, "push-pull: CR 0x%02x" % cr)
            self.assertEqual(f["latches"][P0] & 0x20, 0, "MOT not low")
            self.assertEqual(f["latches"][P7] & 0x10, 0, "CS not low")
        self.assert_idle("after the frames")

    def test_no_frame_without_change(self):
        capture(KB)
        self.assertEqual(capture(KB, loops=5), [])

    def test_host_caps_lock(self):
        capture(KB)
        host_sets_leds(KB, 0x02)
        frames = capture(KB)
        self.assertEqual([f["bytes"] for f in frames], [LEDS_CAPS])
        self.assertEqual(frames[0]["delays"], [3, 53])
        self.assert_idle("after the frame")
        self.assertEqual(capture(KB, loops=3), [], "sent again without a change")
        host_sets_leds(KB, 0x00)
        self.assertEqual([f["bytes"] for f in capture(KB)], [LEDS_OFF])

    def test_caps_frame_on_the_wire(self):
        """The same frame read on MOSI at each SCK rising edge."""
        capture(KB)
        host_sets_leds(KB, 0x02)
        self.assertEqual(mosi_bits(KB), LEDS_CAPS)

    def test_only_lock_bits_sent(self):
        """Bits above Scroll Lock (Compose, Kana) are masked off: 0x1F sends
        0x07; 0x18 is no change from 0x00 and sends nothing."""
        capture(KB)
        host_sets_leds(KB, 0x18)
        self.assertEqual(capture(KB), [])
        host_sets_leds(KB, 0x1F)
        self.assertEqual([f["bytes"] for f in capture(KB)], [[0xAA, 0x03, 0x07, 0x07, 0x00, 0x9A]])


def calls_from_outside_driver(name):
    """Call sites of `name` outside the bk3632 driver modules (the driver's
    unused NuPhy functions call each other). A call site belongs to the code
    symbol at or below it; modules are contiguous, so a static function (not
    in a release .map) still lands in its own module."""
    syms = code_symbols(Path(FIRMWARE).with_suffix(".map"))
    starts = sorted((a, mod) for a, mod in syms.values())

    def module_at(addr):
        mod = None
        for a, m in starts:
            if a > addr:
                break
            mod = m
        return mod

    if name not in syms:
        return []  # not linked at all (the NuPhy link functions without RF_ENABLED)
    return [r for r in code_refs_to(FIRMWARE, name)
            if module_at(int(r, 16)) not in ("bk3632_tx",)]


class TestK530HostLedsLink(unittest.TestCase):
    """What the image calls: no link start, no status read, no ACK wait."""

    def test_core_rf_off(self):
        """The wireless core (rf_init, restore_rf_link, the RF sleep and wake)
        is not built: nothing outside the driver calls its link functions."""
        # bb_spi_xfer_byte is left out: its caller, the static bb_spi_burst,
        # is the first function of bb_spi and so not attributable to the
        # module from the .map. capture() checks it never runs.
        for name in FORBIDDEN:
            if name == "bb_spi_xfer_byte":
                continue
            with self.subTest(name=name):
                self.assertEqual(calls_from_outside_driver(name), [], "%s() is called" % name)

    def test_send_path_never_reads_miso_or_ack(self):
        """bk3632_tx_send and bk3632_tx_byte read neither MISO (P0.6) nor ACK
        (P4.2): no bit instruction on those pins in their code."""
        rom = read_intel_hex(FIRMWARE)
        syms = code_symbols(Path(FIRMWARE).with_suffix(".map"))
        starts = sorted(a for a, _ in syms.values())
        miso, ack = 0x80 + 6, 0xB0 + 2
        for name in ("bk3632_tx_send", "bk3632_tx_byte"):
            a = syms[name][0]
            end = next(x for x in starts if x > a)
            # MOV C,bit / JB / JNB / JBC / ANL C,bit / ORL C,bit (+ the /bit forms)
            ops = (0xA2, 0x20, 0x30, 0x10, 0x82, 0x72, 0xB0, 0xA0)
            hits = [hex(i) for i in range(a, end) if rom.get(i) in ops and rom.get(i + 1) in (miso, ack)]
            with self.subTest(name=name):
                self.assertEqual(hits, [], "reads MISO or ACK")


if __name__ == "__main__":
    unittest.main()

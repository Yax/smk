#!/usr/bin/env python3
"""Redragon K530 Pro: the RF bridge test image (layout `rfbridge`). It boots
to the main loop, drives no LED and scans no key, can never mark the settings
dirty, and leaves every BK3632 link line an input at boot (nothing goes to the BK3632 until the
host asks). TestRfbridgeEscape checks both ways back to the stock ISP on this
image: a key held at power-on and HID feature report 5.

Run from the repo root (inside `nix develop`, after building firmware):

    meson compile -C build redragon-k530-pro_rfbridge_smk.hex
    python3 -m unittest discover -s tests -p test_k530_rfbridge.py

Override the image with SMK_K530_RFBRIDGE_FIRMWARE. One simulator session
serves the whole module. Row/col are smk matrix indices (stock row - 1).
"""

import re
import unittest
from pathlib import Path

from sim import Sim, find_board_firmware, read_intel_hex
from devices import K530Sim, P0, P4, P5, P7, power_on
# A module, not its classes: importing a TestCase class would run it here as well.
import test_k530_early_isp as early_isp
import test_k530_minimal as minimal
from test_k530_leds import code_refs_to
import test_k530_leds as leds

FIRMWARE = find_board_firmware("redragon-k530-pro", "rfbridge")

# SH68F90 SFRs (src/sino51lib/sh68f90/sh68f90.h)
P0CR, P4CR, P7CR = 0xE1, 0xE5, 0xD1
P0PCR, P4PCR, P7PCR = 0xE9, 0xED, 0xD9
T2CON, TR2_BIT = 0xC8, 0x04   # TR2 = T2CON.2
IEN0, ET2_BIT = 0xA8, 0x01    # ET2 = IEN0.0 on the SH68F90
DPL, DPH = 0x82, 0x83   # SDCC passes a function's first argument in DPL (uint16_t: DPL/DPH)

# The 61 switches (as test_k530_early_isp.py): every position but these KC_NO ones.
NO_SWITCH = {(12, 2), (11, 3), (12, 3), (3, 4), (4, 4), (6, 4), (7, 4), (10, 4), (11, 4)}
KEYS = [(c, r) for r in range(5) for c in range(14) if (c, r) not in NO_SWITCH]
ESC = (0, 0)
ENTER, SPACE = (13, 2), (5, 4)

KB = None


def setUpModule():
    global KB
    if FIRMWARE is None:
        raise unittest.SkipTest("no redragon-k530-pro rfbridge firmware .hex "
                                "(build it: meson compile -C build redragon-k530-pro_rfbridge_smk.hex)")
    reason = Sim(firmware=FIRMWARE).available()
    if reason:
        raise unittest.SkipTest(reason)
    KB = K530Sim(firmware=FIRMWARE)


def tearDownModule():
    if KB is not None:
        KB.close()


class TestK530Rfbridge(unittest.TestCase):
    def setUp(self):
        KB.matrix.clear()
        KB.boot()

    def test_boots_to_main_loop(self):
        # boot() stops at the first kb_update_switches; the loop keeps coming
        # round (rfbridge_task included).
        loop = KB._a("kb_update_switches")
        out = KB.batch(["delete", "break 0x%x 3" % loop, "run"])[-1]
        KB.cmd("delete")
        self.assertEqual(KB.stopped_at(out), loop)
        out = KB.batch(["delete", "break 0x%x" % KB._a("rfbridge_task"), "run"])[-1]
        KB.cmd("delete")
        self.assertEqual(KB.stopped_at(out), KB._a("rfbridge_task"))

    def test_banner_names_layout(self):
        self.assertIn("rfbridge", KB.console_text())

    def test_no_key_scan(self):
        """No code calls matrix_task(); only the LED drain op (rfb_leds) calls
        tick_init(). At boot timer 2 (the tick that runs the key sweep and the
        LED subframes in its interrupt) is stopped and its interrupt off; with
        Esc held the main loop comes round 20 times without a sweep, a column
        select, a keymap lookup or a timer 2 interrupt."""
        self.assertEqual(code_refs_to(FIRMWARE, "matrix_task"), [], "code calls matrix_task()")
        lo, hi = map_module_code(KB, "rfb_leds")
        refs = [int(a, 16) for a in code_refs_to(FIRMWARE, "tick_init")]
        self.assertTrue(refs and all(lo <= a < hi for a in refs), f"tick_init() called outside rfb_leds: {refs}")
        KB.matrix.press(*ESC)
        stops = [KB._a(n) for n in ("matrix_scan_full", "user_matrix_col_select",
                                    "layout_process_record", "systick_interrupt_handler")
                 if n in KB.sym]
        loop = KB._a("kb_update_switches")
        out = KB.batch(["delete"] + ["break 0x%x" % a for a in stops]
                       + ["break 0x%x 20" % loop, "run"])[-1]
        KB.cmd("delete")
        self.assertEqual(KB.stopped_at(out), loop)
        self.assertEqual(KB.get_sfr(T2CON) & TR2_BIT, 0, "timer 2 runs")
        self.assertEqual(KB.get_sfr(IEN0) & ET2_BIT, 0, "timer 2 interrupt enabled")

    def test_no_link_traffic_at_boot(self):
        # At the first kb_update_switches, and again after the main loop has
        # come round a few times (rfbridge_task included) with no request.
        for when in ("first main loop", "after 5 main loops"):
            if when != "first main loop":
                KB.run_main_loops(5)
            p0cr, p4cr, p7cr = KB.get_sfr(P0CR), KB.get_sfr(P4CR), KB.get_sfr(P7CR)
            with self.subTest(when=when):
                # MOT P0.5, MOSI P0.7, SCK P4.7, CS P7.4: inputs
                self.assertEqual(p0cr & 0xA0, 0, f"{when}: P0CR 0x{p0cr:02x}: MOT/MOSI driven")
                self.assertEqual(p4cr & 0x80, 0, f"{when}: P4CR 0x{p4cr:02x}: SCK driven")
                self.assertEqual(p7cr & 0x10, 0, f"{when}: P7CR 0x{p7cr:02x}: CS driven")
                # MISO P0.6, ACK P4.2: never outputs
                self.assertEqual(p0cr & 0x40, 0, f"{when}: P0CR 0x{p0cr:02x}: MISO is an output")
                self.assertEqual(p4cr & 0x04, 0, f"{when}: P4CR 0x{p4cr:02x}: ACK is an output")

    def test_leds_dark(self):
        """After 20 main loops: no LED sink latch high and every LED column at
        duty 0 (test_k530_leds.Regs), so no LED current can flow. (The PWM
        banks run with a few pin outputs selected, as in the minimal image,
        whose LEDs stay dark on the board.)"""
        KB.run_main_loops(20)
        regs = leds.Regs("\n".join(KB.batch(leds.SNAPSHOT.split(";"))))
        self.assertEqual(regs.sinks_high(), set(), "an LED sink is on")
        self.assertEqual(set(regs.column_duties().values()), {0}, "an LED column has duty")

class TestK530RfbridgeLink(unittest.TestCase):
    """What the image links (as test_k530_minimal.TestMinimalLink): no RGB
    matrix, and nothing can mark the settings dirty, so it never writes flash."""

    @classmethod
    def setUpClass(cls):
        if FIRMWARE is None:
            raise unittest.SkipTest("no rfbridge firmware .hex")
        cls.syms = minimal.code_symbols(Path(FIRMWARE).with_suffix(".map"))

    def test_led_driver_is_the_default_layouts(self):
        """The LED drain links layouts/default/indicators.c (module
        `indicators`), the driver verified on the board, and no other one;
        only rfb_leds starts it (main.c does not, in this image)."""
        ind = {n: mod for n, (_, mod) in self.syms.items() if n.startswith("indicators_")}
        self.assertEqual({mod for n, mod in ind.items() if n in minimal.CORE_HOOKS
                          and n not in ("indicators_pre_update", "indicators_post_update")},
                         {"indicators"}, ind)
        lo, hi = map_module_code(KB, "rfb_leds")
        refs = [int(a, 16) for a in code_refs_to(FIRMWARE, "indicators_start")]
        self.assertTrue(refs and all(lo <= a < hi for a in refs), f"indicators_start() called outside rfb_leds: {refs}")

    def test_settings_never_marked_dirty(self):
        self.assertEqual(code_refs_to(FIRMWARE, "settings_mark_dirty"), [],
                         "code refers to settings_mark_dirty()")


class TestRfbridgeEscape(unittest.TestCase):
    """The two ways back to the stock ISP on this image (as
    test_k530_minimal.TestMinimalEscape): a key held at power-on reaches the
    stock ISP entry 0xFF00 with the entry state test_k530_early_isp.py checks,
    and HID feature report 5 [05 75] jumps there. The power-on part reuses the
    module session (each power-on resets it); each report-5 test opens a fresh
    simulator, because the simulated SIE stops chaining EP0 IN packets after 16
    per process."""

    def setUp(self):
        KB.matrix.clear()

    def tearDown(self):
        KB.matrix.clear()

    def power_on(self, pressed=(), **kw):
        result, _ = power_on(pressed, sess=KB, **kw)
        return result

    def test_no_key_boots_app(self):
        self.assertEqual(self.power_on(), "app")
        self.assertEqual(KB.early_reads, early_isp.READS)

    def test_no_key_from_stock_boot_clock_boots_app(self):
        self.assertEqual(self.power_on(stage_sfr=early_isp.STOCK_ENTRY_SFRS), "app")

    def test_key_held_enters_isp(self):
        """Esc and Enter: the two escape keys (two rows, two column ports)."""
        for key in early_isp.ESCAPE_KEYS:
            with self.subTest(key=key):
                self.assertEqual(self.power_on([key]), "isp")
                early_isp.check_isp_entry_state(self, KB)

    def test_other_key_held_boots_app(self):
        """Space is not an escape key: a normal start."""
        self.assertEqual(self.power_on([SPACE]), "app")

    def test_key_held_from_stock_boot_clock(self):
        """From the clock the stock bootloader hands over (24 MHz RC, PLL off)."""
        self.assertEqual(self.power_on([ESC], stage_sfr=early_isp.STOCK_ENTRY_SFRS), "isp")
        early_isp.check_isp_entry_state(self, KB)

    def test_report5_jumps(self):
        sim = Sim(firmware=FIRMWARE)
        out = sim.trigger_isp_jump()
        self.assertEqual(sim.stopped_at(out), sim.ISP_BOOTLOADER, out)
        self.assertEqual((sim.acc(out), sim.reg_b(out)), (sim.ISP_MAGIC_ACC, sim.ISP_MAGIC_B))

    def test_report5_wrong_payload_no_jump(self):
        sim = Sim(firmware=FIRMWARE)
        out = sim.trigger_isp_jump(confirm=(0x05, 0x00))
        self.assertEqual(sim.stopped_at(out), sim.SLED_END, "usb_task() must return without a jump")
        self.assertNotEqual(sim.acc(out), sim.ISP_MAGIC_ACC, "isp_jump()'s A = 0x5A must not have run")


# --- USB request/response channel (rfbridge_proto.h) -----------------------
# Request: SET_REPORT(Feature, ID 8, iface 1), 7 bytes [seq, op, p0..p4].
# Response: GET_REPORT(Feature, ID 9, iface 1), 32 bytes [seq, status, op, n, data[28]].
REPORT_ID_RFB_REQ, REPORT_ID_RFB_RESP = 8, 9
ST_OK, ST_BUSY, ST_BAD_OP, ST_BAD_ARG = 0, 1, 2, 3
OP_PING = 0x00

# SH68F90 USB SFRs / bits (sim.Sim, test_usb_ep0.py)
USBIF1, USBIF2, EP0CON, OEP0CNT = 0x92, 0x93, 0x97, 0x9E
SETUPIF, OEP0IF = 0x10, 0x10
OEP0RDY, OEP0STL, IEP0STL = 0x01, 0x02, 0x08
EP0_OUT_BUF = 0x1100
SLED, SLED_END = 0x9000, 0x900E   # 16-NOP sled, as sim.Sim

SET_REPORT_RFB = [0x21, 0x09, REPORT_ID_RFB_REQ, 0x03, 0x01, 0x00, 0x08, 0x00]
GET_REPORT_RFB = [0xA1, 0x01, REPORT_ID_RFB_RESP, 0x03, 0x01, 0x00, 0x21, 0x00]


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


def set_report_rfb(kb, req7):
    """SET_REPORT(Feature, 8) with the 7 request bytes, through the real
    control transfer: SETUP, then the 8-byte OUT data stage [8, req7...]."""
    stop = control_setup(kb, SET_REPORT_RFB)
    assert stop == SLED_END, f"SETUP stage stopped at {stop}"
    stop = control_out(kb, [REPORT_ID_RFB_REQ] + list(req7))
    assert stop == SLED_END, f"OUT stage stopped at {stop}"
    assert not kb.get_sfr(EP0CON) & (OEP0STL | IEP0STL), "SET_REPORT(8) stalled"


def hid_items(desc):
    """(tag byte with the size bits cleared, value) for each short item of a
    HID report descriptor."""
    i = 0
    while i < len(desc):
        b = desc[i]
        size = (0, 1, 2, 4)[b & 3]
        yield b & 0xFC, int.from_bytes(bytes(desc[i + 1:i + 1 + size]), "little")
        i += 1 + size


def feature_reports(desc):
    """{report_id: (report_size, report_count, flags)} of every Feature item."""
    rid = size = count = None
    out = {}
    for tag, val in hid_items(desc):
        if tag == 0x84:
            rid = val
        elif tag == 0x74:
            size = val
        elif tag == 0x94:
            count = val
        elif tag == 0xB0:
            out[rid] = (size, count, val)
    return out


class TestK530RfbChannel(unittest.TestCase):
    def setUp(self):
        KB.matrix.clear()
        KB.boot()

    def test_symbols_present(self):
        """The channel's firmware symbols exist (the tests below would skip
        without them, via K530Sim._a)."""
        for name in ("rfb_req", "rfb_pending", "rfb_resp", "rfbridge_on_request",
                     "rfbridge_task", "hid_report_desc_extra", "usb_desc_hid_extra"):
            self.assertTrue(name in KB.sym, f"firmware has no {name}")

    def test_reset_response(self):
        self.assertEqual(KB.rfb_response(), [REPORT_ID_RFB_RESP, 0, ST_OK, 0xFF, 0] + [0] * 28)

    def test_descriptor_declares_rfb_reports(self):
        rom = read_intel_hex(FIRMWARE)
        hid = KB._a("usb_desc_hid_extra")
        length = rom[hid + 7] | rom[hid + 8] << 8     # wDescriptorLength1
        base = KB._a("hid_report_desc_extra")
        desc = [rom[base + i] for i in range(length)]
        feats = feature_reports(desc)
        data_var_abs = 0x02
        self.assertEqual(feats.get(REPORT_ID_RFB_REQ), (8, 7, data_var_abs), feats)
        self.assertEqual(feats.get(REPORT_ID_RFB_RESP), (8, 32, data_var_abs), feats)

    def test_ping(self):
        status, n, data = KB.rfb_exec(5, OP_PING)
        self.assertEqual((status, n), (ST_OK, 5))
        self.assertEqual(data, [1, 32, 0x72, 0x66, 0x62])
        resp = KB.rfb_response()
        self.assertEqual(resp[0], REPORT_ID_RFB_RESP)
        self.assertEqual(resp[1], 5, "seq not echoed")
        self.assertEqual(resp[3], OP_PING, "op not echoed")
        self.assertEqual(resp[5 + n:], [0] * (28 - n), "rest of the response not zeroed")
        self.assertEqual(KB.get_xram(KB._a("rfb_pending"))[0], 0, "request still pending")

    def test_unknown_op_is_bad_op(self):
        status, n, _ = KB.rfb_exec(6, 0x7F)
        self.assertEqual((status, n), (ST_BAD_OP, 0))
        self.assertEqual(KB.rfb_response()[1], 6)

    def test_response_zeroes_old_data(self):
        KB.rfb_exec(1, OP_PING)
        KB.rfb_exec(2, 0x7F)
        self.assertEqual(KB.rfb_response()[5:], [0] * 28)

    def test_set_report_path(self):
        set_report_rfb(KB, [7, OP_PING, 0, 0, 0, 0, 0])
        self.assertEqual(KB.get_xram(KB._a("rfb_pending"))[0], 1)
        self.assertEqual(KB.get_xram(KB._a("rfb_req"), 7), [7, OP_PING, 0, 0, 0, 0, 0])
        # accepted, not done: the response says BUSY for this seq
        self.assertEqual(KB.rfb_response()[1:5], [7, ST_BUSY, OP_PING, 0])

    def test_set_report_then_main_loop_runs_it(self):
        set_report_rfb(KB, [8, OP_PING, 0, 0, 0, 0, 0])
        KB.cmd("pc 0x%x" % KB._a("kb_update_switches"))   # back to the main loop
        KB.run_main_loops(1)
        resp = KB.rfb_response()
        self.assertEqual(resp[1:5], [8, ST_OK, OP_PING, 5])
        self.assertEqual(KB.get_xram(KB._a("rfb_pending"))[0], 0)

    def test_get_report_returns_response(self):
        # A fresh session: the SIE model only chains the first 16 EP0 IN
        # packets of a session.
        kb = K530Sim(firmware=FIRMWARE)
        try:
            kb.boot()
            kb.rfb_exec(0x42, OP_PING)
            before = len(kb.stderr_text())
            self.assertEqual(control_setup(kb, GET_REPORT_RFB), SLED_END)
            out = kb.stderr_text()[before:]
            got = [b for pkt in Sim.in_packets(out) for b in pkt]
            self.assertEqual(len(got), 33, out)
            self.assertEqual(got, kb.rfb_response())
            self.assertEqual(got[:6], [REPORT_ID_RFB_RESP, 0x42, ST_OK, OP_PING, 5, 1])
        finally:
            kb.close()

    def test_request_while_pending_is_dropped(self):
        _xram(KB, KB._a("rfb_req"), [3, OP_PING, 0, 0, 0, 0, 0])
        _xram(KB, KB._a("rfb_pending"), [1])
        _xram(KB, KB._a("rfb_resp") + 1, [3, ST_BUSY, OP_PING, 0])
        set_report_rfb(KB, [4, 0x7F, 1, 2, 3, 4, 5])
        self.assertEqual(KB.get_xram(KB._a("rfb_req"), 7), [3, OP_PING, 0, 0, 0, 0, 0])
        self.assertEqual(KB.get_xram(KB._a("rfb_pending"))[0], 1)
        self.assertEqual(KB.rfb_response()[1:5], [3, ST_BUSY, OP_PING, 0])


# --- Link lines: PINS, PULLUP, DRIVE, CONFIG --------------------------------
OP_PINS, OP_PULLUP, OP_DRIVE, OP_CONFIG = 0x01, 0x02, 0x07, 0x09
LINE_MOT, LINE_CS, LINE_SCK, LINE_MOSI = 0, 1, 2, 3
PULL_MISO, PULL_ACK = 0, 1
CFG_READ = 0xFF
CFG_DEFAULTS = [0, 0, 3, 0, 100, 0, 200, 0, 0]
# Direction / pull-up registers of the link ports (PINS data[2:8] order)
LINK_REGS = (P0CR, P0PCR, P4CR, P4PCR, P7CR, P7PCR)


def pins_regs(data):
    """{reg: value} from a PINS response's data[2:8]."""
    return dict(zip(LINK_REGS, data[2:8]))


class RfbLinkCase(unittest.TestCase):
    """Shared setUp/tearDown of the link-line test classes (no tests)."""

    def setUp(self):
        KB.matrix.clear()
        KB.set_pin(P0, 0xFF)
        KB.set_pin(P4, 0xFF)
        KB.boot()

    def tearDown(self):
        # test_miso_ack_never_outputs: whatever op a test ran, MISO P0.6 and
        # ACK P4.2 are still inputs.
        try:
            p0cr, p4cr = KB.get_sfr(P0CR), KB.get_sfr(P4CR)
            self.assertEqual(p0cr & 0x40, 0, f"P0CR 0x{p0cr:02x}: MISO is an output")
            self.assertEqual(p4cr & 0x04, 0, f"P4CR 0x{p4cr:02x}: ACK is an output")
        finally:
            KB.set_pin(P0, 0xFF)
            KB.set_pin(P4, 0xFF)

    def regs(self):
        return {r: KB.get_sfr(r) for r in LINK_REGS}


class TestK530RfbLink(RfbLinkCase):
    def test_pins_reads_staged_miso_and_ack(self):
        for p0, p4, miso, ack in ((0xBF, 0xFF, 0, 1), (0xFF, 0xFB, 1, 0)):
            with self.subTest(miso=miso, ack=ack):
                KB.set_pin(P0, p0)
                KB.set_pin(P4, p4)
                status, n, data = KB.rfb_exec(1, OP_PINS)
                self.assertEqual((status, n), (ST_OK, 8))
                self.assertEqual(data[0] >> 4 & 1, miso, f"lvl 0x{data[0]:02x}")
                self.assertEqual(data[0] >> 5 & 1, ack, f"lvl 0x{data[0]:02x}")
                self.assertEqual(pins_regs(data), self.regs())

    def test_pins_idle_levels(self):
        # Boot idle (pullup): MOT, CS, SCK, MOSI inputs with pull-ups, read high.
        status, n, data = KB.rfb_exec(1, OP_PINS)
        self.assertEqual((status, n), (ST_OK, 8))
        self.assertEqual(data[0] & 0x0F, 0x0F, f"lvl 0x{data[0]:02x}")
        regs = pins_regs(data)
        self.assertEqual(regs[P0PCR] & 0xA0, 0xA0)
        self.assertEqual(regs[P4PCR] & 0x80, 0x80)
        self.assertEqual(regs[P7PCR] & 0x10, 0x10)

    def test_pullup_toggles_only_pcr(self):
        for line, pcr, cr, bit, lvl2_bit in ((PULL_MISO, P0PCR, P0CR, 6, 2),
                                             (PULL_ACK, P4PCR, P4CR, 2, 3)):
            for on in (1, 0):
                with self.subTest(line=line, on=on):
                    before = self.regs()
                    status, n, data = KB.rfb_exec(2, OP_PULLUP, line, on)
                    self.assertEqual((status, n), (ST_OK, 8))
                    after = self.regs()
                    self.assertEqual(after[pcr] >> bit & 1, on)
                    self.assertEqual(after[cr] >> bit & 1, 0)
                    expect = dict(before)
                    expect[pcr] = (before[pcr] & ~(1 << bit)) | (on << bit)
                    self.assertEqual(after, expect, "another register changed")
                    self.assertEqual(data[1] >> lvl2_bit & 1, on, f"lvl2 0x{data[1]:02x}")
                    self.assertEqual(pins_regs(data), after)

    def test_drive_opendrain(self):
        status, n, data = KB.rfb_exec(3, OP_DRIVE, LINE_CS, 0)
        self.assertEqual((status, n), (ST_OK, 8))
        self.assertEqual(KB.get_sfr(P7CR) & 0x10, 0x10, "CS low: not an output")
        self.assertEqual(KB.get_sfr(P7) & 0x10, 0, "CS low: latch high")
        self.assertEqual(data[0] & 0x02, 0, f"lvl 0x{data[0]:02x}: CS reads high")
        status, n, data = KB.rfb_exec(4, OP_DRIVE, LINE_CS, 1)
        self.assertEqual((status, n), (ST_OK, 8))
        self.assertEqual(KB.get_sfr(P7CR) & 0x10, 0, "CS high: still an output")
        self.assertEqual(KB.get_sfr(P7PCR) & 0x10, 0x10, "CS high: no pull-up")
        self.assertEqual(data[0] & 0x02, 0x02, f"lvl 0x{data[0]:02x}: CS reads low")

    def test_drive_opendrain_each_line(self):
        # (line, CR, PCR, latch port, bit, lvl bit)
        for line, cr, pcr, port, bit, lvl in ((LINE_MOT, P0CR, P0PCR, P0, 5, 0),
                                              (LINE_SCK, P4CR, P4PCR, P4, 7, 2),
                                              (LINE_MOSI, P0CR, P0PCR, P0, 7, 3)):
            with self.subTest(line=line):
                status, _, data = KB.rfb_exec(5, OP_DRIVE, line, 0)
                self.assertEqual(status, ST_OK)
                self.assertEqual(KB.get_sfr(cr) >> bit & 1, 1)
                self.assertEqual(KB.get_sfr(port) >> bit & 1, 0)
                self.assertEqual(data[0] >> lvl & 1, 0)
                status, _, data = KB.rfb_exec(6, OP_DRIVE, line, 1)
                self.assertEqual(status, ST_OK)
                self.assertEqual(KB.get_sfr(cr) >> bit & 1, 0)
                self.assertEqual(KB.get_sfr(pcr) >> bit & 1, 1)
                self.assertEqual(data[0] >> lvl & 1, 1)

    def test_drive_pushpull(self):
        status, n, data = KB.rfb_exec(7, OP_CONFIG, 0, 1, 0)
        self.assertEqual((status, n), (ST_OK, 9))
        self.assertEqual(data[0], 1)
        for level in (1, 0, 1):
            with self.subTest(level=level):
                status, n, data = KB.rfb_exec(8, OP_DRIVE, LINE_MOSI, level)
                self.assertEqual((status, n), (ST_OK, 8))
                self.assertEqual(KB.get_sfr(P0CR) & 0x80, 0x80, "MOSI not an output")
                self.assertEqual(KB.get_sfr(P0) >> 7 & 1, level, "MOSI latch")
                self.assertEqual(data[0] >> 3 & 1, level, f"lvl 0x{data[0]:02x}")

    def test_config_defaults_and_set(self):
        status, n, data = KB.rfb_exec(9, OP_CONFIG, CFG_READ)
        self.assertEqual((status, n), (ST_OK, 9))
        self.assertEqual(data, CFG_DEFAULTS)
        status, n, data = KB.rfb_exec(10, OP_CONFIG, 3, 53, 0)
        self.assertEqual((status, n), (ST_OK, 9))
        self.assertEqual(data[4:6], [53, 0])
        _, _, data = KB.rfb_exec(11, OP_CONFIG, CFG_READ)
        self.assertEqual(data, [0, 0, 3, 0, 53, 0, 200, 0, 0])

    def test_config_set_each_key(self):
        # key, value, response byte offset, width
        for key, value, off, width in ((0, 1, 0, 1), (1, 2, 1, 1), (2, 1000, 2, 2),
                                       (3, 0, 4, 2), (4, 777, 6, 2), (5, 255, 8, 1)):
            with self.subTest(key=key):
                status, n, data = KB.rfb_exec(12, OP_CONFIG, key, value & 0xFF, value >> 8)
                self.assertEqual((status, n), (ST_OK, 9))
                self.assertEqual(int.from_bytes(bytes(data[off:off + width]), "little"), value)

    def test_bad_args_change_nothing(self):
        cases = [("PULLUP line 2", OP_PULLUP, (2, 1)),
                 ("PULLUP on 2", OP_PULLUP, (PULL_MISO, 2)),
                 ("DRIVE line 4", OP_DRIVE, (4, 0)),
                 ("DRIVE level 2", OP_DRIVE, (LINE_CS, 2)),
                 ("CONFIG key 6", OP_CONFIG, (6, 0, 0)),
                 ("CONFIG key 2 = 1001", OP_CONFIG, (2, 1001 & 0xFF, 1001 >> 8)),
                 ("CONFIG key 0 = 2", OP_CONFIG, (0, 2, 0)),
                 ("CONFIG key 1 = 3", OP_CONFIG, (1, 3, 0)),
                 ("CONFIG key 5 = 256", OP_CONFIG, (5, 0, 1))]
        for name, op, params in cases:
            with self.subTest(name):
                before = self.regs()
                # Link-line latch bits only: the main loop drives P7.6
                # (LDO_CTRL) from the cable input.
                link = lambda: (KB.get_sfr(P0) & 0xE0, KB.get_sfr(P4) & 0x84, KB.get_sfr(P7) & 0x10)
                latches = link()
                status, n, _ = KB.rfb_exec(13, op, *params)
                self.assertEqual((status, n), (ST_BAD_ARG, 0))
                self.assertEqual(self.regs(), before)
                self.assertEqual(link(), latches)
        _, _, data = KB.rfb_exec(14, OP_CONFIG, CFG_READ)
        self.assertEqual(data, CFG_DEFAULTS, "a bad CONFIG changed the settings")

    def test_miso_ack_never_outputs(self):
        """Every pin op in both drive modes; tearDown checks MISO/ACK after
        every test of this class, this one checks after each op too."""
        ops = [(OP_PULLUP, (l, on)) for l in (PULL_MISO, PULL_ACK) for on in (1, 0)]
        ops += [(OP_DRIVE, (l, lv)) for l in (LINE_MOT, LINE_CS, LINE_SCK, LINE_MOSI) for lv in (0, 1)]
        for mode in (0, 1):
            KB.rfb_exec(15, OP_CONFIG, 0, mode, 0)
            for op, params in ops + [(OP_PINS, ())]:
                with self.subTest(mode=mode, op=op, params=params):
                    self.assertEqual(KB.rfb_exec(16, op, *params)[0], ST_OK)
                    self.assertEqual(KB.get_sfr(P0CR) & 0x40, 0)
                    self.assertEqual(KB.get_sfr(P4CR) & 0x04, 0)


# --- Link transfers: LOAD, XFER, FRAME, RECV, RXREAD -------------------------
OP_LOAD, OP_XFER, OP_FRAME, OP_RECV, OP_RXREAD = 0x03, 0x04, 0x05, 0x06, 0x0A
XF_MOT, XF_CS, XF_RELEASE, XF_NOIRQ = 0x01, 0x02, 0x04, 0x08
RECV_QUERY = 0x01
CLEAR_PAIRINGS = [0xAA, 0x03, 0x03, 0x02, 0x00, 0xA3]
STATUS_QUERY = [0xAA, 0x03, 0x0A, 0x00, 0x00, 0x9E]
IDLE_PULLUP, IDLE_FLOAT, IDLE_DRIVE_HIGH = 0, 1, 2


SP = 0x81


def map_labels_missing(kb, what):
    """A .map label the tests need is missing. An image with the bridge code
    (rfb_watch linked) must have it: fail, never skip, so a broken .map cannot
    hide the timing tests. Skip only on an image without the bridge."""
    if "rfb_watch" in kb.sym:
        raise AssertionError(f"{what}, but the firmware has rfb_watch: the .map is incomplete")
    raise unittest.SkipTest(what)


def map_module_code(kb, module):
    """(lowest, highest + 1) code address of a module's functions: their
    start/end labels (G$, XG$, F<module>$, XF<module>$) in the .map."""
    pat = re.compile(r"^C:\s+([0-9A-Fa-f]+)\s+X?(?:G|F%s)\$(?!__xinit)\S+\s+%s\s*$"
                     % (re.escape(module), re.escape(module)))
    addrs = []
    with open(Path(kb.firmware).with_suffix(".map")) as f:
        for line in f:
            m = pat.match(line)
            if m:
                addrs.append(int(m.group(1), 16))
    if not addrs:
        map_labels_missing(kb, f"no {module} code in the .map")
    return min(addrs), max(addrs) + 1


class TestK530RfbXfer(RfbLinkCase):
    """Bit-banged transfers. The ops that clock the link run under
    capture_spi, which plays the BK3632 side. tearDown checks that MISO/ACK
    are still inputs."""

    def load(self, data):
        """LOAD data (padded to whole 4-byte chunks) at txbuf[0..]."""
        data = list(data) + [0] * (-len(data) % 4)
        for off in range(0, len(data), 4):
            status, n, _ = KB.rfb_exec(1, OP_LOAD, off, *data[off:off + 4])
            self.assertEqual((status, n), (ST_OK, 0), f"LOAD {off}")

    def exec_spi(self, seq, op, *params, miso=(), ack_toggle_at=None):
        """Run one op with capture_spi; (status, n, data, mosi bytes)."""
        KB.rfb_submit(seq, op, *params)
        mosi = KB.capture_spi(miso, ack_toggle_at=ack_toggle_at)
        return KB.rfb_result() + (mosi,)

    def test_symbols_present(self):
        """The tests below would skip (K530Sim._a) without these."""
        for name in ("rfb_sck_release", "rfb_txbuf", "rfb_rxbuf", "rfb_xfer", "rfb_frame", "rfb_recv"):
            self.assertTrue(name in KB.sym, f"firmware has no {name}")

    def test_load_fills_txbuf(self):
        status, n, _ = KB.rfb_exec(1, OP_LOAD, 0, 1, 2, 3, 4)
        self.assertEqual((status, n), (ST_OK, 0))
        status, n, _ = KB.rfb_exec(2, OP_LOAD, 4, 5, 6, 7, 8)
        self.assertEqual((status, n), (ST_OK, 0))
        self.assertEqual(KB.get_xram(KB._a("rfb_txbuf"), 8), [1, 2, 3, 4, 5, 6, 7, 8])
        status, n, _ = KB.rfb_exec(3, OP_LOAD, 28, 9, 10, 11, 12)
        self.assertEqual((status, n), (ST_OK, 0))
        self.assertEqual(KB.get_xram(KB._a("rfb_txbuf") + 28, 4), [9, 10, 11, 12])
        status, n, _ = KB.rfb_exec(4, OP_LOAD, 29, 0xEE, 0xEE, 0xEE, 0xEE)
        self.assertEqual((status, n), (ST_BAD_ARG, 0))
        self.assertEqual(KB.get_xram(KB._a("rfb_txbuf") + 28, 4), [9, 10, 11, 12])

    def test_frame_clear_pairings_bytes(self):
        self.load([0x03, 0x02, 0x00, 0])
        status, n, data, mosi = self.exec_spi(2, OP_FRAME, 3)
        self.assertEqual(status, ST_OK)
        self.assertEqual(mosi, CLEAR_PAIRINGS)
        self.assertEqual(n, 4 + 6)
        self.assertEqual(data[:4], [0, 1, 6, 0xA3])   # ACK held high: no toggle
        self.assertEqual(data[4:], [0xFF] * 6, "rxbuf: MISO idles high")

    def test_frame_ack_toggle_detected(self):
        self.load([0x03, 0x02, 0x00, 0])
        status, n, data, mosi = self.exec_spi(3, OP_FRAME, 3, ack_toggle_at=6 * 8 - 1)
        self.assertEqual(status, ST_OK)
        self.assertEqual(mosi, CLEAR_PAIRINGS)
        self.assertEqual(data[:4], [1, 1, 6, 0xA3])

    def test_frame_status_query_bytes(self):
        self.load([0x0A, 0, 0, 0])
        status, n, data, mosi = self.exec_spi(4, OP_FRAME, 3)
        self.assertEqual(status, ST_OK)
        self.assertEqual(mosi, STATUS_QUERY)
        self.assertEqual(data[2:4], [6, 0x9E])

    def test_frame_sends_once(self):
        self.load([0x0A, 0, 0, 0])
        KB.set_pin(P4, 0xFF & ~0x04)          # ACK held low, no toggle
        status, n, data, mosi = self.exec_spi(5, OP_FRAME, 3)
        self.assertEqual(status, ST_OK)
        self.assertEqual(mosi, STATUS_QUERY, "not exactly one frame")
        self.assertEqual(data[:2], [0, 0], "ack_toggled / ack_before")

    def test_frame_max_len(self):
        payload = list(range(1, 29))
        self.load([0x05] + payload)
        status, n, data, mosi = self.exec_spi(6, OP_FRAME, 29)
        self.assertEqual(status, ST_OK)
        body = [0xAA, 29, 0x05] + payload
        self.assertEqual(mosi, body + [(0x55 - sum(body)) & 0xFF])
        self.assertEqual(n, 28)
        self.assertEqual(data[2], 32)

    def test_xfer_reads_miso(self):
        self.load([0xFF] * 4)
        miso = [0xBB, 0x12, 0x34, 0x56]
        status, n, data, mosi = self.exec_spi(7, OP_XFER, 4, XF_MOT | XF_CS | XF_RELEASE, miso=miso)
        self.assertEqual(status, ST_OK)
        self.assertEqual(mosi, [0xFF] * 4)
        self.assertEqual(n, 2 + 4)
        self.assertEqual(data[:2], [1, 1], "ack_before / ack_after")
        self.assertEqual(data[2:6], miso)
        status, n, data = KB.rfb_exec(8, OP_RXREAD, 0)
        self.assertEqual((status, n), (ST_OK, 28))
        self.assertEqual(data[:4], miso)
        self.assertEqual(KB.get_xram(KB._a("rfb_rxbuf"), 4), miso)

    def test_xfer_noirq_same_bytes(self):
        self.load([0x5A, 0xC3])
        status, n, data, mosi = self.exec_spi(9, OP_XFER, 2, XF_MOT | XF_CS | XF_RELEASE | XF_NOIRQ,
                                              miso=[0x81, 0x7E])
        self.assertEqual(status, ST_OK)
        self.assertEqual(mosi, [0x5A, 0xC3])
        self.assertEqual(data[2:4], [0x81, 0x7E])

    def test_xfer_without_release_leaves_cs_asserted(self):
        self.load([0x00])
        status, _, _, mosi = self.exec_spi(10, OP_XFER, 1, XF_MOT | XF_CS)
        self.assertEqual((status, mosi), (ST_OK, [0x00]))
        self.assertEqual(KB.get_sfr(P7CR) & 0x10, 0x10, "CS released")
        self.assertEqual(KB.get_sfr(P7) & 0x10, 0, "CS not low")
        self.assertEqual(KB.get_sfr(P0CR) & 0x20, 0x20, "MOT released")
        self.assertEqual(KB.get_sfr(P0) & 0x20, 0, "MOT not low")
        status, _, _, _ = self.exec_spi(11, OP_XFER, 1, XF_RELEASE)
        self.assertEqual(status, ST_OK)
        self.assertEqual(KB.get_sfr(P7CR) & 0x10, 0, "CS still driven")
        self.assertEqual(KB.get_sfr(P0CR) & 0xA0, 0, "MOT/MOSI still driven")

    def test_recv_with_query(self):
        self.load([0x0A, 0, 0, 0])
        miso = [0xFF] * 6 + [0xBB, 0x5C, 0x80, 0x01]
        status, n, data, mosi = self.exec_spi(12, OP_RECV, 4, RECV_QUERY, 3, miso=miso)
        self.assertEqual(status, ST_OK)
        self.assertEqual(mosi, STATUS_QUERY + [0xFF] * 4)
        self.assertEqual(n, 1 + 4)
        self.assertEqual(data, [4, 0xBB, 0x5C, 0x80, 0x01])
        self.assertEqual(KB.get_xram(KB._a("rfb_rxbuf"), 4), [0xBB, 0x5C, 0x80, 0x01])

    def test_recv_only(self):
        miso = [0x11, 0x22]
        status, n, data, mosi = self.exec_spi(13, OP_RECV, 2, 0, 0, miso=miso)
        self.assertEqual(status, ST_OK)
        self.assertEqual(mosi, [0xFF, 0xFF])
        self.assertEqual(data, [2, 0x11, 0x22])

    def test_rxread_offsets(self):
        self.load(list(range(0x40, 0x60)))
        status, _, _, _ = self.exec_spi(14, OP_XFER, 32, XF_MOT | XF_CS | XF_RELEASE,
                                        miso=list(range(0x80, 0xA0)))
        self.assertEqual(status, ST_OK)
        for off, want in ((0, list(range(0x80, 0x9C))), (4, list(range(0x84, 0xA0))),
                          (31, [0x9F])):
            with self.subTest(off=off):
                status, n, data = KB.rfb_exec(15, OP_RXREAD, off)
                self.assertEqual((status, n, data), (ST_OK, len(want), want))

    def test_pushpull_frame_same_bytes(self):
        self.assertEqual(KB.rfb_exec(16, OP_CONFIG, 0, 1, 0)[0], ST_OK)
        self.load([0x03, 0x02, 0x00, 0])
        status, n, data, mosi = self.exec_spi(17, OP_FRAME, 3)
        self.assertEqual(status, ST_OK)
        self.assertEqual(mosi, CLEAR_PAIRINGS)
        self.assertEqual(data[:4], [0, 1, 6, 0xA3])
        self.assertEqual(len(KB.spi_p0cr), 48)
        for i, cr in enumerate(KB.spi_p0cr):
            self.assertEqual(cr & 0x80, 0x80, f"bit {i}: MOSI not an output (P0CR 0x{cr:02x})")

    def test_idle_modes_after_frame(self):
        # idle: (CR bits set, PCR bits set) for MOT/MOSI (P0 5/7), SCK (P4.7), CS (P7.4)
        for idle, out, pull in ((IDLE_PULLUP, 0, 1), (IDLE_FLOAT, 0, 0), (IDLE_DRIVE_HIGH, 1, None)):
            for mode in (0, 1):
                with self.subTest(idle=idle, drive_mode=mode):
                    self.assertEqual(KB.rfb_exec(18, OP_CONFIG, 1, idle, 0)[0], ST_OK)
                    self.assertEqual(KB.rfb_exec(18, OP_CONFIG, 0, mode, 0)[0], ST_OK)
                    self.load([0x0A, 0, 0, 0])
                    status, _, _, mosi = self.exec_spi(19, OP_FRAME, 3)
                    self.assertEqual((status, mosi), (ST_OK, STATUS_QUERY))
                    self.assertEqual(KB.get_sfr(P0CR) & 0xA0, 0xA0 * out)
                    self.assertEqual(KB.get_sfr(P4CR) & 0x80, 0x80 * out)
                    self.assertEqual(KB.get_sfr(P7CR) & 0x10, 0x10 * out)
                    if pull is not None:
                        self.assertEqual(KB.get_sfr(P0PCR) & 0xA0, 0xA0 * pull)
                        self.assertEqual(KB.get_sfr(P4PCR) & 0x80, 0x80 * pull)
                        self.assertEqual(KB.get_sfr(P7PCR) & 0x10, 0x10 * pull)
                    # latches high (inputs read the staged level, high too)
                    self.assertEqual(KB.get_sfr(P0) & 0xA0, 0xA0)
                    self.assertEqual(KB.get_sfr(P4) & 0x80, 0x80)
                    self.assertEqual(KB.get_sfr(P7) & 0x10, 0x10)
        KB.rfb_exec(20, OP_CONFIG, 1, IDLE_PULLUP, 0)
        KB.rfb_exec(20, OP_CONFIG, 0, 0, 0)

    def test_bad_args_change_nothing_xfer(self):
        """test_bad_args_change_nothing, part 2: no SCK pulse, no pin change."""
        cases = [("XFER len 0", OP_XFER, (0, XF_MOT | XF_CS | XF_RELEASE)),
                 ("XFER len 33", OP_XFER, (33, XF_MOT | XF_CS | XF_RELEASE)),
                 ("XFER flags 0x10", OP_XFER, (1, 0x10)),
                 ("FRAME n 0", OP_FRAME, (0,)),
                 ("FRAME n 30", OP_FRAME, (30,)),
                 ("RECV count 0", OP_RECV, (0, 0, 0)),
                 ("RECV count 33", OP_RECV, (33, 0, 0)),
                 ("RECV query n 0", OP_RECV, (4, RECV_QUERY, 0)),
                 ("RECV query n 30", OP_RECV, (4, RECV_QUERY, 30)),
                 ("RECV flags 2", OP_RECV, (4, 2, 3)),
                 ("RXREAD 32", OP_RXREAD, (32,))]
        link = lambda: (KB.get_sfr(P0) & 0xE0, KB.get_sfr(P4) & 0x84, KB.get_sfr(P7) & 0x10)
        for name, op, params in cases:
            with self.subTest(name):
                before, latches = self.regs(), link()
                status, n, data, mosi = self.exec_spi(21, op, *params)
                self.assertEqual((status, n), (ST_BAD_ARG, 0))
                self.assertEqual(mosi, [], "SCK pulsed")
                self.assertEqual(self.regs(), before)
                self.assertEqual(link(), latches)

    def delay_log(self, seq, op, *params):
        """Run one op with a breakpoint on delay_us (patched to RET: no time
        passes). Returns (status, hits), one hit per delay_us call:
        (us, MOT (P0CR.5, P0.5), CS (P7CR.4, P7.4)). SDCC passes the uint16_t
        argument in DPL (low) / DPH (high)."""
        KB.rfb_submit(seq, op, *params)
        dl, loop = KB._a("delay_us"), KB._a("kb_update_switches")
        ours = [map_module_code(KB, m) for m in ("rfb_link", "rfbridge")]
        hits = []
        out = KB.batch(["delete", "break 0x%x" % dl, "break 0x%x" % loop, "run"])[-1]
        try:
            while KB.stopped_at(out) == dl:
                sp = KB.get_sfr(SP)
                lo, hi = KB.get_iram(sp - 1, 2)
                caller = lo | hi << 8                  # LCALL pushes the low byte first
                r = KB.batch(["dump sfr 0x%02x 0x%02x" % (DPL, DPH), "dump sfr 0x%02x 0x%02x" % (P0, P0),
                              "dump sfr 0x%02x 0x%02x" % (P0CR, P0CR), "dump sfr 0x%02x 0x%02x" % (P7, P7),
                              "dump sfr 0x%02x 0x%02x" % (P7CR, P7CR), "run"])
                dp = K530Sim.parse_dump(r[0])
                p0, p0cr, p7, p7cr = (KB._sfr_value(x) for x in r[1:5])
                if any(a <= caller < b for a, b in ours):   # not the LED/matrix code's delays
                    hits.append((dp[DPL] | dp[DPH] << 8, (p0cr >> 5 & 1, p0 >> 5 & 1),
                                 (p7cr >> 4 & 1, p7 >> 4 & 1)))
                out = r[-1]
            self.assertEqual(KB.stopped_at(out), loop)
        finally:
            KB.cmd("delete")
        return KB.rfb_result()[0], hits

    def test_delay_order_and_values(self):
        """XFER/FRAME/RECV wait the CONFIG delays in the right order (delay_us
        is patched out, so only its arguments can be checked): mot_cs_us with
        MOT asserted and CS not yet, then cs_first_us with CS asserted; FRAME
        then polls ACK 50 x 3 us with both released; RECV with query waits
        query_read_us between the frame and the read."""
        cfg = {2: 7, 3: 53, 4: 211}
        try:
            for key, val in cfg.items():
                self.assertEqual(KB.rfb_exec(22, OP_CONFIG, key, val & 0xFF, val >> 8)[0], ST_OK)
            asserted, released = (1, 0), (0, 1)        # opendrain: (driven, latch)
            pair = [(7, asserted, released), (53, asserted, asserted)]
            polls = [(3, released, released)] * 50
            self.load([0x0A, 0, 0, 0])
            status, hits = self.delay_log(23, OP_FRAME, 3)
            self.assertEqual(status, ST_OK)
            self.assertEqual(hits, pair + polls)
            status, hits = self.delay_log(24, OP_RECV, 2, RECV_QUERY, 3)
            self.assertEqual(status, ST_OK)
            self.assertEqual(hits, pair + polls + [(211, released, released)] + pair)
            status, hits = self.delay_log(25, OP_XFER, 1, XF_MOT | XF_CS | XF_RELEASE)
            self.assertEqual(status, ST_OK)
            self.assertEqual(hits, pair)
        finally:
            for key, val in ((2, 3), (3, 100), (4, 200)):
                KB.rfb_exec(26, OP_CONFIG, key, val, 0)


OP_WATCH = 0x08
W_MISO, W_ACK, W_MOT = 0x01, 0x02, 0x04
RSTSTAT = 0xB1


def map_code_end(kb, name):
    """End address of a global function (its XG$name$0$0 label in the .map)."""
    pat = re.compile(r"^C:\s+([0-9A-Fa-f]+)\s+XG\$%s\$0\$0\b" % re.escape(name))
    with open(Path(kb.firmware).with_suffix(".map")) as f:
        for line in f:
            m = pat.match(line)
            if m:
                return int(m.group(1), 16)
    map_labels_missing(kb, f"no XG${name} in the .map")


class TestK530RfbWatch(RfbLinkCase):
    """WATCH: edge counts on MISO P0.6 / ACK P4.2 / MOT P0.5 over a fixed
    10 us sample step (100 samples per ms). rfb_watch_sample() reads the
    levels once per sample: the tests break on it and stage pin levels."""

    def watch(self, seq, ms, mask, changes=None):
        """Run WATCH; `changes` = {sample index: (P0 stage, P4 stage)} applied
        at that sample's rfb_watch_sample (sample 0 = first levels). Returns
        (status, n, data, number of samples)."""
        changes = changes or {}
        KB.rfb_submit(seq, OP_WATCH, ms & 0xFF, ms >> 8, mask)
        smp, loop = KB._a("rfb_watch_sample"), KB._a("kb_update_switches")
        samples = 0
        out = KB.batch(["delete", "break 0x%x" % smp, "break 0x%x" % loop, "run"])[-1]
        try:
            while KB.stopped_at(out) == smp:
                cmds = []
                if samples in changes:
                    p0, p4 = changes[samples]
                    cmds = ["set mem xram 0x%x 0x%02x" % (KB.PIN_STAGE[P0], p0),
                            "set mem xram 0x%x 0x%02x" % (KB.PIN_STAGE[P4], p4)]
                samples += 1
                out = KB.batch(cmds + ["run"])[-1]
            self.assertEqual(KB.stopped_at(out), loop)
        finally:
            KB.cmd("delete")
        return KB.rfb_result() + (samples,)

    def test_symbols_present(self):
        for name in ("rfb_watch", "rfb_watch_sample"):
            self.assertTrue(name in KB.sym, f"firmware has no {name}")

    def test_watch_counts_edges(self):
        hi = 0xFF
        miso_lo, ack_lo, mot_lo = hi & ~0x40, hi & ~0x04, hi & ~0x20
        changes = {10: (miso_lo, hi), 20: (hi, hi), 30: (miso_lo, hi), 40: (miso_lo, ack_lo),
                   50: (miso_lo & mot_lo, ack_lo)}    # MOT is not in the mask
        status, n, data, samples = self.watch(30, 1, W_MISO | W_ACK, changes)
        self.assertEqual(status, ST_OK)
        self.assertEqual(samples, 1 + 100, "first levels + 100 samples per ms")
        self.assertEqual(data[0], W_MISO | W_ACK, "first levels (MOT not watched: 0)")
        self.assertEqual(data[1:7], [3, 0, 1, 0, 0, 0], "edges miso / ack / mot")
        self.assertEqual(data[7], 4, "k")
        self.assertEqual(data[8:], [0, 10, 0, 0, 20, 0, 0, 30, 0, 1, 40, 0])
        self.assertEqual(n, 8 + 3 * 4)

    def test_watch_mot_and_first_six_edges(self):
        hi = 0xFF
        miso_lo, ack_lo, mot_lo = hi & ~0x40, hi & ~0x04, hi & ~0x20
        # MOT starts low; 7 edges in all, only the first 6 are listed
        changes = {0: (mot_lo, hi), 5: (hi, hi), 6: (miso_lo, hi), 7: (hi, ack_lo), 8: (hi, hi),
                   150: (mot_lo, hi), 199: (hi, hi)}
        status, n, data, samples = self.watch(31, 2, W_MISO | W_ACK | W_MOT, changes)
        self.assertEqual(status, ST_OK)
        self.assertEqual(samples, 1 + 200)
        self.assertEqual(data[0], W_MISO | W_ACK, "first levels: MOT low")
        self.assertEqual(data[1:7], [2, 0, 2, 0, 3, 0])
        self.assertEqual(data[7], 6)
        self.assertEqual(data[8:], [2, 5, 0, 0, 6, 0, 0, 7, 0, 1, 7, 0, 1, 8, 0, 2, 150, 0])
        self.assertEqual(n, 8 + 3 * 6)

    def test_watch_bad_args(self):
        for name, ms, mask in (("0 ms", 0, W_MISO), ("2001 ms", 2001, W_MISO),
                               ("mask 0", 1, 0), ("mask 0x08", 1, 0x08)):
            with self.subTest(name):
                before = self.regs()
                status, n, data, samples = self.watch(32, ms, mask)
                self.assertEqual((status, n, samples), (ST_BAD_ARG, 0, 0))
                self.assertEqual(self.regs(), before)

    def test_watch_max_ms_accepted(self):
        """2000 ms passes the check and reaches rfb_watch unchanged (its uint16_t
        ms in DPL/DPH). The test then cuts it to 1 ms: 200000 sim samples
        would take seconds."""
        KB.rfb_submit(33, OP_WATCH, 2000 & 0xFF, 2000 >> 8, W_ACK)
        out = KB.batch(["delete", "break 0x%x" % KB._a("rfb_watch"), "run"])[-1]
        KB.cmd("delete")
        self.assertEqual(KB.stopped_at(out), KB._a("rfb_watch"))
        self.assertEqual(KB.get_sfr(DPL) | KB.get_sfr(DPH) << 8, 2000)
        KB.set_sfr(DPL, 1)
        KB.set_sfr(DPH, 0)
        KB.run_main_loops(1)
        status, n, data = KB.rfb_result()
        self.assertEqual((status, n), (ST_OK, 8))
        self.assertEqual(data, [W_ACK, 0, 0, 0, 0, 0, 0, 0])

    def test_watch_kicks_watchdog(self):
        """WATCH 50 ms writes RSTSTAT (the watchdog kick) from rfb_watch at
        least once per ms. uCsim stops after each RSTSTAT write (event
        breakpoint); the stops whose PC is inside rfb_watch are counted."""
        ms = 50
        lo, hi = KB._a("rfb_watch"), map_code_end(KB, "rfb_watch")
        loop = KB._a("kb_update_switches")
        KB.rfb_submit(34, OP_WATCH, ms, 0, W_MISO)
        kicks = 0
        out = KB.batch(["delete", "break sfr w 0x%x" % RSTSTAT, "break 0x%x" % loop, "run"])[-1]
        try:
            for _ in range(10 * ms):
                pc = KB.stopped_at(out)
                if pc == loop:
                    break
                if pc is not None and lo <= pc < hi:
                    kicks += 1
                out = KB.cmd("run")
            self.assertEqual(KB.stopped_at(out), loop)
        finally:
            KB.cmd("delete")
        self.assertEqual(KB.rfb_result()[0], ST_OK)
        self.assertGreaterEqual(kicks, ms)


if __name__ == "__main__":
    unittest.main()


# --- LPD (low-voltage detector) ----------------------------------------------
OP_LPD, OP_LPDLOG = 0x0B, 0x0C
LPDLOG_READ, LPDLOG_START, LPDLOG_STOP, LPDLOG_BUCKETS = 0, 1, 2, 3
LPDLOG_LEN, LPDLOG_BKT_LEN = 20, 26
LPDCON, LPDSEL = 0xB3, 0x89
LPDEN, LPDF = 0x80, 0x40
ELPD_BIT = 0x20               # IEN0.5
USBRSTIF, SUSPIF = 0x01, 0x02
TICK_STEPS = 10               # rfbridge.c RFB_TICK_STEPS: 10 ms time base steps per 100 ms tick


def _map_addr(kb, pattern):
    """Address of the first .map line matching `pattern` (static symbols too)."""
    rx = re.compile(r"^\s*[A-Z]?:?\s*([0-9A-Fa-f]{8})\s+" + pattern)
    with open(Path(kb.firmware).with_suffix(".map")) as f:
        for line in f:
            m = rx.match(line)
            if m:
                return int(m.group(1), 16)
    raise AssertionError(f"{pattern} not in the .map")


def time_now(kb):
    """rfb_time_10ms (iram): 10 ms steps of the PWM2 time base."""
    lo, hi = kb.get_iram(_map_addr(kb, r"_rfb_time_10ms\s"), 2)
    return lo | hi << 8


def tick_t0(kb):
    lo, hi = kb.get_xram(_map_addr(kb, r"Frfbridge\$tick_t0\$"), 2)
    return lo | hi << 8


def run_steps(kb, steps, below=None, on_below=None):
    """Run until `steps` more time base interrupts (the PWM2 bank, modelled by
    the simulator) have been taken, then two more main loop passes, so that
    the pass that sees the new time has run. At each rfb_lpd_below() hit set
    LPDF per below(LPDSEL). Returns the [(LPDSEL, LPDCON)] hits."""
    isr, loop = kb._a("rfb_time_interrupt_handler"), kb._a("kb_update_switches")
    bel = kb._a("rfb_lpd_below")
    hits = []
    cmds = ["delete", "break 0x%x" % bel]
    if steps > 0:
        cmds.append("break 0x%x %d" % (isr, steps))
    else:
        cmds.append("break 0x%x 2" % loop)
    out = kb.batch(cmds + ["run"])[-1]
    try:
        while True:
            pc = kb.stopped_at(out)
            if pc == bel:
                sel, con = kb.get_sfr(LPDSEL), kb.get_sfr(LPDCON)
                hits.append((sel, con))
                lvl = below(sel) if below else False
                kb.set_sfr(LPDCON, (con | LPDF) if lvl else (con & ~LPDF))
                out = kb.batch(["run"])[-1]
            elif pc == isr:
                out = kb.batch(["delete 2" if False else "delete", "break 0x%x" % bel,
                                "break 0x%x 2" % loop, "run"])[-1]
            elif pc == loop:
                break
            else:
                raise AssertionError("stopped at %r" % (pc,))
    finally:
        kb.cmd("delete")
    return hits


def run_ticks(kb, k, below=None, early=False):
    """Run to the k-th 100 ms tick after the current tick base (tick_t0), or
    with early=True to one step before it."""
    steps = (tick_t0(kb) + TICK_STEPS * k - time_now(kb)) & 0xFFFF
    return run_steps(kb, steps - (1 if early else 0), below)


def lpd_k(mask):
    return next((n for n in range(16) if mask >> n & 1), 16)


def lpdlog_decode(d):
    u16 = lambda i: d[i] | d[i + 1] << 8
    return dict(running=d[0], count=u16(1), k_min=d[3], k_max=d[4], last_mask=u16(5),
                last_k=d[7], last_cable=d[8], count_c0=u16(9), count_c1=u16(11),
                k_min_c0=d[13], k_max_c0=d[14], k_min_c1=d[15], k_max_c1=d[16],
                nonmono=u16(17), last_p76=d[19])


def lpdlog_buckets(d):
    """BUCKETS data -> (running, last_p76, [(count, k_min, k_max, k_sum)] x 4),
    bucket = cable x 2 + p76."""
    u16 = lambda i: d[i] | d[i + 1] << 8
    return d[0], d[1], [(u16(2 + 6 * b), d[4 + 6 * b], d[5 + 6 * b], u16(6 + 6 * b)) for b in range(4)]


class TestK530RfbLpd(unittest.TestCase):
    """LPD and LPDLOG. The simulator does not model the detector: the tests
    break on rfb_lpd_below() (the only LPDF read) and set LPDF by hand for
    the levels VDD is "below". delay_us is patched to RET (no time passes)."""

    def setUp(self):
        KB.matrix.clear()
        KB.boot()

    def tearDown(self):
        KB.set_cable(True)    # the default: P7.5 high
        KB.cmd("delete")

    def set_cable(self, level):
        KB.set_cable(bool(level))

    def run_forced(self, below, loops):
        """Run `loops` main loop passes. At each rfb_lpd_below() hit, set LPDF
        if below(level) (level = LPDSEL). Returns [(LPDSEL, LPDCON as seen)]."""
        bel, loop = KB._a("rfb_lpd_below"), KB._a("kb_update_switches")
        hits = []
        out = KB.batch(["delete", "break 0x%x" % bel, "break 0x%x %d" % (loop, loops), "run"])[-1]
        try:
            while KB.stopped_at(out) == bel:
                sel, con = KB.get_sfr(LPDSEL), KB.get_sfr(LPDCON)
                hits.append((sel, con))
                KB.set_sfr(LPDCON, (con | LPDF) if below(sel) else (con & ~LPDF))
                out = KB.batch(["run"])[-1]
            self.assertEqual(KB.stopped_at(out), loop)
        finally:
            KB.cmd("delete")
        return hits

    def lpd_forced(self, seq, below):
        KB.rfb_submit(seq, OP_LPD)
        hits = self.run_forced(below, 1)
        return KB.rfb_result(), hits

    def assert_lpd_off(self):
        self.assertEqual(KB.get_sfr(LPDCON), 0, "LPD left on")
        self.assertEqual(KB.get_sfr(LPDSEL), 0, "LPDSEL not back to 0")
        self.assertEqual(KB.get_sfr(IEN0) & ELPD_BIT, 0, "LPD interrupt enabled")

    def test_symbols_present(self):
        for name in ("rfb_lpd_sweep", "rfb_lpd_below", "rfb_lpd_log_tick", "rfb_p76_apply"):
            self.assertTrue(name in KB.sym, f"firmware has no {name}")

    def test_lpd_off_at_boot(self):
        KB.run_main_loops(5)
        self.assert_lpd_off()

    def test_lpd_sweep_order_and_mask(self):
        """VDD 3.30 V (below levels 7..15, 3.45 V up): one LPDF read per level
        0..15 in order, each with LPD enabled; mask 0xFF80, k 7; LPD off
        after, ELPD never set."""
        for cable in (1, 0):
            with self.subTest(cable=cable):
                self.set_cable(cable)
                (status, n, data), hits = self.lpd_forced(0x30 + cable, lambda lvl: lvl >= 7)
                self.assertEqual((status, n), (ST_OK, 4))
                self.assertEqual([s for s, _ in hits], list(range(16)))
                for s, con in hits:
                    self.assertEqual(con & LPDEN, LPDEN, f"level {s}: LPD not enabled")
                self.assertEqual(data, [0x80, 0xFF, 7, cable])
                self.assert_lpd_off()

    def test_lpd_extremes_and_nonmonotonic(self):
        for below, mask in ((lambda lvl: False, 0x0000), (lambda lvl: True, 0xFFFF),
                            (lambda lvl: lvl in (3, 9, 10), 0x0608)):
            (status, n, data), hits = self.lpd_forced(0x40, below)
            with self.subTest(mask=hex(mask)):
                self.assertEqual(status, ST_OK)
                self.assertEqual(data[:3], [mask & 0xFF, mask >> 8, lpd_k(mask)])
                self.assert_lpd_off()

    def test_lpdlog_bad_arg(self):
        status, n, _ = KB.rfb_exec(0x50, OP_LPDLOG, 4)
        self.assertEqual((status, n), (ST_BAD_ARG, 0))

    def test_lpdlog_sampler(self):
        """START, then background sweeps every 100 ms tick of the time base
        with no host request: stats per sample and per cable level; a USB
        suspend and bus reset in between change nothing; STOP keeps the stats
        and ends the sweeps; START resets them."""
        st, n, d = KB.rfb_exec(0x51, OP_LPDLOG, LPDLOG_START)
        self.assertEqual((st, n), (ST_OK, LPDLOG_LEN))
        s = lpdlog_decode(d)
        self.assertEqual((s["running"], s["count"], s["k_min"], s["k_max"], s["last_k"], s["last_cable"],
                          s["last_p76"]), (1, 0, 0xFF, 0, 0xFF, 0xFF, 0xFF))
        st, n, d = KB.rfb_exec(0x5A, OP_LPDLOG, LPDLOG_BUCKETS)
        self.assertEqual((st, n), (ST_OK, LPDLOG_BKT_LEN))
        self.assertEqual(lpdlog_buckets(d), (1, 0xFF, [(0, 0xFF, 0, 0)] * 4))

        # Sample 1: cable 1, VDD below level 7 up. The sweep comes with the
        # first 100 ms tick (10 time base steps) after START, not a step before.
        self.set_cable(1)
        self.assertEqual(run_ticks(KB, 1, lambda lvl: lvl >= 7, early=True), [])
        hits = run_ticks(KB, 1, lambda lvl: lvl >= 7)
        self.assertEqual([h[0] for h in hits], list(range(16)))
        self.assert_lpd_off()

        # A USB suspend and a bus reset (cable cut and back): state kept.
        _irq(KB, usbif1=SUSPIF)
        _irq(KB, usbif1=USBRSTIF)
        KB.cmd("pc 0x%x" % KB._a("kb_update_switches"))

        # Sample 2: cable 0, VDD below level 5 up. Sample 3: cable 0,
        # non-monotonic mask.
        self.set_cable(0)
        self.assertEqual(len(run_ticks(KB, 1, lambda lvl: lvl >= 5)), 16)
        self.assertEqual(len(run_ticks(KB, 1, lambda lvl: lvl in (6, 12))), 16)
        self.assert_lpd_off()

        st, n, d = KB.rfb_exec(0x52, OP_LPDLOG, LPDLOG_READ)
        self.assertEqual((st, n), (ST_OK, LPDLOG_LEN))
        s = lpdlog_decode(d)
        # P7.6 mirrors !cable (boot mode): p76 = 1 for the cable 0 samples.
        self.assertEqual(s, dict(running=1, count=3, k_min=5, k_max=7, last_mask=0x1040, last_k=6,
                                 last_cable=0, count_c0=2, count_c1=1, k_min_c0=5, k_max_c0=6,
                                 k_min_c1=7, k_max_c1=7, nonmono=1, last_p76=1))
        # BUCKETS reads only: c0 p1 has samples 2 and 3, c1 p0 sample 1.
        st, n, d = KB.rfb_exec(0x5B, OP_LPDLOG, LPDLOG_BUCKETS)
        self.assertEqual(lpdlog_buckets(d), (1, 1, [(0, 0xFF, 0, 0), (2, 5, 6, 11), (1, 7, 7, 7),
                                                    (0, 0xFF, 0, 0)]))
        self.assertEqual(lpdlog_decode(KB.rfb_exec(0x5C, OP_LPDLOG, LPDLOG_READ)[2]), s)

        # STOP: stats kept, no more sweeps.
        st, n, d = KB.rfb_exec(0x53, OP_LPDLOG, LPDLOG_STOP)
        self.assertEqual(lpdlog_decode(d), dict(s, running=0))
        self.assertEqual(run_steps(KB, 2 * TICK_STEPS), [])
        self.assertEqual(lpdlog_decode(KB.rfb_exec(0x54, OP_LPDLOG, LPDLOG_READ)[2]), dict(s, running=0))
        self.assert_lpd_off()

        # START again: stats reset.
        s = lpdlog_decode(KB.rfb_exec(0x55, OP_LPDLOG, LPDLOG_START)[2])
        self.assertEqual((s["running"], s["count"], s["count_c0"], s["nonmono"]), (1, 0, 0, 0))
        KB.rfb_exec(0x56, OP_LPDLOG, LPDLOG_STOP)


# --- INFO (flash info block, read-only) -------------------------------------
OP_INFO = 0x0D
FLASHCON, FAC = 0xA7, 0x01
EA_BIT = 0x80                 # IEN0.7
INFO_AREAS = [(0x1006, 4), (0x1100, 4), (0x1209, 5), (0x127B, 5), (0x1000, 4), (0x1004, 2), (0x103C, 4)]
IB_REGS = range(0xF2, 0xF8)   # IB_CON1..IB_CON5, XPAGE


class TestK530RfbInfo(unittest.TestCase):
    """INFO reads the info block with flash_read_into(FLASH_DATA, ...) only.
    The simulator does not model FAC (MOVC reads code space either way), so
    the tests check the call sequence, FLASHCON/EA around the MOVC reads, and
    that no flash erase/program commit happens."""

    def setUp(self):
        KB.matrix.clear()
        KB.boot()

    def tearDown(self):
        KB.cmd("delete")

    def first_movc(self):
        lo, hi = KB._a("flash_read_into"), map_code_end(KB, "flash_read_into")
        code = K530Sim.parse_dump(KB.cmd("dump rom 0x%x 0x%x" % (lo, hi)))
        return next(a for a in range(lo, hi + 1) if code.get(a) == 0x93)   # MOVC A,@A+DPTR

    def test_info_reads_only(self):
        self.assertEqual(KB.get_sfr(FLASHCON), 0)
        ib_before = [KB.get_sfr(r) for r in IB_REGS]
        KB.rfb_submit(0x60, OP_INFO)
        entry, movc, loop = KB._a("flash_read_into"), self.first_movc(), KB._a("kb_update_switches")
        calls, movcs, log = [], [], []
        out = KB.batch(["delete"] + leds.flash_log(KB) + ["break 0x%x" % entry, "break 0x%x" % movc,
                                                         "break 0x%x" % loop, "run"])[-1]
        log.append(out)
        while KB.stopped_at(out) in (entry, movc):
            if KB.stopped_at(out) == entry:
                sp = KB.get_sfr(SP)
                st = KB.get_iram(sp - 6, 6)          # len, dst lo/hi, addr lo/hi, (ret)
                window = K530Sim.parse_dump(KB.cmd("dump sfr 0x%02x 0x%02x" % (DPL, DPL)))[DPL]
                calls.append((window, st[3] | st[4] << 8, st[0]))
            else:
                movcs.append((KB.get_sfr(FLASHCON), KB.get_sfr(IEN0) & EA_BIT))
            out = KB.batch(["run"])[-1]
            log.append(out)
        self.assertEqual(KB.stopped_at(out), loop)
        self.assertEqual(leds.flash_ops("".join(log)), [], "flash erase/program commit")
        self.assertEqual(calls, [(1, a, n) for a, n in INFO_AREAS])     # FLASH_DATA = 1
        self.assertEqual(len(movcs), sum(n for _, n in INFO_AREAS))
        self.assertTrue(all(m == (FAC, 0) for m in movcs), movcs)
        self.assertEqual(KB.get_sfr(FLASHCON), 0, "FLASHCON not restored")
        self.assertEqual([KB.get_sfr(r) for r in IB_REGS], ib_before, "IB_CON/XPAGE written")
        self.assertNotEqual(KB.get_sfr(IEN0) & EA_BIT, 0, "interrupts left off")
        status, n, data = KB.rfb_result()
        self.assertEqual((status, n), (ST_OK, 28))
        want = []
        for a, ln in INFO_AREAS:          # no FAC model: the code bytes at those addresses
            rom = K530Sim.parse_dump(KB.cmd("dump rom 0x%x 0x%x" % (a, a + ln - 1)))
            want += [rom[a + i] for i in range(ln)]
        self.assertEqual(data, want)


# --- P76 (P7.6 LDO_CTRL control) ---------------------------------------------
OP_P76 = 0x0E
P76_LOW, P76_HIGH, P76_MIRROR, P76_PULSE, P76_READ = 0, 1, 2, 3, 0xFF
P76_LEN = 9
P7_6 = 0x40


def p76_decode(d):
    return dict(mode=d[0], level=d[1], cable=d[2], low=d[3], period=d[4], count_left=d[5],
                done=d[6] | d[7] << 8, tick=d[8])


class TestK530RfbP76(unittest.TestCase):
    """P76: P7.6 driven LOW / HIGH / MIRROR (!P7.5, the boot mode) / PULSE
    (a firmware-timed schedule that always ends in MIRROR). delay_us is
    patched to RET: a tick is 10 steps of the PWM2 time base (simulated)."""

    def setUp(self):
        KB.matrix.clear()
        KB.boot()

    def tearDown(self):
        KB.set_cable(True)
        KB.cmd("delete")

    def latch(self):
        return 1 if KB.get_sfr(P7) & P7_6 else 0

    def p76(self, seq, *params):
        return KB.rfb_exec(seq, OP_P76, *params)

    def state(self):
        st, n, d = self.p76(0x7F, P76_READ)
        self.assertEqual((st, n), (ST_OK, P76_LEN))
        return p76_decode(d)

    def test_p76_boot_mirrors_cable(self):
        for cable in (1, 0, 1):
            with self.subTest(cable=cable):
                KB.set_cable(cable)
                KB.run_main_loops(2)
                self.assertEqual(self.latch(), 1 - cable)
                s = self.state()
                self.assertEqual((s["mode"], s["level"], s["cable"]), (P76_MIRROR, 1 - cable, cable))
        self.assertEqual(KB.get_sfr(P7CR) & P7_6, P7_6, "P7.6 not an output")

    def test_p76_low_high_mirror(self):
        for cable in (0, 1):
            KB.set_cable(cable)
            for mode, want in ((P76_LOW, 0), (P76_HIGH, 1), (P76_MIRROR, 1 - cable)):
                with self.subTest(cable=cable, mode=mode):
                    st, n, d = self.p76(0x70 + mode, mode)
                    self.assertEqual((st, n), (ST_OK, P76_LEN))
                    self.assertEqual(p76_decode(d)["mode"], mode)
                    self.assertEqual(p76_decode(d)["level"], want)
                    self.assertEqual(self.latch(), want)
                    KB.run_main_loops(3)    # held across main loop passes
                    self.assertEqual(self.latch(), want)
                    self.assertEqual(self.state()["mode"], mode)

    def test_p76_bad_args_change_nothing(self):
        KB.set_cable(0)
        self.p76(0x60, P76_HIGH)
        before = self.state()
        for params in ((4,), (0xFE,), (P76_PULSE, 0, 0, 1), (P76_PULSE, 3, 3, 0),
                       (P76_PULSE, 3, 2, 0), (P76_PULSE, 3, 0, 0), (P76_PULSE, 3, 0, 2)):
            with self.subTest(params=params):
                self.assertEqual(self.p76(0x61, *params), (ST_BAD_ARG, 0, []))
                self.assertEqual(self.latch(), 1)
                self.assertEqual(self.state(), before)

    def levels_per_tick(self, ticks):
        """P7.6 latch after each of `ticks` background ticks."""
        out = []
        for _ in range(ticks):
            run_ticks(KB, 1)
            out.append(self.latch())
        return out

    def test_p76_single_pulse_restores(self):
        KB.set_cable(0)
        st, n, d = self.p76(0x62, P76_PULSE, 2, 0, 1)
        self.assertEqual((st, n), (ST_OK, P76_LEN))
        s = p76_decode(d)
        self.assertEqual((s["mode"], s["level"], s["low"], s["period"], s["count_left"], s["done"]),
                         (P76_PULSE, 0, 2, 0, 1, 0))
        self.assertEqual(self.latch(), 0)
        # Low for two whole ticks (not one pass early), then MIRROR (= 1, no cable).
        run_ticks(KB, 1, early=True)
        self.assertEqual(self.latch(), 0)
        self.assertEqual(self.levels_per_tick(3), [0, 1, 1])
        s = self.state()
        self.assertEqual((s["mode"], s["done"], s["count_left"]), (P76_MIRROR, 1, 0))

    def test_p76_pulse_train_without_usb(self):
        """low 1, period 3, count 2: 0 1 1 0 1 1, then MIRROR. A USB suspend
        and bus reset in between change nothing (the firmware runs it)."""
        KB.set_cable(0)
        self.assertEqual(self.p76(0x63, P76_PULSE, 1, 3, 2)[0], ST_OK)
        lv = []
        for t in range(7):
            if t == 2:
                _irq(KB, usbif1=SUSPIF)
                _irq(KB, usbif1=USBRSTIF)
                KB.cmd("pc 0x%x" % KB._a("kb_update_switches"))
            lv.append(self.latch())
            run_ticks(KB, 1)
        self.assertEqual(lv, [0, 1, 1, 0, 1, 1, 1])
        s = self.state()
        self.assertEqual((s["mode"], s["done"]), (P76_MIRROR, 2))

    def test_p76_endless_until_mode_change(self):
        KB.set_cable(0)
        self.assertEqual(self.p76(0x64, P76_PULSE, 1, 2, 0)[0], ST_OK)
        self.assertEqual(self.levels_per_tick(5), [1, 0, 1, 0, 1])
        s = self.state()
        self.assertEqual((s["mode"], s["done"], s["count_left"]), (P76_PULSE, 2, 0))
        self.assertEqual(self.p76(0x65, P76_MIRROR)[0], ST_OK)
        self.assertEqual(self.levels_per_tick(2), [1, 1])

    def test_p76_pulse_with_cable_low_phase_only(self):
        """With cable power the high phase is MIRROR = 0, so the whole train is 0."""
        KB.set_cable(1)
        self.assertEqual(self.p76(0x66, P76_PULSE, 1, 2, 2)[0], ST_OK)
        self.assertEqual(self.levels_per_tick(5), [0, 0, 0, 0, 0])
        self.assertEqual(self.state()["mode"], P76_MIRROR)

    def test_lpdlog_buckets_follow_pulses(self):
        """LPDLOG + endless pulse (low 1, period 2), cable 0: each sample sees
        the level of the tick before it, alternating p76 0 / 1."""
        lpd = TestK530RfbLpd("test_symbols_present")
        KB.set_cable(0)
        self.assertEqual(self.p76(0x67, P76_PULSE, 1, 2, 0)[0], ST_OK)
        self.assertEqual(KB.rfb_exec(0x68, OP_LPDLOG, LPDLOG_START)[0], ST_OK)
        # k 5 while P7.6 = 0 (tick 0 of each period), k 15 while 1.
        seen = []
        for _ in range(4):
            lvl = self.latch()
            hits = run_ticks(KB, 1, lambda l, lvl=lvl: l >= (15 if lvl else 5))
            self.assertEqual(len(hits), 16)
            seen.append(lvl)
        self.assertEqual(seen, [0, 1, 0, 1])
        run, last, b = lpdlog_buckets(KB.rfb_exec(0x69, OP_LPDLOG, LPDLOG_BUCKETS)[2])
        self.assertEqual((run, last), (1, 1))
        self.assertEqual(b, [(2, 5, 5, 10), (2, 15, 15, 30), (0, 0xFF, 0, 0), (0, 0xFF, 0, 0)])
        KB.rfb_exec(0x6A, OP_LPDLOG, LPDLOG_STOP)
        KB.rfb_exec(0x6B, OP_P76, P76_MIRROR)


# --- LEDS (LED drain on the default layout's driver) -------------------------
PROTO_H = Path(__file__).resolve().parent.parent / "src/keyboards/redragon-k530-pro/layouts/rfbridge/rfbridge_proto.h"
OP_LEDS = 0x10
EA_BIT_IEN0 = 0x80


class TestK530RfbLeds(unittest.TestCase):
    """LED drain: the default layout's RGB matrix driver with FX_SOLID white
    at a host brightness, run by the timer 2 tick. Each subframe raises
    exactly one sink; OFF stops the tick and leaves every sink low and the
    PWMs parked; link bursts run with interrupts off while it is on."""

    def setUp(self):
        KB.matrix.clear()
        KB.boot()

    def tearDown(self):
        KB.cmd("delete")
        KB.set_cable(True)

    def snap(self):
        return leds.Regs("\n".join(KB.batch(leds.SNAPSHOT.split(";"))))

    def test_leds_brightness_clamped(self):
        mx = int(re.search(r"#define RFB_LEDS_BRIGHTNESS_MAX\s+(\d+)", PROTO_H.read_text()).group(1))
        self.assertLessEqual(mx, 255)
        st, n, d = KB.rfb_exec(0x86, OP_LEDS, 1, 0xFF)
        self.assertEqual((st, d[:2]), (ST_OK, [1, mx]))
        r = leds.snapshots_after(KB, "led_enable_sink", 3)
        self.assertTrue(all(set(x.column_duties().values()) == {mx} for x in r))
        KB.run_main_loops(1)
        KB.rfb_exec(0x87, OP_LEDS, 0, 0)

    def test_leds_bad_arg(self):
        self.assertEqual(KB.rfb_exec(0x80, OP_LEDS, 2, 0x40), (ST_BAD_ARG, 0, []))
        self.assertEqual(KB.get_sfr(IEN0) & ET2_BIT, 0)

    def test_leds_on_one_sink_per_subframe_then_off(self):
        st, n, d = KB.rfb_exec(0x81, OP_LEDS, 1, 0x40)
        self.assertEqual((st, n, d), (ST_OK, 3, [1, 0x40, 1]))
        self.assertNotEqual(KB.get_sfr(IEN0) & ET2_BIT, 0, "tick interrupt off")
        snaps = leds.snapshots_after(KB, "led_enable_sink", 30)
        seen = set()
        for i, r in enumerate(snaps):
            high = r.sinks_high()
            self.assertEqual(len(high), 1, f"subframe {i}: sinks high {high}")
            seen |= high
            self.assertEqual(set(r.column_duties().values()), {0x40}, f"subframe {i}: duties")
        self.assertEqual(len(seen), 15, f"not every (row, plane) was lit: {sorted(seen)}")

        KB.run_main_loops(1)    # out of the tick ISR, back at the main loop
        st, n, d = KB.rfb_exec(0x82, OP_LEDS, 0, 0)
        self.assertEqual((st, d), (ST_OK, [0, 0x40, 0]))
        for when in ("at once", "after 20 main loops"):
            if when != "at once":
                KB.run_main_loops(20)
            r = self.snap()
            with self.subTest(when=when):
                self.assertEqual(r.sinks_high(), set())
                self.assertEqual(r.pwm_outputs_on(), [])
                self.assertEqual(KB.get_sfr(IEN0) & ET2_BIT, 0)
                self.assertEqual(KB.get_sfr(T2CON) & TR2_BIT, 0)

    def test_leds_link_bursts_without_interrupts(self):
        """While the drain is on, a FRAME runs its bits with EA = 0; off, with
        EA = 1 again (as before)."""
        rel = KB._a("rfb_sck_release")
        for on, want in ((1, 0), (0, EA_BIT_IEN0)):
            with self.subTest(on=on):
                KB.rfb_exec(0x83, OP_LEDS, on, 0x20)
                KB.rfb_exec(0x84, OP_LOAD, 0, 0x0A, 0, 0, 0)
                KB.rfb_submit(0x85, OP_FRAME, 3)
                out = KB.batch(["delete", "break 0x%x" % rel, "run"])[-1]
                self.assertEqual(KB.stopped_at(out), rel)
                self.assertEqual(KB.get_sfr(IEN0) & EA_BIT_IEN0, want)
                KB.run_main_loops(1)
                self.assertEqual(KB.rfb_result()[0], ST_OK)


# --- TLOG (time series in XRAM, BT telemetry) ---------------------------------
OP_TLOG = 0x0F
TL_READ, TL_START, TL_STOP, TL_RECORDS, TL_BTCFG, TL_SAMPLE, TL_PROBECFG = 0, 1, 2, 3, 4, 5, 6
NO = (0xFF, 0xFF, 0xFF, 0xFF)   # k_lit, k_blank0, k_blank50, k_blank2 without probe
TL_F_BT, TL_F_ALWAYS, TL_F_LINK_ONCE, TL_F_LINK_EACH, TL_F_WAKE = 1, 2, 4, 8, 0x10
R_CABLE, R_P76, R_LEDS, R_PULSE, R_BT, R_ACK = 1, 2, 4, 8, 0x10, 0x20
TLOG_CAP = 400


def tlog_header(d):
    u16 = lambda i: d[i] | d[i + 1] << 8
    return dict(running=d[0], flags=d[1], probe_ms=d[2], period=u16(3), total=u16(5), cap=u16(7),
                ticks=u16(9) | u16(11) << 16, next_in=u16(13), base=d[15], link=d[16],
                bursts=u16(17), acks=u16(19), rec_len=d[21], blank_ms=u16(22), mid_ms=u16(24))


def tlog_records(d):
    k = d[2]
    return d[0] | d[1] << 8, [tuple(d[3 + 6 * i:9 + 6 * i]) for i in range(k)]


def telemetry_frames(seq, rec, base=0x68):
    """The MOSI bytes of one telemetry burst (rfbridge_proto.h TLOG)."""
    b = [seq & 0xFF, seq >> 8] + list(rec) + [0]
    c = 0x5A
    for x in b:
        c ^= x
    b.append(c)

    def frame(payload):
        n = len(payload)
        return [0xAA, n] + payload + [(0x55 - (0xAA + n + sum(payload))) & 0xFF]

    out = []
    for f in range(5):
        nib = [b[2 * f] >> 4, b[2 * f] & 15, b[2 * f + 1] >> 4, b[2 * f + 1] & 15]
        out += frame([0x02, 0, base + 11 + f] + [base + x for x in nib] + [0] + [0] * 21)
    out += frame([0x02] + [0] * 6 + [1] + [0] * 21)
    return out


class TestK530RfbTlog(unittest.TestCase):
    def setUp(self):
        KB.matrix.clear()
        KB.boot()

    def tearDown(self):
        KB.cmd("delete")
        KB.set_cable(True)

    def tl(self, seq, *params):
        return KB.rfb_exec(seq, OP_TLOG, *params)

    def test_tlog_defaults(self):
        st, n, d = self.tl(0x90, TL_READ)
        self.assertEqual((st, n), (ST_OK, 26))
        self.assertEqual(tlog_header(d), dict(running=0, flags=0, probe_ms=0, period=100, total=0, cap=TLOG_CAP,
                                              ticks=0, next_in=100, base=0x68, link=2, bursts=0, acks=0,
                                              rec_len=6, blank_ms=2000, mid_ms=50))

    def test_tlog_bad_args(self):
        for params in ((TL_START, 0, 0, 0, 0), (TL_START, 1, 0, 201, 0), (TL_START, 1, 0, 0, 0x20),
                       (TL_BTCFG, 3, 2), (TL_BTCFG, 0xF1, 2), (TL_BTCFG, 0x68, 0), (TL_BTCFG, 0x68, 4),
                       (TL_PROBECFG, 5001 & 0xFF, 5001 >> 8), (TL_PROBECFG, 30, 0, 40, 0), (7,)):
            with self.subTest(params=params):
                self.assertEqual(self.tl(0x91, *params), (ST_BAD_ARG, 0, []))
        self.assertEqual(tlog_header(self.tl(0x92, TL_READ)[2])["running"], 0)

    def test_tlog_records_with_probe(self):
        """period 2 ticks, probe 5 ms, blank 30 ms, cable 0: each record is
        [k with P7.6 as driven, k_lit 0xFF (never measured), then with P7.6
        held 0: k_blank0 after the probe wait, k_blank50 one and k_blank2
        three time base steps after P7.6 = 0, flags]. P7.6 stays 0 during the
        wait (host ops still answer) and is back after it. USB suspend / bus
        reset in between change nothing."""
        KB.set_cable(0)
        self.assertEqual(self.tl(0x8F, TL_PROBECFG, 30, 0, 10, 0)[0], ST_OK)
        self.assertEqual(self.tl(0x93, TL_START, 2, 0, 5, 0)[0], ST_OK)

        def below(lvl):   # 4.65 V+ with P7.6 = 1, 2.85 V with P7.6 = 0
            return lvl >= (15 if KB.get_sfr(P7) & P7_6 else 3)

        self.assertEqual(len(run_steps(KB, 2 * TICK_STEPS, below)), 32)   # k_now, k_blank0
        self.assertEqual(KB.get_sfr(P7) & P7_6, 0, "P7.6 not held 0 during the wait")
        self.assertEqual(KB.rfb_exec(0x8E, 0x00)[0], ST_OK)               # PING during the wait
        self.assertEqual(KB.get_sfr(P7) & P7_6, 0)
        self.assertEqual(tlog_header(self.tl(0x8D, TL_READ)[2])["total"], 0)
        self.assertEqual(len(run_steps(KB, 3, below)), 32)                # k_blank50, k_blank2
        self.assertEqual(KB.get_sfr(P7) & P7_6, P7_6, "P7.6 not restored after the probe")
        _irq(KB, usbif1=SUSPIF)
        _irq(KB, usbif1=USBRSTIF)
        KB.cmd("pc 0x%x" % KB._a("kb_update_switches"))
        KB.set_cable(1)
        self.assertEqual(len(run_steps(KB, 2 * TICK_STEPS - 3, below)), 32)   # cable 1: mirror P7.6 = 0
        self.assertEqual(len(run_steps(KB, 3, below)), 32)
        h = tlog_header(self.tl(0x94, TL_READ)[2])
        self.assertEqual((h["running"], h["total"], h["ticks"], h["blank_ms"]), (1, 2, 4, 30))
        self.assertEqual(tlog_records(self.tl(0x95, TL_RECORDS, 0, 0)[2]),
                         (0, [(15, 0xFF, 3, 3, 3, R_P76), (3, 0xFF, 3, 3, 3, R_CABLE)]))
        self.assertEqual(tlog_records(self.tl(0x96, TL_RECORDS, 2, 0)[2]), (2, []))
        st, _, d = self.tl(0x97, TL_STOP)
        self.assertEqual(tlog_header(d)["running"], 0)
        self.assertEqual(run_steps(KB, 3 * TICK_STEPS, below), [])

    def test_tlog_probe_blanks_leds_and_restores(self):
        """LED drain on, battery: the LEDs go dark before P7.6 drops (at the
        first P7.6 = 0 write no sink is high and the PWMs are parked), stay
        dark (LED tick running) through k_blank0..k_blank2, and light again
        only BOOST_SETTLE_MS after P7.6 is back to 1. STOP during the wait
        releases P7.6 and the LEDs (again after the settle time) and drops
        the record."""
        KB.set_cable(0)
        KB.run_main_loops(2)
        run_steps(KB, SETTLE_STEPS + 1)                                   # boot settle time over
        KB.rfb_exec(0x80, OP_LEDS, 1, 255)
        self.assertIsNotNone(first_lit(KB, 2), "LEDs not lit on a settled boost")
        KB.run_main_loops(1)
        self.assertEqual(self.tl(0x81, TL_PROBECFG, 20, 0, 10, 0)[0], ST_OK)
        self.assertEqual(self.tl(0x82, TL_START, 0xFF, 0xFF, 5, 0)[0], ST_OK)
        force = KB._a("rfb_p76_force_low")
        KB.rfb_submit(0x83, OP_TLOG, TL_SAMPLE)
        out = KB.batch(["delete", "break 0x%x" % force, "commands delete", "run"])[-1]
        self.assertEqual(KB.stopped_at(out), force)                       # about to drop P7.6
        r = leds.Regs("\n".join(KB.batch(leds.SNAPSHOT.split(";"))))
        self.assertEqual((r.sinks_high(), r.pwm_outputs_on()), (set(), []), "lit when P7.6 drops")
        self.assertEqual(KB.get_sfr(P7) & P7_6, P7_6)
        sweep = KB._a("rfb_lpd_sweep")
        out = KB.batch(["delete", "break 0x%x" % sweep, "commands delete", "run"])[-1]
        self.assertEqual(KB.stopped_at(out), sweep)                       # k_blank0 sweep
        self.assertEqual(KB.get_sfr(P7) & P7_6, 0)
        KB.run_main_loops(1)
        self.assertIsNone(first_lit(KB, 1), "an LED is lit during the blank wait")
        self.assertNotEqual(KB.get_sfr(IEN0) & ET2_BIT, 0, "LED tick stopped")
        self.assertEqual(KB.get_sfr(P7) & P7_6, 0)
        run_steps(KB, 1)                                                  # k_blank2, then P7.6 back
        self.assertEqual(tlog_header(self.tl(0x84, TL_READ)[2])["total"], 1)
        self.assertEqual(KB.get_sfr(P7) & P7_6, P7_6)
        assert_lit_after_settle(self, time_now(KB))
        KB.run_main_loops(1)
        rec = tlog_records(self.tl(0x85, TL_RECORDS, 0, 0)[2])[1][0]
        self.assertEqual(rec[1], 0xFF, "k_lit measured")
        self.assertEqual(rec[5] & (R_LEDS | R_P76), R_LEDS | R_P76)
        # STOP in the middle of a sequence
        KB.rfb_exec(0x86, OP_TLOG, TL_SAMPLE)
        self.assertEqual(KB.get_sfr(P7) & P7_6, 0)
        self.assertIsNone(first_lit(KB, 1))
        h = tlog_header(self.tl(0x87, TL_STOP)[2])
        self.assertEqual(h["total"], 1)
        self.assertEqual(KB.get_sfr(P7) & P7_6, P7_6)
        assert_lit_after_settle(self, time_now(KB))
        KB.run_main_loops(1)
        KB.rfb_exec(0x88, OP_LEDS, 0, 0)

    def test_tlog_probe_with_cable_unblanks_at_once(self):
        """Cable power: VUSB is USB 5 V, no settle wait after the probe."""
        KB.set_cable(1)
        KB.rfb_exec(0x80, OP_LEDS, 1, 255)
        self.assertEqual(self.tl(0x81, TL_PROBECFG, 10, 0, 0, 0)[0], ST_OK)
        self.assertEqual(self.tl(0x82, TL_START, 0xFF, 0xFF, 5, 0)[0], ST_OK)
        KB.rfb_exec(0x83, OP_TLOG, TL_SAMPLE)
        self.assertIsNone(first_lit(KB, 1))
        run_steps(KB, 1)
        self.assertEqual(tlog_header(self.tl(0x84, TL_READ)[2])["total"], 1)
        self.assertIsNotNone(first_lit(KB, 1), "not lit at once with cable power")
        KB.run_main_loops(1)
        KB.rfb_exec(0x85, OP_LEDS, 0, 0)

    def test_tlog_ring_wraps(self):
        """SAMPLE beyond the ring: RECORDS from 0 starts at the oldest held."""
        self.assertEqual(self.tl(0x98, TL_START, 0xFF, 0xFF, 0, 0)[0], ST_OK)
        KB.set_cable(0)
        for i in range(TLOG_CAP + 3):
            if i == TLOG_CAP + 2:
                KB.set_cable(1)
            KB.rfb_submit(0x99, OP_TLOG, TL_SAMPLE)
            KB.run_main_loops(1)
        h = tlog_header(KB.rfb_result()[2])
        self.assertEqual(h["total"], TLOG_CAP + 3)
        seq, recs = tlog_records(self.tl(0x9A, TL_RECORDS, 0, 0)[2])
        self.assertEqual((seq, len(recs)), (3, 4))
        seq, recs = tlog_records(self.tl(0x9B, TL_RECORDS, (TLOG_CAP + 1) & 0xFF, (TLOG_CAP + 1) >> 8)[2])
        self.assertEqual((seq, recs[:2]), (TLOG_CAP + 1, [(16,) + NO + (R_P76,), (16,) + NO + (R_CABLE,)]))

    def test_tlog_bt_telemetry_frames(self):
        """BT on: link-mode [0, 2] once, then 3 key frames and the empty one,
        bytes as telemetry_frames(); the second record has no link frame.
        With cable power and no ALWAYS: no frame."""
        self.assertEqual(self.tl(0xA0, TL_BTCFG, 0x68, 2)[0], ST_OK)
        self.assertEqual(self.tl(0xA1, TL_START, 0xFF, 0xFF, 0, TL_F_BT | TL_F_LINK_ONCE)[0], ST_OK)
        KB.set_cable(0)
        link = [0xAA, 3, 0x01, 0, 2, (0x55 - (0xAA + 3 + 1 + 2)) & 0xFF]
        KB.rfb_submit(0xA2, OP_TLOG, TL_SAMPLE)
        self.assertEqual(KB.capture_spi(), link + telemetry_frames(0, (16,) + NO + (R_P76,)))
        KB.rfb_submit(0xA3, OP_TLOG, TL_SAMPLE)
        self.assertEqual(KB.capture_spi(), telemetry_frames(1, (16,) + NO + (R_P76,)))
        KB.set_cable(1)
        KB.rfb_submit(0xA4, OP_TLOG, TL_SAMPLE)
        self.assertEqual(KB.capture_spi(), [])
        h = tlog_header(KB.rfb_result()[2])
        self.assertEqual((h["total"], h["bursts"], h["acks"]), (3, 2, 0))
        self.assertEqual(tlog_records(self.tl(0xA5, TL_RECORDS, 0, 0)[2])[1],
                         [(16,) + NO + (R_P76 | R_BT,), (16,) + NO + (R_P76 | R_BT,), (16,) + NO + (R_CABLE,)])

    def test_tlog_bt_always_and_base(self):
        self.assertEqual(self.tl(0xA6, TL_BTCFG, 0xA0, 3)[0], ST_OK)
        self.assertEqual(self.tl(0xA7, TL_START, 0xFF, 0xFF, 0, TL_F_BT | TL_F_ALWAYS)[0], ST_OK)
        KB.set_cable(1)
        KB.rfb_submit(0xA8, OP_TLOG, TL_SAMPLE)
        self.assertEqual(KB.capture_spi(), telemetry_frames(0, (16,) + NO + (R_CABLE,), base=0xA0))


class TestK530RfbTimeBase(unittest.TestCase):
    """The PWM2 bank is the 10 ms time base (no pin output, interrupt on
    vector 10); TLOG records come every `period` x 10 steps of it from START,
    with the LED drain (timer 2 tick, LED subframes) off and on."""

    def setUp(self):
        KB.matrix.clear()
        KB.boot()
        KB.run_main_loops(2)

    def tearDown(self):
        KB.cmd("delete")
        KB.set_cable(True)

    def test_pwm2_is_a_timer_without_pins(self):
        con = KB.get_xram(0xFF8C, 6)
        self.assertEqual(con[0] & 0xC7, 0x80 | 0x40 | 0x06, f"PWM20CON {con[0]:#04x}")
        self.assertTrue(all(c & 0x08 == 0 for c in con), "a PWM2 pin output is selected")
        hi, lo = KB.get_xram(0xFF9E)[0], KB.get_xram(0xFF9A)[0]
        self.assertEqual(hi << 8 | lo, 3750)
        self.assertNotEqual(KB.get_sfr(0xA9) & 0x08, 0, "IEN1.EPWM2 off")
        t = time_now(KB)
        run_steps(KB, 3)
        self.assertEqual((time_now(KB) - t) & 0xFFFF, 3)

    def record_times(self, n):
        """Time base value at each of the next n TLOG sweeps (no LPDLOG/probe:
        each record makes exactly one rfb_lpd_sweep call)."""
        sweep = KB._a("rfb_lpd_sweep")
        out, times = KB.batch(["delete", "break 0x%x" % sweep, "run"])[-1], []
        try:
            while len(times) < n:
                self.assertEqual(KB.stopped_at(out), sweep)
                times.append(time_now(KB))
                out = KB.batch(["run"])[-1] if len(times) < n else out
        finally:
            KB.cmd("delete")
        KB.run_main_loops(1)
        return times

    def test_tlog_period_from_time_base_leds_off_and_on(self):
        for leds_on in (0, 1):
            with self.subTest(leds=leds_on):
                KB.rfb_exec(0xB0, OP_LEDS, leds_on, 255)
                st, _, d = KB.rfb_exec(0xB1, OP_TLOG, TL_START, 1, 0, 0, 0)   # 100 ms
                self.assertEqual(st, ST_OK)
                t0 = time_now(KB)
                times = self.record_times(4)
                steps = [(b - a) & 0xFFFF for a, b in zip(times, times[1:])]
                self.assertEqual(steps, [TICK_STEPS] * 3, f"record times {times}")
                self.assertIn((times[0] - t0) & 0xFFFF, (TICK_STEPS - 1, TICK_STEPS))
                h = tlog_header(KB.rfb_exec(0xB2, OP_TLOG, TL_STOP)[2])
                self.assertEqual(h["total"], 4)
                self.assertEqual(h["ticks"], 4)
                if leds_on:
                    self.assertNotEqual(KB.get_sfr(IEN0) & ET2_BIT, 0, "LED tick not running")
                KB.rfb_exec(0xB3, OP_LEDS, 0, 0)


# --- LED power gate (boost first) ---------------------------------------------
LEDS_H = PROTO_H.parent / "rfb_leds.h"
BOOST_SETTLE_MS = int(re.search(r"#define BOOST_SETTLE_MS\s+(\d+)", LEDS_H.read_text()).group(1))
SETTLE_STEPS = -(-BOOST_SETTLE_MS // 10)   # whole 10 ms steps the firmware waits at least
ST_POWER = 4


def first_lit(kb, max_steps):
    """Run until an LED sink is raised (led_enable_sink: a lit subframe) or
    `max_steps` time base interrupts pass. Returns (time base, P7.6 latch,
    cable bit) at the first lit subframe, or None. Then runs on to the next
    main loop pass (kb_update_switches entry), so a later rfb_exec runs its op."""
    isr, sink = kb._a("rfb_time_interrupt_handler"), kb._a("led_enable_sink")
    out = kb.batch(["delete", "break 0x%x" % sink, "break 0x%x %d" % (isr, max_steps), "run"])[-1]
    pc = kb.stopped_at(out)
    kb.cmd("delete")
    hit = None
    if pc == sink:
        p7 = kb.get_sfr(P7)
        hit = time_now(kb), 1 if p7 & P7_6 else 0, 1 if p7 & 0x20 else 0
    else:
        assert pc == isr, "stopped at %r" % (pc,)
    kb.run_main_loops(1)
    return hit


def assert_lit_after_settle(tc, t_rise):
    """P7.6 went 1 (battery) at about time base t_rise: the LEDs stay dark for
    at least BOOST_SETTLE_MS (whole 10 ms steps), then light with P7.6 = 1
    (the frame buffer may still be rendering after an ON in the dark)."""
    hit = first_lit(KB, SETTLE_STEPS + 15)
    tc.assertIsNotNone(hit, "LEDs never lit again after the settle time")
    t, p76, cable = hit
    tc.assertEqual(p76, 1, "lit with P7.6 = 0")
    tc.assertGreaterEqual((t - t_rise) & 0xFFFF, SETTLE_STEPS, f"lit {(t - t_rise) & 0xFFFF} steps after P7.6 = 1")


class TestK530RfbBoostGate(unittest.TestCase):
    """Safety rule: on battery (P7.5 = 0) an LED sink is raised only while
    P7.6 = 1 and has been 1 for at least BOOST_SETTLE_MS (rfb_leds.h)."""

    def setUp(self):
        KB.matrix.clear()
        KB.boot()

    def tearDown(self):
        KB.cmd("delete")
        KB.set_cable(True)
        KB.run_main_loops(1)
        KB.rfb_exec(0xEF, OP_LEDS, 0, 0)
        KB.rfb_exec(0xEE, OP_P76, P76_MIRROR)

    def test_settle_constant(self):
        self.assertGreaterEqual(BOOST_SETTLE_MS, 50)

    def test_boot_on_battery_p76_high_before_any_led(self):
        """Boot on battery: P7.6 is 1 from user_init on; LEDS ON at once
        lights nothing before BOOST_SETTLE_MS of the time base."""
        KB.set_cable(0)
        KB.boot()
        self.assertEqual(KB.get_sfr(P7) & P7_6, P7_6)
        KB.run_main_loops(1)
        t0 = time_now(KB)
        self.assertLessEqual(t0, 1)
        self.assertEqual(KB.rfb_exec(0xE0, OP_LEDS, 1, 255)[0], ST_OK)
        assert_lit_after_settle(self, 0)

    def test_leds_on_refused_with_p76_low_on_battery(self):
        KB.set_cable(0)
        self.assertEqual(KB.rfb_exec(0xE1, OP_P76, P76_LOW)[0], ST_OK)
        self.assertEqual(KB.rfb_exec(0xE2, OP_LEDS, 1, 255), (ST_POWER, 0, []))
        self.assertEqual(KB.get_sfr(IEN0) & ET2_BIT, 0, "LED tick started")
        self.assertIsNone(first_lit(KB, 3))
        KB.set_cable(1)                                                   # with cable power: allowed
        KB.run_main_loops(1)
        self.assertEqual(KB.rfb_exec(0xE3, OP_LEDS, 1, 255)[0], ST_OK)
        self.assertIsNotNone(first_lit(KB, 1))

    def test_cable_pulled_while_p76_low_blanks_until_high_and_settled(self):
        """Cable 1, P76 LOW, LEDs lit; cable pulled: dark at the next main
        loop pass and for as long as P7.6 stays 0; P76 HIGH: lit only after
        the settle time."""
        KB.set_cable(1)
        KB.rfb_exec(0xE4, OP_P76, P76_LOW)
        KB.rfb_exec(0xE5, OP_LEDS, 1, 255)
        self.assertIsNotNone(first_lit(KB, 1))
        KB.set_cable(0)
        KB.run_main_loops(2)
        r = leds.Regs("\n".join(KB.batch(leds.SNAPSHOT.split(";"))))
        self.assertEqual((r.sinks_high(), r.pwm_outputs_on()), (set(), []))
        self.assertIsNone(first_lit(KB, 2 * SETTLE_STEPS + 5), "lit on battery with P7.6 = 0")
        KB.rfb_exec(0xE6, OP_P76, P76_HIGH)
        assert_lit_after_settle(self, time_now(KB))

    def test_isr_guard_blanks_before_the_main_loop(self):
        """Cable pulled while P7.6 is 0 (mirror on cable) and the main loop has
        not seen it yet (as during a long op): the 10 ms time base ISR alone
        makes the gate DOWN and the effect FX_OFF; no sink is raised before
        the main loop's next P7.6 write."""
        KB.set_cable(1)
        KB.rfb_exec(0xE7, OP_LEDS, 1, 255)
        self.assertIsNotNone(first_lit(KB, 1))
        isr, loop, sink = (KB._a(n) for n in ("rfb_time_interrupt_handler", "kb_update_switches", "led_enable_sink"))
        out = KB.batch(["delete", "break 0x%x" % isr, "run"])[-1]
        self.assertEqual(KB.stopped_at(out), isr)
        KB.set_cable(0)
        self.assertEqual(KB.get_sfr(P7) & P7_6, 0)
        pwr = _map_addr(KB, r"_rfb_leds_pwr\s")
        self.assertEqual(KB.get_iram(pwr, 1)[0], 3)                        # CABLE until now
        out = KB.batch(["delete", "break 0x%x" % loop, "break 0x%x" % sink, "run"])[-1]
        self.assertEqual(KB.stopped_at(out), loop, "a sink was raised on battery with P7.6 = 0")
        KB.cmd("delete")
        self.assertEqual(KB.get_iram(pwr, 1)[0], 0, "ISR guard did not set DOWN")
        self.assertEqual(KB.get_sfr(P7) & P7_6, 0)                         # the main loop has not run yet
        KB.run_main_loops(1)
        self.assertEqual(KB.get_sfr(P7) & P7_6, P7_6)
        assert_lit_after_settle(self, time_now(KB))

    def test_cable_unplug_in_mirror_blanks_for_settle(self):
        """Mirror: unplug makes P7.6 go 0 -> 1 at the next main loop pass;
        the LEDs go dark at that pass and light BOOST_SETTLE_MS later."""
        KB.set_cable(1)
        KB.rfb_exec(0xE9, OP_LEDS, 1, 255)
        self.assertIsNotNone(first_lit(KB, 1))
        KB.run_main_loops(1)
        self.assertEqual(KB.get_sfr(P7) & P7_6, 0)
        KB.set_cable(0)
        KB.run_main_loops(2)
        t = time_now(KB)
        self.assertEqual(KB.get_sfr(P7) & P7_6, P7_6)
        r = leds.Regs("\n".join(KB.batch(leds.SNAPSHOT.split(";"))))
        self.assertEqual(r.sinks_high(), set())
        assert_lit_after_settle(self, t)

    def test_p76_pulse_blanks_low_phase_and_settle(self):
        """Battery, settled, LEDs lit; a 1-tick pulse: dark at once, dark for
        the low phase, lit BOOST_SETTLE_MS after P7.6 is 1 again."""
        KB.set_cable(0)
        KB.run_main_loops(1)
        run_steps(KB, SETTLE_STEPS + 1)
        KB.rfb_exec(0xEA, OP_LEDS, 1, 255)
        self.assertIsNotNone(first_lit(KB, 1))
        st, _, d = KB.rfb_exec(0xEB, OP_P76, P76_PULSE, 1, 0, 1)
        self.assertEqual((st, d[1]), (ST_OK, 0))
        t0 = time_now(KB)
        r = leds.Regs("\n".join(KB.batch(leds.SNAPSHOT.split(";"))))
        self.assertEqual((r.sinks_high(), r.pwm_outputs_on()), (set(), []))
        self.assertIsNone(first_lit(KB, TICK_STEPS - 1), "lit during the low phase")
        run_ticks(KB, 1)
        self.assertEqual(KB.get_sfr(P7) & P7_6, P7_6)
        assert_lit_after_settle(self, time_now(KB))
        hit = first_lit(KB, 1)
        self.assertGreaterEqual((hit[0] - t0) & 0xFFFF, TICK_STEPS + SETTLE_STEPS - 1)

    def test_p76_low_while_lit_on_battery_then_high(self):
        KB.set_cable(0)
        KB.run_main_loops(1)
        run_steps(KB, SETTLE_STEPS + 1)
        KB.rfb_exec(0xEC, OP_LEDS, 1, 255)
        self.assertIsNotNone(first_lit(KB, 1))
        KB.run_main_loops(1)
        self.assertEqual(KB.rfb_exec(0xED, OP_P76, P76_LOW)[0], ST_OK)
        r = leds.Regs("\n".join(KB.batch(leds.SNAPSHOT.split(";"))))
        self.assertEqual((r.sinks_high(), r.pwm_outputs_on()), (set(), []))
        self.assertIsNone(first_lit(KB, 2 * SETTLE_STEPS), "lit with P7.6 = 0 on battery")
        KB.rfb_exec(0xEE, OP_P76, P76_MIRROR)
        assert_lit_after_settle(self, time_now(KB))

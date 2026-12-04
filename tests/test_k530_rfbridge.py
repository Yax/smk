#!/usr/bin/env python3
"""Redragon K530 Pro: the RF bridge test image (layout `rfbridge`). It boots
to the main loop, never marks the settings dirty from its keymap, and leaves
every BK3632 link line an input at boot (nothing goes to the BK3632 until the
host asks).

Run from the repo root (inside `nix develop`, after building firmware):

    meson compile -C build redragon-k530-pro_rfbridge_smk.hex
    python3 -m unittest discover -s tests -p test_k530_rfbridge.py

Override the image with SMK_K530_RFBRIDGE_FIRMWARE. One simulator session
serves the whole module. Row/col are smk matrix indices (stock row - 1).
"""

import unittest

from sim import Sim, find_board_firmware, read_intel_hex
from devices import K530Sim, P5, P7

FIRMWARE = find_board_firmware("redragon-k530-pro", "rfbridge")

# SH68F90 SFRs (src/sino51lib/sh68f90/sh68f90.h)
P0CR, P4CR, P7CR = 0xE1, 0xE5, 0xD1
DPL = 0x82   # SDCC passes a function's first uint8_t argument in DPL

# The 61 switches (as test_k530_early_isp.py): every position but these KC_NO ones.
NO_SWITCH = {(12, 2), (11, 3), (12, 3), (3, 4), (4, 4), (6, 4), (7, 4), (10, 4), (11, 4)}
KEYS = [(c, r) for r in range(5) for c in range(14) if (c, r) not in NO_SWITCH]
ESC = (0, 0)

SCANS = 3   # full key scans per press and per release (as test_k530_leds.drive)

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


def run_scans(kb, n, stops=()):
    """Run n full key scans (user_matrix_scan_post hits) with the keys in
    kb.matrix.pressed held, or until one of the `stops` addresses is hit. The
    unit is a scan, not a main loop: a scan spans a varying number of main
    loops, so a press held for a fixed number of loops can be released before
    the debounce sees it. The main loop handles a scan's changes long before
    the next scan ends.
    uCsim pulls a pressed key's row low whenever the firmware selects its
    column: a never-true condition on user_matrix_col_select stages the row
    levels of the selected column (DPL), user_matrix_col_deselect restores the
    idle levels (as test_k530_leds.drive). Returns the address it stopped at."""
    idle7, idle5 = kb.matrix.levels(None)
    e7, e5 = "%d" % idle7, "%d" % idle5
    for col in sorted({c for c, _ in kb.matrix.pressed}):
        p7, p5 = kb.matrix.levels(col)
        e7 += "-(sfr[0x%x]==%d)*%d" % (DPL, col, idle7 - p7)
        e5 += "-(sfr[0x%x]==%d)*%d" % (DPL, col, idle5 - p5)
    stage = lambda v7, v5: '"(xram[0x%x]=%s)*0+(xram[0x%x]=%s)*0"' % (kb.PIN_STAGE[P7], v7, kb.PIN_STAGE[P5], v5)
    post = kb._a("user_matrix_scan_post")
    out = kb.batch(["delete",
                    "set mem xram 0x%x 0x%02x" % (kb.PIN_STAGE[P7], idle7),
                    "set mem xram 0x%x 0x%02x" % (kb.PIN_STAGE[P5], idle5),
                    "break 0x%x 1 if %s" % (kb._a("user_matrix_col_select"), stage(e7, e5)),
                    "break 0x%x 1 if %s" % (kb._a("user_matrix_col_deselect"), stage(idle7, idle5))]
                   + ["break 0x%x" % a for a in stops]
                   + ["break 0x%x %d" % (post, n), "run"])[-1]
    kb.cmd("delete")
    return kb.stopped_at(out)


class TestK530Rfbridge(unittest.TestCase):
    def setUp(self):
        KB.matrix.clear()
        KB.boot()

    def test_boots_to_main_loop(self):
        # boot() stops at the first kb_update_switches; the loop keeps coming
        # round and scanning keys.
        loop = KB._a("kb_update_switches")
        out = KB.batch(["delete", "break 0x%x 3" % loop, "run"])[-1]
        KB.cmd("delete")
        self.assertEqual(KB.stopped_at(out), loop)
        self.assertEqual(run_scans(KB, 1), KB._a("user_matrix_scan_post"))

    def test_banner_names_layout(self):
        self.assertIn("rfbridge", KB.console_text())

    def test_key_press_reaches_keymap(self):
        """Sanity check for the test below: SCANS key scans are enough for a
        press to reach layout_process_record."""
        lpr = KB._a("layout_process_record")
        KB.matrix.press(*ESC)
        self.assertEqual(run_scans(KB, SCANS, stops=[lpr]), lpr)

    def test_no_key_marks_settings_dirty(self):
        dirty = KB._a("settings_mark_dirty")
        post = KB._a("user_matrix_scan_post")
        self.assertEqual(len(KEYS), 61)
        for key in KEYS:
            with self.subTest(key=key):
                KB.matrix.press(*key)
                self.assertEqual(run_scans(KB, SCANS, stops=[dirty]), post, f"press {key}")
                KB.matrix.release(*key)
                self.assertEqual(run_scans(KB, SCANS, stops=[dirty]), post, f"release {key}")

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


if __name__ == "__main__":
    unittest.main()

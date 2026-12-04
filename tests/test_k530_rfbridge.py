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

from sim import Sim, find_board_firmware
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
        p0cr, p4cr, p7cr = KB.get_sfr(P0CR), KB.get_sfr(P4CR), KB.get_sfr(P7CR)
        # MOT P0.5, MOSI P0.7, SCK P4.7, CS P7.4: inputs
        self.assertEqual(p0cr & 0xA0, 0, f"P0CR 0x{p0cr:02x}: MOT/MOSI driven")
        self.assertEqual(p4cr & 0x80, 0, f"P4CR 0x{p4cr:02x}: SCK driven")
        self.assertEqual(p7cr & 0x10, 0, f"P7CR 0x{p7cr:02x}: CS driven")
        # MISO P0.6, ACK P4.2: never outputs
        self.assertEqual(p0cr & 0x40, 0, f"P0CR 0x{p0cr:02x}: MISO is an output")
        self.assertEqual(p4cr & 0x04, 0, f"P4CR 0x{p4cr:02x}: ACK is an output")


if __name__ == "__main__":
    unittest.main()

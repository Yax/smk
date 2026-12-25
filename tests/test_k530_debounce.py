#!/usr/bin/env python3
"""Redragon K530 Pro: key debounce (src/smk/matrix.c, QMK sym_defer_g; kbdef.h
MATRIX_DEBOUNCE_MS 5). A change reaches the keymap only once the raw matrix
has not changed for 5 ms; any raw change restarts one board-wide timer.

The firmware counts the time in scans: DEBOUNCE_SCANS scans of the shortest
scan period (SCAN_PERIOD_US: kbdef.h MATRIX_SCAN_PERIOD_US, a lower bound of
one key scan plus one 400 us LED subframe). The simulator's time does not match
the hardware's (12T core at 11.0592 MHz, the delay_us busy loops skipped), so
these tests step the firmware one scan at a time and convert scans to
hardware time with SCAN_PERIOD_US. The hardware bounce seen on Z and Right
Ctrl (press, release 1 ms later, press 1 ms later) is one scan per state.

Run from the repo root (inside `nix develop`, after building firmware):

    meson compile -C build redragon-k530-pro_default_smk.hex
    python3 -m unittest discover -s tests -p test_k530_debounce.py
"""

import math
import unittest
from pathlib import Path

from sim import Sim, find_board_firmware
from devices import K530Sim

FIRMWARE = find_board_firmware("redragon-k530-pro")
KBDEF = Path(__file__).resolve().parents[1] / "src/keyboards/redragon-k530-pro/kbdef.h"

DEBOUNCE_MS = 5          # the spec (QMK DEBOUNCE 5)
SCAN_PERIOD_US = 870     # shortest hardware scan period (kbdef.h states the same)

Z, P = (1, 3), (10, 1)   # different columns
KC_Z, KC_P = 0x1D, 0x13


def keys_of(report):
    return {k for k in report[2:] if k}


class TestK530Debounce(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if FIRMWARE is None:
            raise unittest.SkipTest("no redragon-k530-pro firmware .hex "
                                    "(build it: meson compile -C build redragon-k530-pro_default_smk.hex)")
        reason = Sim(firmware=FIRMWARE).available()
        if reason:
            raise unittest.SkipTest(reason)
        cls.kb = K530Sim(firmware=FIRMWARE)

    @classmethod
    def tearDownClass(cls):
        cls.kb.close()

    def setUp(self):
        kb = self.kb
        kb.matrix.clear()
        kb.boot()
        kb.mark_usb_configured()
        kb.clear_log()

    def scans(self, *states):
        """One full key scan per entry of `states` (the set of keys held
        during that scan), then SETTLE_SCANS more scans holding the last state. Returns the new EP1 reports and, per scan, how many of them
        were out when the scan had read the rows (a report accepted at scan n
        shows from entry n + 1 on: the main loop sends it after scan n)."""
        kb = self.kb
        before = len(kb.ep1_reports())
        seen = []
        tail = [states[-1]] * kb.SETTLE_SCANS
        for state in list(states) + tail:
            kb.matrix.clear()
            for k in state:
                kb.matrix.press(*k)
            kb.drive(1)
            seen.append(len(kb.ep1_reports()) - before)
        return kb.ep1_reports()[before:], seen

    def accepted_at(self, seen, first):
        """The scan whose change the main loop reported first, counted from
        scan index `first`: the report shows one entry later."""
        for i, n in enumerate(seen):
            if n:
                return i - 1 - first
        self.fail("no report")

    def test_kbdef_values(self):
        """The firmware's numbers are the ones these tests assume."""
        text = KBDEF.read_text()
        self.assertRegex(text, r"#define MATRIX_DEBOUNCE_MS\s+%d\b" % DEBOUNCE_MS)
        self.assertRegex(text, r"#define MATRIX_SCAN_PERIOD_US\s+%d\b" % SCAN_PERIOD_US)
        self.assertEqual(self.kb.DEBOUNCE_SCANS, math.ceil(DEBOUNCE_MS * 1000 / SCAN_PERIOD_US))

    def test_clean_press_timing(self):
        """Reported no earlier than 5 ms after the first scan that reads it,
        and no later than 5 ms + 2 scan periods after it became stable (at
        worst just after the scan before)."""
        reports, seen = self.scans((), (Z,))
        self.assertEqual([keys_of(r) for r in reports], [{KC_Z}])
        n = self.accepted_at(seen, 1)
        self.assertGreaterEqual(n * SCAN_PERIOD_US, DEBOUNCE_MS * 1000, f"accepted after {n} scans")
        self.assertLessEqual((n + 1) * SCAN_PERIOD_US, DEBOUNCE_MS * 1000 + 2 * SCAN_PERIOD_US,
                             f"accepted after {n} scans")

    def test_clean_release_timing(self):
        self.scans((Z,))
        reports, seen = self.scans((Z,), ())
        self.assertEqual([keys_of(r) for r in reports], [set()])
        n = self.accepted_at(seen, 1)
        self.assertGreaterEqual(n * SCAN_PERIOD_US, DEBOUNCE_MS * 1000, f"accepted after {n} scans")
        self.assertLessEqual((n + 1) * SCAN_PERIOD_US, DEBOUNCE_MS * 1000 + 2 * SCAN_PERIOD_US)

    def test_bouncing_press_one_report(self):
        """Down 1 ms, up 1 ms, down and stays: one press, no release."""
        reports, _ = self.scans((), (Z,), (), (Z,))
        self.assertEqual([keys_of(r) for r in reports], [{KC_Z}])

    def test_bouncing_release_one_report(self):
        """Up 1 ms, down 1 ms, up: one release."""
        self.scans((Z,))
        reports, _ = self.scans((Z,), (), (Z,), ())
        self.assertEqual([keys_of(r) for r in reports], [set()])

    def test_short_pulse_no_report(self):
        """A press shorter than 5 ms gives no report: 3 ms, and the longest
        pulse that is still shorter than DEBOUNCE_SCANS scans."""
        for scans in (3000 // SCAN_PERIOD_US, self.kb.DEBOUNCE_SCANS - 1):
            with self.subTest(scans=scans):
                self.assertGreater(scans, 0)
                reports, _ = self.scans(*([()] + [(Z,)] * scans + [()]))
                self.assertEqual(reports, [])

    def test_two_columns_same_scan(self):
        reports, _ = self.scans((), (Z, P))
        self.assertIn(len(reports), (1, 2))
        self.assertEqual(keys_of(reports[-1]), {KC_Z, KC_P})

    def test_second_key_2ms_later(self):
        """The second press restarts the timer: the first key must not be lost."""
        later = round(2000 / SCAN_PERIOD_US)
        reports, _ = self.scans((), *([(Z,)] * later), (Z, P))
        self.assertIn(len(reports), (1, 2))
        self.assertEqual(keys_of(reports[-1]), {KC_Z, KC_P})
        self.assertEqual(set().union(*(keys_of(r) for r in reports)), {KC_Z, KC_P})


if __name__ == "__main__":
    unittest.main()

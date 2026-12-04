#!/usr/bin/env python3
"""Redragon K530 Pro: boot, USB identity, keymap, layer keys and ISP report,
driven through the patched uCsim simulator.

Run from the repo root (inside `nix develop`, after building firmware):

    meson compile -C build redragon-k530-pro_default_smk.hex
    python3 -m unittest tests/test_k530_boot.py

Override the firmware with SMK_K530_FIRMWARE. Row/col are smk matrix indices
(stock row - 1).
"""

import unittest

from sim import Sim, find_board_firmware, get_descriptor, DESC_DEVICE
from devices import K530Sim, P7

FIRMWARE = find_board_firmware("redragon-k530-pro")
SIM = Sim(firmware=FIRMWARE) if FIRMWARE else None

P7CR = 0xd1

FN1 = (9, 4)
FN2 = (12, 4)
LGUI = (1, 4)
KEY_A = (1, 2)
KEY_Q = (1, 1)

# Row reads per full matrix scan: 14 columns x 2 samples. A few scans are
# enough for a press or release to reach matrix_task().
SCAN = 3 * 14 * 2


def setUpModule():
    if FIRMWARE is None:
        raise unittest.SkipTest("no redragon-k530-pro firmware .hex "
                                "(build it: meson compile -C build redragon-k530-pro_default_smk.hex)")
    reason = SIM.available()
    if reason:
        raise unittest.SkipTest(reason)


def keycodes(report):
    return [b for b in report[2:] if b]


class K530Case(unittest.TestCase):
    def setUp(self):
        self.kb = K530Sim(firmware=FIRMWARE)
        self.addCleanup(self.kb.close)
        self.kb.boot()
        self.kb.mark_usb_configured()

    def press(self, *keys):
        for k in keys:
            self.kb.matrix.press(*k)
        return self.kb.scan_for_report()

    def release(self, *keys):
        for k in keys:
            self.kb.matrix.release(*k)
        return self.kb.scan_for_report()

    def scan(self, *, press=(), release=()):
        """Change the matrix and run a few full scans whether or not a report
        comes out; returns all EP1 reports so far."""
        for k in press:
            self.kb.matrix.press(*k)
        for k in release:
            self.kb.matrix.release(*k)
        before = len(self.kb.ep1_reports())
        reports = self.kb.scan_for_report(max_hits=SCAN)
        if len(reports) > before:     # stopped early on a report: finish the scans
            reports = self.kb.scan_for_report(max_hits=SCAN)
        return reports

    # Batched versions of press() and scan(): the whole run of scans goes to
    # uCsim in one batch (K530Sim.drive) instead of one console round trip per
    # row read, which costs up to 100 ms once a session is older than 2 s.
    # SCAN row reads = 3 full scans.
    def press_b(self, *keys):
        for k in keys:
            self.kb.matrix.press(*k)
        self.kb.drive(scans=3)
        return self.kb.ep1_reports()

    def scan_b(self, *, press=(), release=()):
        """As scan(): change the matrix, run 3 full scans, and 3 more if a
        report came out; returns all EP1 reports so far."""
        for k in press:
            self.kb.matrix.press(*k)
        for k in release:
            self.kb.matrix.release(*k)
        before = len(self.kb.ep1_reports())
        self.kb.drive(scans=3)
        if len(self.kb.ep1_reports()) > before:    # a report came out: finish the scans
            self.kb.drive(scans=3)
        return self.kb.ep1_reports()

    def p7_latch(self):
        return self.kb.get_sfr(P7)

    def p7cr(self):
        return self.kb.get_sfr(P7CR)


class TestK530Identity(unittest.TestCase):
    def test_banner_names_board(self):
        kb = K530Sim(firmware=FIRMWARE)
        try:
            kb.boot()
            text = kb.console_text()
        finally:
            kb.close()
        self.assertIn("KB redragon-k530-pro / default", text)

    def test_device_descriptor_ids(self):
        out = SIM.control_in(get_descriptor(DESC_DEVICE))
        desc = SIM.reassemble(out)
        self.assertEqual(desc[8:12], [0x8a, 0x25, 0x49, 0x00],
                         f"VID 258a / PID 0049 expected; descriptor {desc}")


class TestK530BaseLayer(K530Case):
    def test_key_a(self):
        self.assertEqual(self.press(KEY_A)[-1][2], 0x04)

    def test_key_esc(self):
        self.assertEqual(self.press((0, 0))[-1][2], 0x29)

    def test_key_space(self):
        self.assertEqual(self.press((5, 4))[-1][2], 0x2C)

    def test_right_ctrl_is_modifier(self):
        report = self.press((13, 4))[-1]
        self.assertEqual(report[0], 0x10)
        self.assertEqual(keycodes(report), [])

    def test_unpopulated_position_is_silent(self):
        before = len(self.kb.ep1_reports())
        self.kb.matrix.press(12, 2)
        self.kb.matrix.press(10, 4)
        self.assertEqual(len(self.kb.scan_for_report(max_hits=200)), before,
                         "KC_NO positions must not send a report")


class TestK530Fn1(K530Case):
    def test_fn1_1_sends_f1(self):
        self.scan(press=[FN1])
        self.assertEqual(self.press((1, 0))[-1][2], 0x3A)

    def test_fn1_a_sends_left(self):
        self.scan(press=[FN1])
        self.assertEqual(self.press(KEY_A)[-1][2], 0x50)

    def test_fn1_unmapped_key_sends_nothing(self):
        self.scan(press=[FN1])
        reports = self.scan(press=[KEY_Q])
        reports = self.scan(release=[KEY_Q])
        self.assertEqual([r for r in reports if keycodes(r)], [],
                         "Fn1 + Q must not send a keycode (stock: KC_NO)")

    def test_fn1_shift_passes(self):
        self.scan(press=[FN1])
        self.assertEqual(self.press((0, 3))[-1][0], 0x02)

    def test_win_lock(self):
        self.assertEqual(self.p7cr() & 0x80, 0x80, "P7.7 must be an output")
        self.assertEqual(self.p7_latch() & 0x80, 0x80, "Win-lock LED off at boot")

        self.scan_b(press=[FN1])
        self.scan_b(press=[LGUI])
        self.assertEqual(self.p7_latch() & 0x80, 0, "Win-lock on drives P7.7 low")
        self.scan_b(release=[LGUI, FN1])

        before = len(self.kb.ep1_reports())
        reports = self.scan_b(press=[LGUI])
        self.assertEqual([r for r in reports[before:] if r[0] & 0x08], [],
                         "LGui must be blocked while Win-lock is on")
        report = self.press_b(KEY_A)[-1]
        self.assertEqual((report[0], report[2]), (0x00, 0x04))
        self.assertEqual(self.p7_latch() & 0x80, 0)
        self.scan_b(release=[LGUI, KEY_A])

        self.scan_b(press=[FN1])
        self.scan_b(press=[LGUI])
        self.assertEqual(self.p7_latch() & 0x80, 0x80, "second toggle turns Win-lock off")
        self.scan_b(release=[LGUI, FN1])
        self.assertEqual(self.press_b(LGUI)[-1][0], 0x08)
        self.assertEqual(self.p7cr() & 0x80, 0x80, "P7.7 stays an output")


class TestK530Fn2(K530Case):
    def test_fn2_tap_sends_menu(self):
        before = len(self.kb.ep1_reports())
        self.scan(press=[FN2])
        self.assertEqual(len(self.kb.ep1_reports()), before, "Fn2 press sends nothing")
        new = self.scan(release=[FN2])[before:]
        menus = [i for i, r in enumerate(new) if 0x65 in r[2:]]
        self.assertEqual(len(menus), 1, f"exactly one Menu report expected; got {new}")
        self.assertGreater(len(new), menus[0] + 1, f"no release report after Menu; got {new}")
        self.assertEqual(new[-1], [0] * 8, f"Menu must be released; got {new}")

    def test_fn2_used_as_layer_no_menu(self):
        self.scan(press=[FN2])
        self.scan(press=[KEY_Q])
        self.scan(release=[KEY_Q])
        reports = self.scan(release=[FN2])
        bad = [r for r in reports if 0x65 in r[2:] or 0x14 in r[2:]]
        self.assertEqual(bad, [], "Fn2 used as a layer must not send Menu or Q")


class TestK530Isp(unittest.TestCase):
    def test_isp_report_jumps(self):
        out = SIM.trigger_isp_jump()
        self.assertEqual(SIM.stopped_at(out), SIM.ISP_BOOTLOADER, out)
        self.assertEqual(SIM.acc(out), SIM.ISP_MAGIC_ACC)
        self.assertEqual(SIM.reg_b(out), SIM.ISP_MAGIC_B)

    def test_isp_wrong_payload_no_jump(self):
        out = SIM.trigger_isp_jump(confirm=(0x00, 0x00), run_task=False)
        self.assertNotEqual(SIM.stopped_at(out), SIM.ISP_BOOTLOADER)
        self.assertEqual(SIM.stopped_at(out), SIM.SLED_END)


class TestK530Stack(unittest.TestCase):
    def test_stack_headroom(self):
        """tests/test_stack.py's worst case on the K530 default image: a real key
        press (scan -> report) with the LED subframes running in the tick ISR,
        an LED key that saves the settings (flash erase + program), and the USB
        GET_DESCRIPTOR ISR nested over the main loop. Peak < capacity."""
        kb = K530Sim(firmware=FIRMWARE)
        try:
            kb.boot()
            kb.paint_stack()
            kb.mark_usb_configured()
            kb.matrix.press(*KEY_A)
            reps = kb.scan_for_report()
            kb.matrix.release(*KEY_A)
            kb.scan_for_report()
            # Fn2 + 9: FX_NEXT, then settings_task() writes the flash
            kb.matrix.press(*FN2)
            kb.scan_for_report(max_hits=SCAN)
            kb.matrix.press(9, 0)
            kb.scan_for_report(max_hits=SCAN)
            kb.matrix.release(9, 0)
            kb.matrix.release(*FN2)
            kb.scan_for_report(max_hits=SCAN)
            kb.nest_usb_descriptor()
            peak = kb.stack_highwater()
            effect = kb.get_xram(kb._a("user_settings"), 1)[0]
            cap = kb.STACK_TOP - kb.stack_base
            serr = kb.stderr_text()
        finally:
            kb.close()
        self.assertNotIn("Stack overflow", serr)
        self.assertTrue(reps and reps[-1][2] == 0x04, f"the key path must have run: {reps}")
        self.assertEqual(effect, 1, "Fn2+9 must have run (led_effect 0 -> 1)")
        self.assertIn("EP0 IN", serr, "the deep USB ISR must have run")
        self.assertGreater(peak, 0)
        self.assertLess(peak, cap, f"stack peak {peak} must stay within {cap} bytes")
        print(f"\n[K530 worst-case stack] deepest reached = {peak}/{cap} bytes")


class TestK530Power(K530Case):
    def test_ldo_ctrl_mirrors_cable(self):
        self.kb.set_cable(True)
        self.kb.run_main_loops(3)
        self.assertEqual(self.p7cr() & 0x40, 0x40, "LDO_CTRL (P7.6) must be an output")
        self.assertEqual(self.p7_latch() & 0x40, 0, "cable in: P7.6 low")

        self.kb.set_cable(False)
        self.kb.run_main_loops(3)
        self.assertEqual(self.p7_latch() & 0x40, 0x40, "no cable: P7.6 high")


if __name__ == "__main__":
    unittest.main()

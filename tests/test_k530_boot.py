#!/usr/bin/env python3
"""Redragon K530 Pro: boot, USB identity, keymap, layer keys and ISP report,
driven through the patched uCsim simulator.

Run from the repo root (inside `nix develop`, after building firmware):

    meson compile -C build redragon-k530-pro_default_smk.hex
    python3 -m unittest tests/test_k530_boot.py

Override the firmware with SMK_K530_FIRMWARE. Row/col are smk matrix indices
(stock row - 1).
"""

import re
import unittest
from pathlib import Path

from sim import Sim, find_board_firmware, get_descriptor, DESC_DEVICE
from devices import K530Sim, KeyMatrix, K530_COL_PIN, P5, P7

FIRMWARE = find_board_firmware("redragon-k530-pro")
SIM = Sim(firmware=FIRMWARE) if FIRMWARE else None

P7CR = 0xd1

FN1 = (9, 4)
FN2 = (12, 4)
LGUI = (1, 4)
KEY_A = (1, 2)
KEY_Q = (1, 1)
SAVE_TICKS = 5336   # TIMER_TICKS(SETTINGS_SAVE_DELAY_MS), kbdef.h

# Row reads per full matrix scan: 14 columns x 2 samples. A few scans are
# enough for a press or release to reach matrix_task().
SCAN = K530Sim.SETTLE_SCANS * K530Sim.SCAN_READS   # row reads of a few full scans, past the debounce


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
    """One simulator session per test class. Before each test the keyboard is
    reset and booted again in that session (all keys up, external pins idle,
    SIE log cleared), so every test starts from a fresh boot, as with a new
    simulator, and no test depends on another or on their order.

    `reset` does not restore the simulated flash: a test in these classes
    that saves the settings (an Fn2 LED key) changes the settings sector for
    every later test, so it must restore the sector itself or live elsewhere.

    The key helpers stop at every user_matrix_read_rows call and drive the
    rows with the strict KeyMatrix model (scan_for_report): a row reads low
    only while the firmware really drives the key's column pin as an output
    with its latch low, so a wrong or undriven column pin fails the tests.
    That is one console round trip per row read; the flake's patched uCsim
    answers each at once. An unpatched uCsim polls its console only every
    100 ms after its first 2 s: the tests still pass there, only slower."""

    @classmethod
    def setUpClass(cls):
        cls.kb = K530Sim(firmware=FIRMWARE)

    @classmethod
    def tearDownClass(cls):
        cls.kb.close()

    def setUp(self):
        kb = self.kb
        kb.matrix = KeyMatrix(strict=True, col_pin=K530_COL_PIN)   # all keys up, cable in
        kb.batch(["set mem xram 0x%x 0xff" % kb.PIN_STAGE[P5],     # pins idle, as at start
                  "set mem xram 0x%x 0xff" % kb.PIN_STAGE[P7]])
        kb.boot()
        kb.mark_usb_configured()
        kb.clear_log()

    def press(self, *keys):
        """Press `keys` and scan until the first new EP1 report (at most 200
        row reads); returns all EP1 reports so far."""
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

    def p7_latch(self):
        return self.kb.get_sfr(P7)

    def p7cr(self):
        return self.kb.get_sfr(P7CR)


class TestK530Identity(unittest.TestCase):
    def test_banner_names_board(self):
        """The debug banner names the board and the layout of the image under
        test (SMK_K530_FIRMWARE may point at any K530 layout)."""
        layout = re.fullmatch(r"redragon-k530-pro_(.+)_smk\.hex", Path(FIRMWARE).name)
        self.assertIsNotNone(layout, f"unexpected image name {FIRMWARE}")
        kb = K530Sim(firmware=FIRMWARE)
        try:
            if "console_task" not in kb.sym:
                self.skipTest("release image: the banner is debug output (DEBUG=0 has no console)")
            kb.boot()
            text = kb.console_text()
        finally:
            kb.close()
        self.assertIn("KB redragon-k530-pro / %s" % layout.group(1), text)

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
        self.scan(press=[KEY_Q])
        reports = self.scan(release=[KEY_Q])
        self.assertEqual([r for r in reports if keycodes(r)], [],
                         "Fn1 + Q must not send a keycode (stock: KC_NO)")

    def test_fn1_shift_passes(self):
        self.scan(press=[FN1])
        self.assertEqual(self.press((0, 3))[-1][0], 0x02)

    def test_fn1_win_passes_through(self):
        self.assertEqual(self.p7cr() & 0x80, 0x80, "P7.7 must be an output")
        self.assertEqual(self.p7_latch() & 0x80, 0x80, "P7.7 held high at boot")

        self.scan(press=[FN1])
        self.assertTrue(self.press(LGUI)[-1][0] & 0x08, "Fn1 + LGui sends Gui")
        self.assertFalse(self.release(LGUI)[-1][0] & 0x08, "LGui release clears Gui")
        self.assertEqual(self.p7_latch() & 0x80, 0x80, "P7.7 stays high")
        self.scan(release=[FN1])

        before = len(self.kb.ep1_reports())
        self.press(LGUI)
        new = self.release(LGUI)[before:]
        self.assertEqual([bool(r[0] & 0x08) for r in new], [True, False],
                         f"LGui alone: Gui down then up, never blocked; got {new}")
        self.assertEqual(self.p7_latch() & 0x80, 0x80, "P7.7 stays high")
        self.assertEqual(self.p7cr() & 0x80, 0x80, "P7.7 stays an output")


class TestK530Fn2(K530Case):
    """Fn2 is MO(_FN2). In `default` a tap alone, shorter than the tap term,
    also sends Menu on release; the other images have no tap."""

    MENU = 0x65
    TAP_SCANS = 230   # FN2_TAP_SCANS (layout.c): 200 ms of 0.87 ms scans

    def has_tap(self):
        return "k530_dump_task" in self.kb.sym   # the `default` layout

    def test_fn2_tap(self):
        before = len(self.kb.ep1_reports())
        self.scan(press=[FN2])
        self.assertEqual(self.kb.get_xram(self.kb._a("layer_state"))[0], 0b10000, "Fn2 held: _FN2 on")
        self.assertEqual(self.kb.ep1_reports()[before:], [], "the Fn2 press sends nothing")
        self.scan(release=[FN2])
        new = self.kb.ep1_reports()[before:]
        if self.has_tap():
            self.assertEqual([keycodes(r) for r in new], [[self.MENU], []], "Fn2 tap: Menu down, then up")
        else:
            self.assertEqual(new, [], "an Fn2 tap sends no report (no Menu)")
        self.assertEqual(self.kb.get_xram(self.kb._a("layer_state"))[0], 0, "Fn2 released: _FN2 off")

    def test_fn2_long_hold_sends_nothing(self):
        before = len(self.kb.ep1_reports())
        self.scan(press=[FN2])
        self.kb.drive(self.TAP_SCANS + 10)
        self.scan(release=[FN2])
        self.assertEqual(self.kb.ep1_reports()[before:], [], "Fn2 held past the tap term: no Menu")
        self.assertEqual(self.kb.get_xram(self.kb._a("layer_state"))[0], 0)

    def test_fn2_used_as_layer_sends_nothing(self):
        before = len(self.kb.ep1_reports())
        self.scan(press=[FN2])
        self.scan(press=[KEY_Q])
        self.scan(release=[KEY_Q])
        self.scan(release=[FN2])
        self.assertEqual(self.kb.ep1_reports()[before:], [], "Fn2 + Q (KC_NO) sends nothing, no Menu")


class TestK530Fn1Fn2(K530Case):
    """Fn1 (MO(_FN1)) and Fn2 (MO(_FN2)) together on the core layer stack, and
    held keys across an Fn1 release (QMK behaviour: a held key keeps its
    keycode until its own release)."""

    KEY_1 = (1, 0)

    def state(self):
        return self.kb.get_xram(self.kb._a("layer_state"))[0]

    def mark(self):
        return len(self.kb.ep1_reports())

    def since(self, mark):
        return self.kb.ep1_reports()[mark:]

    def test_fn2_then_fn1_both_on(self):
        self.scan(press=[FN2])
        self.scan(press=[FN1])
        m = self.mark()
        self.scan(press=[self.KEY_1])
        self.scan(release=[self.KEY_1])
        self.assertEqual(self.state(), 0b10100)   # _FN1 (2) + _FN2 (4)
        self.assertEqual([r for r in self.since(m) if keycodes(r)], [],
                         "key 1 is KC_NO on _FN2")

    def test_fn2_fn1_release_fn1_first(self):
        self.scan(press=[FN2])
        self.scan(press=[FN1])
        self.scan(release=[FN1])
        self.assertEqual(self.state(), 0b10000)   # _FN2

    def test_fn2_fn1_release_fn2_first(self):
        m = self.mark()
        self.scan(press=[FN2])
        self.scan(press=[FN1])
        self.scan(release=[FN2])
        self.assertEqual(self.state(), 0b00100)   # _FN1
        self.assertEqual(self.since(m), [], "no report (no Menu)")
        self.assertEqual(self.press(self.KEY_1)[-1][2], 0x3A)

    def test_fn1_then_fn2_does_nothing(self):
        m = self.mark()
        self.scan(press=[FN1])
        self.scan(press=[FN2])
        self.assertEqual(self.state(), 0b00100)   # _FN1
        self.assertEqual(self.since(m), [])

    def test_fn1_fn2_release_fn1_first(self):
        m = self.mark()
        self.scan(press=[FN1])
        self.scan(press=[FN2])
        self.scan(release=[FN1])
        self.scan(release=[FN2])
        self.assertEqual(self.state(), 0)
        self.assertEqual([r for r in self.since(m) if keycodes(r)], [],
                         "Fn2 pressed under Fn1 is KC_NO: no keycode")

        # The KC_NO release left no stale state: Fn2 works again as a layer key.
        self.scan(press=[FN2])
        self.assertEqual(self.state(), 0b10000)   # _FN2
        self.assertEqual(self.since(m), [], "no report up to here")
        self.scan(release=[FN2])
        self.assertEqual(self.state(), 0)
        self.assertIn([k for r in self.since(m) for k in keycodes(r)], ([], [0x65]),
                      "nothing but the Menu of the Fn2 tap (`default`)")

    def test_held_keys_survive_fn1_release(self):
        self.scan(press=[KEY_A])
        self.scan(press=[FN1])
        self.assertEqual(sorted(keycodes(self.press(self.KEY_1)[-1])), [0x04, 0x3A])
        m = self.mark()
        self.scan(release=[FN1])
        self.assertEqual(self.since(m), [], "an Fn1 release must not send a report")
        self.assertEqual(keycodes(self.release(self.KEY_1)[-1]), [0x04])

    def test_win_key_released_after_fn1(self):
        m = self.mark()
        self.scan(press=[FN1])
        self.scan(press=[LGUI])
        after_press = self.since(m)
        self.assertEqual(len(after_press), 1, f"one report after the press; got {after_press}")
        self.assertTrue(after_press[0][0] & 0x08, f"Gui bit set; got {after_press}")
        self.scan(release=[FN1])
        self.assertEqual(self.since(m), after_press, "an Fn1 release must not send a report")
        self.scan(release=[LGUI])
        new = self.since(m)[len(after_press):]
        self.assertEqual(len(new), 1, f"one report after the LGui release; got {new}")
        self.assertFalse(new[0][0] & 0x08, f"LGui released, nothing stuck; got {new}")


class TestK530FRow(K530Case):
    """The F-row swap layer _FROW (layer 1), toggled with Fn2 + F: the number
    row sends F1-F12, and Fn1 + number row sends the digits (tri-layer
    _FROW + _FN1 -> _FNUM). The toggle is RAM only: each test starts with it
    off (fresh boot)."""

    KEY_1, KEY_9, EQUAL, KEY_F, ESC = (1, 0), (9, 0), (12, 0), (4, 2), (0, 0)

    def mark(self):
        return len(self.kb.ep1_reports())

    def since(self, mark):
        return self.kb.ep1_reports()[mark:]

    def toggle(self):
        """Fn2 + F; returns the reports it sent."""
        m = self.mark()
        self.scan(press=[FN2])
        self.scan(press=[self.KEY_F])
        self.scan(release=[self.KEY_F])
        self.scan(release=[FN2])
        return self.since(m)

    def tap(self, key, held=()):
        """Tap `key` with `held` down; the keycodes of the new reports."""
        m = self.mark()
        if held:
            self.scan(press=held)
        self.scan(press=[key])
        self.scan(release=[key])
        if held:
            self.scan(release=held)
        return [keycodes(r) for r in self.since(m)]

    def test_toggle_swaps_number_row(self):
        self.assertEqual(self.toggle(), [], "Fn2 + F sends nothing")
        self.assertEqual(self.tap(self.KEY_1), [[0x3A], []], "1 = F1")
        self.assertEqual(self.tap(self.EQUAL), [[0x45], []], "= = F12")
        self.assertEqual(self.toggle(), [])
        self.assertEqual(self.tap(self.KEY_1), [[0x1E], []], "toggled off: 1 again")

    def test_fn1_with_frow_sends_digits(self):
        self.toggle()
        self.assertEqual(self.tap(self.KEY_1, [FN1]), [[0x1E], []], "Fn1 + 1 = 1")
        self.assertEqual(self.tap(self.EQUAL, [FN1]), [[0x2E], []], "Fn1 + = = =")
        self.assertEqual(self.tap(KEY_A, [FN1]), [[0x50], []], "Fn1 + A = Left")
        self.assertEqual(self.tap(self.ESC, [FN1]), [[0x35], []], "Fn1 + Esc = grave")

    def test_fn1_without_frow_sends_f1(self):
        self.assertEqual(self.tap(self.KEY_1, [FN1]), [[0x3A], []], "Fn1 + 1 = F1")

    def test_fn2_9_reachable_with_frow(self):
        """Fn2 stays above _FROW: Fn2 + 9 is the LED key, never F9 or 9. test_k530_leds checks the effect change."""
        self.toggle()
        self.assertEqual([k for k in self.tap(self.KEY_9, [FN2]) if k], [],
                         "Fn2 + 9 sends no keycode with _FROW on")

    def test_held_key_keeps_its_keycode(self):
        self.toggle()
        self.assertEqual(keycodes(self.press(self.KEY_1)[-1]), [0x3A])
        m = self.mark()
        self.scan(press=[FN2])
        self.scan(press=[self.KEY_F])
        self.scan(release=[self.KEY_F])
        self.scan(release=[FN2])
        self.assertEqual(self.since(m), [], "the toggle while 1 is held sends nothing")
        self.assertEqual(keycodes(self.release(self.KEY_1)[-1]), [], "F1 released, nothing stuck")
        self.assertEqual(self.tap(self.KEY_1), [[0x1E], []], "_FROW off: 1")


class TestK530Isp(unittest.TestCase):
    def test_isp_report_jumps(self):
        out = SIM.trigger_isp_jump()
        self.assertEqual(SIM.stopped_at(out), SIM.ISP_BOOTLOADER, out)
        self.assertEqual(SIM.acc(out), SIM.ISP_MAGIC_ACC)
        self.assertEqual(SIM.reg_b(out), SIM.ISP_MAGIC_B)

    def test_isp_wrong_payload_no_jump(self):
        """[05 00] instead of [05 75]: the main loop's usb_task() runs after
        the transfer (phase 3, where a jump would happen) and returns onto
        the NOP sled instead of jumping."""
        out = SIM.trigger_isp_jump(confirm=(0x05, 0x00))
        self.assertNotEqual(SIM.stopped_at(out), SIM.ISP_BOOTLOADER, "a wrong payload must not jump")
        self.assertEqual(SIM.stopped_at(out), SIM.SLED_END, out)
        self.assertNotEqual(SIM.acc(out), SIM.ISP_MAGIC_ACC, "isp_jump()'s A = 0x5A must not have run")


class TestK530Stack(unittest.TestCase):
    def test_stack_headroom(self):
        """tests/test_stack.py's worst case on the K530 image: a real key
        press (scan -> report) with the LED subframes running in the tick ISR,
        an LED key that saves the settings (flash erase + program), and the USB
        GET_DESCRIPTOR ISR nested over the main loop. Peak < capacity.
        An image without the LED keys (layout `ledwalk`) has no LED subframes
        and no flash write path, so the LED key step is left out there."""
        kb = K530Sim(firmware=FIRMWARE)
        led_keys = "indicators_next_effect" in kb.sym
        try:
            kb.boot()
            kb.paint_stack()
            kb.mark_usb_configured()
            effect0 = kb.get_xram(kb._a("user_settings"), 1)[0] if led_keys else None
            kb.matrix.press(*KEY_A)
            reps = kb.scan_for_report()
            kb.matrix.release(*KEY_A)
            kb.scan_for_report()
            # Fn2 + 9: FX_NEXT; settings_task() writes the flash after the wait below
            # (without the LED keys: the same keys, no LED key path)
            kb.matrix.press(*FN2)
            kb.scan_for_report(max_hits=SCAN)
            kb.matrix.press(9, 0)
            kb.scan_for_report(max_hits=SCAN)
            kb.matrix.release(9, 0)
            kb.matrix.release(*FN2)
            kb.scan_for_report(max_hits=SCAN)
            if led_keys:
                # the save waits for SETTINGS_SAVE_DELAY_MS after the key (kbdef.h): end the wait
                ticks = kb._a("timer_ticks")
                lo, hi = kb.get_xram(ticks, 2)
                t = (lo | hi << 8) + SAVE_TICKS & 0xFFFF
                kb.cmd("set mem xram 0x%x 0x%02x 0x%02x" % (ticks, t & 0xFF, t >> 8))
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
        if led_keys:
            # default effect FX_SOLID (3, the last): FX_NEXT wraps to FX_RADIAL (0)
            self.assertEqual(effect, (effect0 + 1) % 4, f"Fn2+9 must have run (led_effect {effect0} -> next)")
        self.assertIn("EP0 IN", serr, "the deep USB ISR must have run")
        self.assertGreater(peak, 0)
        self.assertLess(peak, cap, f"stack peak {peak} must stay within {cap} bytes")
        print(f"\n[K530 worst-case stack, {Path(FIRMWARE).name}] deepest reached = {peak}/{cap} bytes")


class TestK530Power(K530Case):
    def test_ldo_ctrl_mirrors_cable(self):
        self.kb.set_cable(True)
        self.kb.run_main_loops(3)
        self.assertEqual(self.p7cr() & 0x40, 0x40, "LDO_CTRL (P7.6) must be an output")
        self.assertEqual(self.p7_latch() & 0x40, 0, "cable in: P7.6 low")

        self.kb.set_cable(False)
        self.kb.run_main_loops(3)
        self.assertEqual(self.p7_latch() & 0x40, 0x40, "no cable: P7.6 high")

    def test_mode_switch_pullups(self):
        """K1 mode switch: P1.0 and P5.6 are inputs with pull-up, as stock
        (without them an open switch position floats), also after key scans."""
        self.kb.run_main_loops(10)
        P1CR, P1PCR, P5CR, P5PCR = 0xE2, 0xEA, 0xE6, 0xEE
        self.assertEqual(self.kb.get_sfr(P1CR) & 0x01, 0, "P1.0 must be an input")
        self.assertEqual(self.kb.get_sfr(P5CR) & 0x40, 0, "P5.6 must be an input")
        self.assertEqual(self.kb.get_sfr(P1PCR) & 0x01, 0x01, "P1.0 pull-up off")
        self.assertEqual(self.kb.get_sfr(P5PCR) & 0x40, 0x40, "P5.6 pull-up off")


if __name__ == "__main__":
    unittest.main()

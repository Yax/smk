#!/usr/bin/env python3
"""Redragon K530 Pro: the core layer stack (src/smk/layer.c) on the
simulator-only `layertest` layout (layouts/layertest/layout.c): fall-through,
KC_NO, the layer of a held key, MO / TG / TO / DF, the tri-layer and default
layer hooks, a hook that blocks a layer key, and layer numbers above 7.

Run from the repo root (inside `nix develop`, after building firmware):

    meson compile -C build redragon-k530-pro_layertest_smk.hex
    python3 -m unittest discover -s tests -p test_k530_layers.py

Override the firmware with SMK_K530_LAYERTEST_FIRMWARE. Positions are
(column, row) in smk matrix indices.
"""

import unittest

from sim import Sim, find_board_firmware
from devices import K530Sim
from test_k530_boot import K530Case, keycodes

FIRMWARE = find_board_firmware("redragon-k530-pro", "layertest")

# The keys of the layertest keymap (see the table in its layout.c).
K_FALL = (1, 2)       # A / B / trns / trns / trns / H
K_STOP = (2, 2)       # S / KC_NO / trns ...
K_PLAIN = (3, 2)      # D / E / F / J / K / trns
K_OTHER = (4, 2)      # G / trns ...
K_MO1 = (9, 4)        # MO(1)
K_MO2 = (12, 4)       # MO(2)
K_MO2_L1 = (8, 4)     # KC_NO / MO(2)
K_TG4 = (0, 0)        # TG(4)
K_TG4_L1 = (1, 0)     # KC_1 / TG(4)
K_TO5 = (2, 0)        # TO(5) / ... / TO(0) on layer 5
K_DF5 = (4, 0)        # DF(5) / ... / DF(0) on layer 5
K_BLOCKED = (5, 0)    # TG(4), blocked by the layout hook while K_BLK_ARM is held
K_MO9 = (6, 0)        # MO(9)
K_DF9 = (3, 0)        # DF(9)
K_DF_HOOK = (7, 0)    # DF(3); the default layer hook stores layer 5 instead
K_BLK_ARM = (8, 0)    # BLK_ARM

HID_A, HID_B, HID_D, HID_E, HID_G, HID_H, HID_J, HID_K = 0x04, 0x05, 0x07, 0x08, 0x0A, 0x0B, 0x0D, 0x0E
HID_1 = 0x1E


def setUpModule():
    if FIRMWARE is None:
        raise unittest.SkipTest("no redragon-k530-pro layertest firmware .hex "
                                "(build it: meson compile -C build redragon-k530-pro_layertest_smk.hex)")
    reason = Sim(firmware=FIRMWARE).available()
    if reason:
        raise unittest.SkipTest(reason)


class TestK530Layers(K530Case):
    @classmethod
    def setUpClass(cls):
        cls.kb = K530Sim(firmware=FIRMWARE)

    # --- helpers -------------------------------------------------------

    def state(self):
        return self.kb.get_xram(self.kb._a("layer_state"))[0]

    def default(self):
        return self.kb.get_xram(self.kb._a("default_layer_state"))[0]

    def hold(self, key):
        return self.scan(press=[key])

    def let_go(self, key):
        return self.scan(release=[key])

    def tap(self, key):
        self.scan(press=[key])
        return self.scan(release=[key])

    def mark(self):
        return len(self.kb.ep1_reports())

    def since(self, mark):
        return self.kb.ep1_reports()[mark:]

    def assert_no_keycode(self, reports, what):
        self.assertEqual([r for r in reports if keycodes(r)], [], what)

    # --- lookup ----------------------------------------------------------

    def test_fall_through_one_layer(self):
        self.hold(K_MO2)
        self.assertEqual(keycodes(self.press(K_FALL)[-1]), [HID_A])

    def test_fall_through_two_layers(self):
        self.hold(K_MO1)
        self.hold(K_MO2)
        self.assertEqual(self.state(), 0b1110)
        self.assertEqual(keycodes(self.press(K_FALL)[-1]), [HID_B])

    def test_kc_no_stops(self):
        self.hold(K_MO1)
        m = self.mark()
        self.tap(K_STOP)
        self.assert_no_keycode(self.since(m), "KC_NO on layer 1 must stop the lookup")

    def test_kc_no_stops_under_transparent(self):
        self.hold(K_MO1)
        self.hold(K_MO2)
        m = self.mark()
        self.tap(K_STOP)
        self.assert_no_keycode(self.since(m), "KC_NO on layer 1 under transparent layers 2 and 3")

    # --- the layer of a held key ----------------------------------------

    def test_release_after_layer_off(self):
        self.scan(press=[K_OTHER])
        self.hold(K_MO1)
        self.assertEqual(sorted(keycodes(self.press(K_PLAIN)[-1])), [HID_E, HID_G])
        m = self.mark()
        self.let_go(K_MO1)
        self.assertEqual(self.since(m), [], "a layer release must not send a report")
        self.assertEqual(keycodes(self.release(K_PLAIN)[-1]), [HID_G])

    def test_release_after_layer_on(self):
        m = self.mark()
        self.scan(press=[K_PLAIN])
        self.hold(K_MO1)
        self.let_go(K_PLAIN)
        reports = self.since(m)
        self.assertTrue(reports, "no report")
        self.assertEqual(keycodes(reports[0]), [HID_D])
        self.assertEqual(keycodes(reports[-1]), [])
        self.assertEqual([r for r in reports if HID_E in r[2:]], [], "E (layer 1) must never be sent")

    # --- MO --------------------------------------------------------------

    def test_mo_on_upper_layer(self):
        self.hold(K_MO1)
        self.hold(K_MO2_L1)
        self.assertEqual(self.state(), 0b1110)
        self.let_go(K_MO2_L1)
        self.assertEqual(self.state(), 0b0010)

    def test_mo_release_after_change(self):
        self.hold(K_MO2)
        self.tap(K_TO5)
        self.assertEqual(self.state(), 0b100000)
        self.let_go(K_MO2)
        self.assertEqual(self.state(), 0b100000)

    # --- TG --------------------------------------------------------------

    def test_tg_acts_on_release(self):
        self.hold(K_TG4)
        self.assertEqual(self.state(), 0)
        self.let_go(K_TG4)
        self.assertEqual(self.state(), 0b10000)
        self.hold(K_TG4)
        self.assertEqual(self.state(), 0b10000)
        self.let_go(K_TG4)
        self.assertEqual(self.state(), 0)

    def test_tg_on_key_combination(self):
        self.hold(K_MO1)
        self.tap(K_TG4_L1)
        self.let_go(K_MO1)
        self.assertEqual(self.state(), 0b10000)
        self.assertEqual(keycodes(self.press(K_PLAIN)[-1]), [HID_K])
        self.release(K_PLAIN)
        self.hold(K_MO1)
        self.tap(K_TG4_L1)
        self.let_go(K_MO1)
        self.assertEqual(self.state(), 0)

    def test_tg_release_after_mo_release(self):
        m = self.mark()
        self.hold(K_MO1)
        self.hold(K_TG4_L1)
        self.let_go(K_MO1)
        self.let_go(K_TG4_L1)
        self.assertEqual(self.state(), 0b10000)
        self.assertEqual([r for r in self.since(m) if HID_1 in r[2:]], [], "KC_1 (layer 0) must not be sent")

    # --- TO --------------------------------------------------------------

    def test_to_moves(self):
        self.hold(K_MO1)
        self.tap(K_TO5)
        self.assertEqual(self.state(), 0b100000)
        self.assertEqual(self.default(), 1)
        self.let_go(K_MO1)
        self.assertEqual(self.state(), 0b100000, "TO(5): layer 5 on, layer 1 off")
        self.assertEqual(self.default(), 1)
        self.tap(K_TO5)
        self.assertEqual(self.state(), 0b000001, "TO(0) on layer 5")
        self.assertEqual(self.default(), 1)

    # --- DF --------------------------------------------------------------

    def test_df_acts_on_release(self):
        self.hold(K_DF5)
        self.assertEqual(self.default(), 1)
        self.let_go(K_DF5)
        self.assertEqual(self.default(), 0b100000)
        self.assertEqual(self.state(), 0)
        self.assertEqual(keycodes(self.press(K_FALL)[-1]), [HID_H])

    def test_df_new_default_under_upper_layer(self):
        self.tap(K_DF5)
        self.hold(K_MO2)
        self.assertEqual(keycodes(self.press(K_FALL)[-1]), [HID_H])
        self.scan(release=[K_FALL, K_MO2])
        self.tap(K_DF5)
        self.assertEqual(self.default(), 1, "DF(0) on layer 5")

    def test_held_key_survives_df(self):
        m = self.mark()
        self.scan(press=[K_FALL])
        self.tap(K_DF5)
        self.assertEqual(self.default(), 0b100000)
        self.let_go(K_FALL)
        reports = self.since(m)
        self.assertTrue(reports, "no report")
        self.assertEqual(keycodes(reports[0]), [HID_A])
        self.assertEqual(keycodes(reports[-1]), [])
        self.assertEqual([r for r in reports if HID_H in r[2:]], [], "H (layer 5) must never be sent")

    # --- hooks -----------------------------------------------------------

    def test_tri_layer(self):
        self.hold(K_MO1)
        self.assertEqual(self.state(), 0b0010)
        self.hold(K_MO2)
        self.assertEqual(self.state(), 0b1110)
        self.assertEqual(keycodes(self.press(K_PLAIN)[-1]), [HID_J])
        self.release(K_PLAIN)
        self.let_go(K_MO1)
        self.assertEqual(self.state(), 0b0100)

    def test_hook_blocks_layer_key(self):
        self.hold(K_BLK_ARM)
        self.tap(K_BLOCKED)
        self.assertEqual(self.state(), 0, "TG(4) blocked by layout_process_record")
        self.let_go(K_BLK_ARM)
        self.tap(K_BLOCKED)
        self.assertEqual(self.state(), 0b10000)

    def test_default_layer_hook(self):
        self.tap(K_DF_HOOK)
        self.assertEqual(self.default(), 0b100000, "the hook turns 1 << 3 into 1 << 5")

    def test_layer_above_7_ignored(self):
        self.hold(K_MO9)
        self.assertEqual(self.state(), 0)
        self.tap(K_DF9)
        self.assertEqual(self.default(), 1)


if __name__ == "__main__":
    unittest.main()

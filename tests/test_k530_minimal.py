#!/usr/bin/env python3
"""Redragon K530 Pro: the `minimal` layout, the first image for the hardware.

`minimal` is the default keymap and layer logic without the RGB matrix and
without the Fn2 LED keys (layouts/minimal/layout.c). It must never write flash:

- TestMinimalLink reads the .map and .hex: no RGB matrix code is linked (every
  indicators_* symbol is a no-op default from user.lib) and nothing calls
  settings_mark_dirty().
- TestMinimalNoFlashWrite boots it and taps every key position with Fn2 held,
  then with Fn1 held, while logging every flash erase/program commit (the
  helpers of test_k530_leds.py): no commit, and the whole code memory is
  unchanged.

The other K530 modules (test_k530_boot.py, test_k530_early_isp.py,
test_k530_stock_boot.py) cover the rest of this image when SMK_K530_FIRMWARE
points at it.

Run from the repo root (inside `nix develop`, after building firmware):

    meson compile -C build redragon-k530-pro_minimal_smk.hex
    python3 -m unittest discover -s tests -p test_k530_minimal.py -v

Override the image with SMK_K530_MINIMAL_FIRMWARE. Row/col are smk matrix
indices (stock row - 1).
"""

import re
import unittest
from pathlib import Path

from sim import Sim, find_board_firmware, read_intel_hex
from devices import K530Sim
from test_k530_leds import flash_log, flash_ops

MINIMAL = find_board_firmware("redragon-k530-pro", "minimal")

# The indicator hooks the core calls (src/user/indicators.h). user.lib holds a
# no-op default for each, in a module named after the function.
CORE_HOOKS = {
    "indicators_init", "indicators_start", "indicators_render", "indicators_pre_update",
    "indicators_update_step", "indicators_post_update", "indicators_pwm_enable",
    "indicators_pwm_disable", "indicators_apply_defaults", "indicators_validate_settings",
}

# The 61 switch positions (col, row); layouts/default/layout.c LAYOUT_61_ANSI.
KEYS = ([(c, 0) for c in range(14)] + [(c, 1) for c in range(14)]
        + [(c, 2) for c in range(14) if c != 12]
        + [(c, 3) for c in range(14) if c not in (11, 12)]
        + [(c, 4) for c in (0, 1, 2, 5, 8, 9, 12, 13)])
assert len(KEYS) == 61

FN1, FN2 = (9, 4), (12, 4)
# Fn2 positions that are LED keys in the default image: KC_NO here.
LED_KEY_POSITIONS = [(8, 0), (9, 0), (10, 0), (11, 0), (12, 0), (11, 1), (12, 1)]


def setUpModule():
    if MINIMAL is None:
        raise unittest.SkipTest("no redragon-k530-pro minimal firmware .hex "
                                "(build it: meson compile -C build redragon-k530-pro_minimal_smk.hex)")
    reason = Sim(firmware=MINIMAL).available()
    if reason:
        raise unittest.SkipTest(reason)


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


class TestMinimalLink(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.syms = code_symbols(Path(MINIMAL).with_suffix(".map"))

    def test_no_rgb_matrix_linked(self):
        ind = {n: mod for n, (_, mod) in self.syms.items() if n.startswith("indicators_")}
        self.assertEqual(set(ind) - CORE_HOOKS, set(),
                         "an indicators_* function beyond the core hooks is linked (RGB matrix or LED keys)")
        not_default = {n: mod for n, mod in ind.items() if mod != n}
        self.assertEqual(not_default, {}, "every indicators_* hook must be the user.lib no-op default")
        for name in ("led_enable_sink", "walk_next"):
            self.assertNotIn(name, self.syms, f"{name}: LED drive code is linked")

    def test_settings_never_marked_dirty(self):
        """settings.c is always linked, but no code may call or take the
        address of settings_mark_dirty(): LCALL / LJMP / MOV DPTR,#addr.
        (SDCC emits ACALL/AJMP only with --acall-ajmp, which smk does not use.)"""
        addr = self.syms["settings_mark_dirty"][0]
        mem = read_intel_hex(MINIMAL)
        hi, lo = addr >> 8, addr & 0xFF
        refs = [hex(a) for a in mem
                if mem[a] in (0x12, 0x02, 0x90) and mem.get(a + 1) == hi and mem.get(a + 2) == lo]
        self.assertEqual(refs, [], f"code refers to settings_mark_dirty (0x{addr:04x})")


class TestMinimalNoFlashWrite(unittest.TestCase):
    """One booted simulator with the flash commit log on for the whole run."""

    @classmethod
    def setUpClass(cls):
        cls.kb = kb = K530Sim(firmware=MINIMAL)
        kb.cmd("reset")
        kb.cmd("set mem rom 0x%x 0x22" % kb._a("delay_us"))   # RET
        kb.cmd("set mem rom 0x%x 0x22" % kb._a("delay_ms"))   # RET
        cls.log = flash_log(kb)
        cls.rom_before = kb.cmd("dump rom 0x0 0xffff")
        out = kb.batch(["delete"] + cls.log + ["break 0x%x 30" % kb._a("kb_update_switches"), "run"])[-1]
        kb.cmd("delete")
        cls.boot_ops = flash_ops(out)
        kb.mark_usb_configured()

    @classmethod
    def tearDownClass(cls):
        cls.kb.close()

    def drive(self, ops):
        ops += flash_ops(self.kb.drive(3, before=self.log))

    def test_every_layer_position_writes_no_flash(self):
        kb, ops = self.kb, []
        self.assertEqual(self.boot_ops, [], "no flash write may happen at boot")
        for held in (FN2, FN1):
            kb.matrix.clear()
            kb.matrix.press(*held)
            self.drive(ops)
            for key in KEYS:
                if key == held:
                    continue
                before = len(kb.ep1_reports())
                kb.matrix.press(*key)
                self.drive(ops)
                kb.matrix.release(*key)
                self.drive(ops)
                if held == FN2 and key in LED_KEY_POSITIONS:
                    sent = [r for r in kb.ep1_reports()[before:] if any(r[2:]) or r[0]]
                    self.assertEqual(sent, [], f"Fn2+{key} is KC_NO in this image")
            kb.matrix.clear()
            self.drive(ops)
            kb.run_main_loops(5)     # settings_task() runs once per main loop
        self.assertEqual(ops, [], "flash erase/program commits")
        self.assertEqual(kb.cmd("dump rom 0x0 0xffff"), self.rom_before, "code memory changed")


if __name__ == "__main__":
    unittest.main()

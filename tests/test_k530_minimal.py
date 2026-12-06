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

Both ways back to ISP are tested on this image too, so the standard
`meson test` run covers the first image flashed:

- TestMinimalEscape: Esc or Enter held at power-on reaches the stock ISP entry 0xFF00
  with the entry state test_k530_early_isp.py checks; no key starts the app.
  HID feature report 5 [05 75] jumps to 0xFF00; a wrong payload does not.
- TestMinimalStockBoot: test_k530_stock_boot.py's tests (cold boot to main,
  key held and report 5 to boot_isp_loop 0xFC03 with the clocks on) against
  the real stock bootloader. Runs only with SMK_STOCK_BOOTLOADER set.

tests/run_k530_images.sh also runs test_k530_boot.py, test_k530_early_isp.py
and test_k530_stock_boot.py with SMK_K530_FIRMWARE pointed at this image.

Run from the repo root (inside `nix develop`, after building firmware):

    meson compile -C build redragon-k530-pro_minimal_smk.hex
    SMK_STOCK_BOOTLOADER=/path/to/k530pro_bootloader.hex \\
        python3 -m unittest discover -s tests -p test_k530_minimal.py -v

Override the image with SMK_K530_MINIMAL_FIRMWARE. Row/col are smk matrix
indices (stock row - 1).
"""

import re
import unittest
from pathlib import Path

from sim import Sim, find_board_firmware
from devices import K530Sim, power_on
from test_k530_leds import code_refs_to, flash_log, flash_ops
# Modules, not classes: importing a TestCase class would run it here as well.
import test_k530_early_isp as early_isp
import test_k530_stock_boot as stock_boot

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
ESC, ENTER, SPACE = (0, 0), (13, 2), (5, 4)
# Fn2 positions that are LED keys in the default image: KC_NO here.
LED_KEY_POSITIONS = [(8, 0), (9, 0), (10, 0), (11, 0), (12, 0), (11, 1), (12, 1), (10, 2), (11, 2)]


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
        address of settings_mark_dirty() (test_k530_leds.code_refs_to)."""
        self.assertIn("settings_mark_dirty", self.syms)
        self.assertEqual(code_refs_to(MINIMAL, "settings_mark_dirty"), [],
                         "code refers to settings_mark_dirty()")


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
        ops += flash_ops(self.kb.drive(before=self.log))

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
            # settings_task() runs once per main loop. The commit log is off
            # during these loops (run_main_loops deletes every breakpoint):
            # the ROM compare below covers them.
            kb.run_main_loops(5)
        self.assertEqual(ops, [], "flash erase/program commits")
        self.assertEqual(kb.cmd("dump rom 0x0 0xffff"), self.rom_before, "code memory changed")


class TestMinimalFRow(unittest.TestCase):
    """Fn2 + F toggles the F-row swap layer here too (TG(_FROW) is not an LED
    key): 1 sends F1, then 1 again after a second toggle."""

    KEY_1, KEY_F = (1, 0), (4, 2)

    @classmethod
    def setUpClass(cls):
        cls.kb = kb = K530Sim(firmware=MINIMAL)
        kb.boot()
        kb.mark_usb_configured()

    @classmethod
    def tearDownClass(cls):
        cls.kb.close()

    def run_keys(self, *steps):
        """steps: (key, pressed) pairs, each followed by a full settle; the
        keycodes of the new reports."""
        kb = self.kb
        before = len(kb.ep1_reports())
        for key, down in steps:
            (kb.matrix.press if down else kb.matrix.release)(*key)
            kb.drive()
        return [[b for b in r[2:] if b] for r in kb.ep1_reports()[before:]]

    def test_fn2_f_toggles_frow(self):
        toggle = ((FN2, True), (self.KEY_F, True), (self.KEY_F, False), (FN2, False))
        tap_1 = ((self.KEY_1, True), (self.KEY_1, False))
        self.assertEqual(self.run_keys(*toggle), [], "Fn2 + F sends nothing")
        self.assertEqual(self.run_keys(*tap_1), [[0x3A], []], "_FROW on: 1 = F1")
        self.assertEqual(self.run_keys(*toggle), [])
        self.assertEqual(self.run_keys(*tap_1), [[0x1E], []], "_FROW off: 1")


class TestMinimalEscape(unittest.TestCase):
    """The two ways back to the stock ISP on the first image flashed. One
    simulator session; each power-on resets it."""

    @classmethod
    def setUpClass(cls):
        cls.kb = K530Sim(firmware=MINIMAL)

    @classmethod
    def tearDownClass(cls):
        cls.kb.close()

    def power_on(self, pressed=(), **kw):
        result, _ = power_on(pressed, sess=self.kb, **kw)
        return result

    def test_no_key_boots_app(self):
        self.assertEqual(self.power_on(), "app")
        self.assertEqual(self.kb.early_reads, early_isp.READS)

    def test_no_key_from_stock_boot_clock_boots_app(self):
        self.assertEqual(self.power_on(stage_sfr=early_isp.STOCK_ENTRY_SFRS), "app")

    def test_key_held_enters_isp(self):
        """Esc and Enter, the two escape keys."""
        for key in (ESC, ENTER):
            with self.subTest(key=key):
                self.assertEqual(self.power_on([key]), "isp")
                early_isp.check_isp_entry_state(self, self.kb)

    def test_other_key_held_boots_app(self):
        """Space (on hardware it escaped with the "any key" image) now starts the app."""
        self.assertEqual(self.power_on([SPACE]), "app")
        self.assertEqual(self.power_on([ESC, SPACE]), "isp")

    def test_key_held_from_stock_boot_clock(self):
        """From the clock the stock bootloader hands over (24 MHz RC, PLL off)."""
        self.assertEqual(self.power_on([ESC], stage_sfr=early_isp.STOCK_ENTRY_SFRS), "isp")
        early_isp.check_isp_entry_state(self, self.kb)

    def test_report5_jumps(self):
        sim = Sim(firmware=MINIMAL)
        out = sim.trigger_isp_jump()
        self.assertEqual(sim.stopped_at(out), sim.ISP_BOOTLOADER, out)
        self.assertEqual((sim.acc(out), sim.reg_b(out)), (sim.ISP_MAGIC_ACC, sim.ISP_MAGIC_B))

    def test_report5_wrong_payload_no_jump(self):
        sim = Sim(firmware=MINIMAL)
        out = sim.trigger_isp_jump(confirm=(0x05, 0x00))
        self.assertEqual(sim.stopped_at(out), sim.SLED_END, "usb_task() must return without a jump")
        self.assertNotEqual(sim.acc(out), sim.ISP_MAGIC_ACC, "isp_jump()'s A = 0x5A must not have run")


class TestMinimalStockBoot(stock_boot.TestK530StockBoot):
    """test_k530_stock_boot.py's tests on the `minimal` image: cold boot to
    main through the stock bootloader, the app's clock start, a key held and
    report 5 each reaching boot_isp_loop (0xFC03) with the clocks on. Skips
    without SMK_STOCK_BOOTLOADER."""

    firmware = MINIMAL

    def test_session_runs_minimal(self):
        self.assertEqual(self.kb.firmware, MINIMAL)
        self.assertNotIn("led_enable_sink", self.kb.sym, "not the minimal image")


if __name__ == "__main__":
    unittest.main()

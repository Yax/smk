#!/usr/bin/env python3
"""Redragon K530 Pro: LED drive, driven through the patched uCsim simulator.

TestLedWalk checks the LED walk test image (layout `ledwalk`): one LED
position lit at 25 % duty, Space/Bsp walk it, Enter types the position, 1/2/3
light the whole matrix in one colour, and the LEDs are blank during the key
scan (redragon plan, Review Focus 5).

TestRgb checks the RGB matrix of the default image: one of the 15 row/colour
sinks at a time, row X never on, blank during the key scan, the Fn2 LED keys,
the layer colours (layer_led_color: _FROW, _FN1, _FNUM), the settings save (inside the settings sector only, never at boot) and that
typing still works with the LEDs running.

Run from the repo root (inside `nix develop`, after building firmware):

    meson compile -C build redragon-k530-pro_ledwalk_smk.hex redragon-k530-pro_default_smk.hex
    python3 -m unittest discover -s tests -p test_k530_leds.py -v

Override the images with SMK_K530_LEDWALK_FIRMWARE and SMK_K530_FIRMWARE. Walk rows: 0 = the extra
LED row X (stock LED row 0), 1-5 = smk LED rows 0-4. Colours 0/1/2 = R/G/B.
Row/col of keys are smk matrix indices (stock row - 1).
"""

import re
import unittest
from pathlib import Path

from sim import Sim, find_board_firmware, load_symbols, read_intel_hex
from devices import K530Sim, K530_SAVE_TICKS, P5, P7, power_on

LEDWALK = find_board_firmware("redragon-k530-pro", "ledwalk")
DEFAULT = find_board_firmware("redragon-k530-pro")

SP = 0x81
P0, P4, P6 = 0x80, 0xB0, 0xC0

# LED row sink pins (kbdef.h RGB_R*), high = on: {(walk row, colour): (port, bit)}.
SINKS = {
    (0, 0): (P4, 1), (0, 1): (P6, 0), (0, 2): (P4, 0),   # row X
    (1, 0): (P0, 4), (1, 1): (P6, 1), (1, 2): (P0, 3),   # smk LED row 0
    (2, 0): (P6, 7), (2, 1): (P6, 2), (2, 2): (P6, 6),
    (3, 0): (P0, 2), (3, 1): (P6, 3), (3, 2): (P5, 7),
    (4, 0): (P4, 5), (4, 1): (P6, 4), (4, 2): (P4, 6),
    (5, 0): (P4, 3), (5, 1): (P6, 5), (5, 2): (P4, 4),
}
SINK_PORTS = sorted({port for port, _ in SINKS.values()})
WALK_ROWS, COLOURS, COLS = 6, 3, 14

# Column -> (address space, DUTY2L, DUTY2H, bank) for LED_PWM_C0..C13
# (kbdef.h; addresses from sh68f90.h). Bank 4 lives in SFR space, banks 0/1 in
# XDATA.
DUTY2 = {
    0: ("sfr", 0xCE, 0xC3, 4), 1: ("sfr", 0xC1, 0xC4, 4), 2: ("sfr", 0xC2, 0xC5, 4),   # PWM40-42
    3: ("xram", 0xFFD5, 0xFFED, 0), 4: ("xram", 0xFFD4, 0xFFEC, 0),                     # PWM05, 04
    5: ("xram", 0xFFD3, 0xFFEB, 0), 6: ("xram", 0xFFD2, 0xFFEA, 0),                     # PWM03, 02
    7: ("xram", 0xFFD1, 0xFFE9, 0), 8: ("xram", 0xFFD0, 0xFFE8, 0),                     # PWM01, 00
    9: ("xram", 0xFFDB, 0xFFF3, 1), 10: ("xram", 0xFFDA, 0xFFF2, 1),                    # PWM15, 14
    11: ("xram", 0xFFD9, 0xFFF1, 1), 12: ("xram", 0xFFD8, 0xFFF0, 1),                   # PWM13, 12
    13: ("xram", 0xFFD7, 0xFFEF, 1),                                                    # PWM11
}
# PWMnPERDL/H per bank.
PERIOD = {0: ("xram", 0xFF98, 0xFF9C), 1: ("xram", 0xFF99, 0xFF9D), 4: ("sfr", 0xDD, 0xDE)}
# PWMxyCON of the banks that drive LED columns: PWM00-05 and PWM10-15 at
# XDATA 0xFF80-0xFF8B, PWM40-42 in SFR space.
PWM_CON_XRAM = (0xFF80, 12)
PWM_CON_SFR = (0xDA, 0xDB, 0xDC)
PWM_MODE_ENABLE, PWM_SS = 0x80, 0x08

ESC, SPACE, BSPC, ENTER = (0, 0), (5, 4), (13, 0), (13, 2)
KEY_1, KEY_2, KEY_3 = (1, 0), (2, 0), (3, 0)
KEY_Z, KEY_X, KEY_C = (1, 3), (2, 3), (3, 3)  # Fn2: the link keys 2.4G, BT1, BT2

# Registers dumped at each stop: every SFR, and the XDATA PWM block.
SNAPSHOT = "dump sfr 0x80 0xff;dump xram 0xff80 0xffff"

DPL = 0x82   # SDCC passes a function's first uint8_t argument in DPL

# Bit addresses of the 18 sink pins (every sink port is bit-addressable), for
# `set bit`: forcing them all high models a stale sink left by a missing clear.
FORCE_ALL_SINKS = ";".join("set bit 0x%x 1" % (port + bit) for port, bit in SINKS.values())

# Direction registers (PxCR, 1 = output) of the sink ports.
SINK_PORT_CR = {P0: 0xE1, P4: 0xE5, P5: 0xE6, P6: 0xE7}
ROW_X = {(0, 0), (0, 1), (0, 2)}           # walk row 0 = the extra LED row X
RGB_SINKS = {(r, c) for r in range(1, WALK_ROWS) for c in range(COLOURS)}   # smk LED rows 0-4

# PWM channels that drive an LED column (kbdef.h LED_PWM_C*). PWM10 runs bank 1
# without its pin; bank 2 (XDATA 0xFF8C-0xFF91) stays off.
LED_PWM = {"PWM00CON", "PWM01CON", "PWM02CON", "PWM03CON", "PWM04CON", "PWM05CON",
           "PWM11CON", "PWM12CON", "PWM13CON", "PWM14CON", "PWM15CON",
           "PWM40CON", "PWM41CON", "PWM42CON"}
PWM_BANK2_CON = (0xFF8C, 6)


# --- helpers shared with the RGB matrix tests -------------------------------
# The helpers let uCsim do the work at each stop with breakpoint `commands`
# that end in `go`, and stop it once, with a hit count; the stopping
# breakpoint's `commands delete` clears every breakpoint without another round
# trip. The flake's patched uCsim answers every console command at once, so
# this is now only fewer round trips; an unpatched uCsim (which polls its
# console every 100 ms after its first 2 s) still runs these tests, slower.
class Regs:
    """SFR and PWM XDATA registers at one stop ({address: byte}; the SFR
    range 0x80-0xFF and the XDATA range 0xFF80-0xFFFF do not overlap)."""

    def __init__(self, text):
        self.mem = K530Sim.parse_dump(text)

    def sinks_high(self):
        """The (walk row, colour) positions whose sink latch is high."""
        return {pos for pos, (port, bit) in SINKS.items() if self.mem[port] & (1 << bit)}

    def column_duties(self):
        """DUTY2 of each LED column, {col: value}."""
        return {c: self.mem[lo] | self.mem[hi] << 8 for c, (_, lo, hi, _) in DUTY2.items()}

    def bank_period(self, bank):
        _, lo, hi = PERIOD[bank]
        return self.mem[lo] | self.mem[hi] << 8

    def pwm_outputs_on(self):
        """Names of the LED PWM channels whose CON still has the bank running
        or the pin output (PWM_SS) selected."""
        base, n = PWM_CON_XRAM
        cons = [("PWM%d%dCON" % (i // 6, i % 6), self.mem[base + i]) for i in range(n)]
        cons += [("PWM4%dCON" % i, self.mem[a]) for i, a in enumerate(PWM_CON_SFR)]
        return [name for name, con in cons if con & (PWM_MODE_ENABLE | PWM_SS)]

    def pwm_pins_on(self):
        """Names of every PWMxyCON (banks 0, 1, 2 and 4) with its pin output
        (PWM_SS) enabled."""
        cons = [("PWM%d%dCON" % (i // 6, i % 6), self.mem[0xFF80 + i]) for i in range(18)]
        cons += [("PWM4%dCON" % i, self.mem[a]) for i, a in enumerate(PWM_CON_SFR)]
        return {name for name, con in cons if con & PWM_SS}

    def bank2_cons(self):
        base, n = PWM_BANK2_CON
        return [self.mem[base + i] for i in range(n)]


def snapshots(kb, at, stop, stop_hits, before=()):
    """Run until the stop_hits-th fetch of `stop`, taking a Regs snapshot at
    every fetch of `at` on the way (uCsim dumps and goes on by itself).
    `before`: extra breakpoint commands set up first (e.g. a stimulus that
    runs at another address and goes on)."""
    out = kb.batch(["delete"] + list(before) + ["break 0x%x" % at, "commands " + SNAPSHOT + ";go",
                    "break 0x%x %d" % (stop, stop_hits), "commands delete", "run"])[-1]
    if kb.stopped_at(out) != stop:
        raise AssertionError("stopped at %r, not at 0x%x" % (kb.stopped_at(out), stop))
    # each snapshot starts with the P0 line of its SFR dump
    parts = re.split(r"^(?=0x80 )", out, flags=re.M)[1:]
    return [Regs(p) for p in parts]


def return_site(kb, func):
    """The return address of `func` (a function with a single call site)."""
    out = kb.batch(["delete", "break 0x%x" % kb._a(func), "commands delete", "run"])[-1]
    if kb.stopped_at(out) != kb._a(func):
        raise AssertionError("%s never ran" % func)
    sp = kb.get_sfr(SP)
    lo, hi = kb.get_iram(sp - 1, 2)
    return hi << 8 | lo


def snapshots_after(kb, func, n, before=()):
    """Regs at n consecutive returns from `func`. return_site() leaves the
    session at the entry of `func`, a fetch the hit count does not see, so
    the n-th counted entry is the (n+1)-th call and n returns lie before it."""
    snaps = snapshots(kb, return_site(kb, func), kb._a(func), n, before)
    assert len(snaps) == n, "%d snapshots, expected %d" % (len(snaps), n)
    return snaps


def snapshots_at_row_reads(kb, scans):
    """Regs at the start of every user_matrix_read_rows call (inside the key
    scan) during `scans` full scans. No key is pressed."""
    snaps = snapshots(kb, kb._a("user_matrix_read_rows"), kb._a("user_matrix_scan_post"), scans)
    assert len(snaps) == scans * 14 * 2, "%d row reads in %d scans" % (len(snaps), scans)
    return snaps


def tap(kb, key):
    """Press and release one key; returns once the release has reached
    layout_process_record (so the press handler has completed). While the
    key is down, uCsim itself pulls its row low whenever the firmware selects
    its column (user_matrix_col_select/_deselect breakpoints)."""
    col, _ = key
    lpr = kb._a("layout_process_record")
    stage = lambda p7, p5: "set mem xram 0x%x 0x%02x;set mem xram 0x%x 0x%02x" % (
        kb.PIN_STAGE[P7], p7, kb.PIN_STAGE[P5], p5)
    kb.matrix.clear()
    idle = stage(*kb.matrix.levels(None))
    kb.matrix.press(*key)
    cond = '1 if "sfr[0x%02x]==%d"' % (DPL, col)
    out = kb.batch(["delete",
                    "break 0x%x %s" % (kb._a("user_matrix_col_select"), cond),
                    "commands " + stage(*kb.matrix.levels(col)) + ";go",
                    "break 0x%x %s" % (kb._a("user_matrix_col_deselect"), cond),
                    "commands " + idle + ";go",
                    "break 0x%x" % lpr, "run"])[-1]
    if kb.stopped_at(out) != lpr:
        raise AssertionError("key %r never reached layout_process_record" % (key,))
    kb.matrix.release(*key)
    out = kb.batch(["delete"] + idle.split(";") + ["break 0x%x" % lpr, "commands delete", "run"])[-1]
    if kb.stopped_at(out) != lpr:
        raise AssertionError("release of %r never reached layout_process_record" % (key,))


def snapshots_after_stale_sinks(kb, n):
    """Regs at n returns from led_enable_sink, with all 18 sink latches forced
    high at the start of every LED subframe (indicators_update_step entry):
    a subframe that does not clear the old sinks first leaves them on."""
    force = ["break 0x%x" % kb._a("indicators_update_step"), "commands " + FORCE_ALL_SINKS + ";go"]
    return snapshots_after(kb, "led_enable_sink", n, before=force)


def drive(kb, scans=None, before=()):
    """Run `scans` full key scans (default K530Sim.SETTLE_SCANS, past the key
    debounce) with the keys in kb.matrix.pressed held (K530Sim.drive: one
    batch, no round trip per row read). Returns the run's output."""
    return kb.drive(scans, before)


def press(kb, *keys):
    for k in keys:
        kb.matrix.press(*k)
    drive(kb)


def release(kb, *keys):
    for k in keys:
        kb.matrix.release(*k)
    drive(kb)


def tap_held(kb, key, held=()):
    """Tap `key` while the `held` keys stay down (they must already be down)."""
    for k in held:
        kb.matrix.press(*k)
    press(kb, key)
    release(kb, key)


def main_loops(kb, n):
    """Run until the main loop has reached kb_update_switches() n times."""
    a = kb._a("kb_update_switches")
    out = kb.batch(["delete", "break 0x%x %d" % (a, n), "commands delete", "run"])[-1]
    if kb.stopped_at(out) != a:
        raise AssertionError("main loop did not come round (stopped at %r)" % (kb.stopped_at(out),))


def repaint(kb):
    """Run until the effect has repainted the whole frame with the current
    settings: indicators_update_step() re-arms the repaint once every 70
    subframes, and the next main loop paints."""
    a = kb._a("indicators_update_step")
    out = kb.batch(["delete", "break 0x%x 80" % a, "commands delete", "run"])[-1]
    if kb.stopped_at(out) != a:
        raise AssertionError("LED subframes did not run (stopped at %r)" % (kb.stopped_at(out),))
    main_loops(kb, 2)


def setUpModule():
    if LEDWALK is None:
        raise unittest.SkipTest("no redragon-k530-pro ledwalk firmware .hex "
                                "(build it: meson compile -C build redragon-k530-pro_ledwalk_smk.hex)")
    if DEFAULT is None:
        raise unittest.SkipTest("no redragon-k530-pro default firmware .hex "
                                "(build it: meson compile -C build redragon-k530-pro_default_smk.hex)")
    reason = Sim(firmware=LEDWALK).available()
    if reason:
        raise unittest.SkipTest(reason)


class TestLedWalk(unittest.TestCase):
    """One booted simulator for the class; setUp puts the walk back at the
    first position."""

    @classmethod
    def setUpClass(cls):
        cls.kb = K530Sim(firmware=LEDWALK)
        cls.kb.boot()
        cls.kb.mark_usb_configured()
        cls.boot_walk = cls.walk(cls.kb)

    @classmethod
    def tearDownClass(cls):
        cls.kb.close()

    WALK = ("walk_row", "walk_color", "walk_col", "walk_all")

    @classmethod
    def walk(cls, kb):
        """(walk_row, walk_color, walk_col, walk_all)"""
        outs = kb.batch(["dump xram 0x%x 0x%x" % (kb._a(n), kb._a(n)) for n in cls.WALK])
        return tuple(kb.parse_dump(o)[kb._a(n)] for o, n in zip(outs, cls.WALK))

    def set_walk(self, row, color, col, all_=0):
        self.kb.batch(["set mem xram 0x%x 0x%02x" % (self.kb._a(n), v)
                       for n, v in zip(self.WALK, (row, color, col, all_))])

    def setUp(self):
        self.kb.matrix.clear()
        self.set_walk(0, 0, 0)

    def test_starts_at_first_position(self):
        self.assertEqual(self.boot_walk, (0, 0, 0, 0))

    def test_space_advances(self):
        tap(self.kb, SPACE)
        self.assertEqual(self.walk(self.kb), (0, 0, 1, 0))
        for _ in range(13):
            tap(self.kb, SPACE)
        self.assertEqual(self.walk(self.kb), (0, 1, 0, 0))
        for _ in range(28):
            tap(self.kb, SPACE)
        self.assertEqual(self.walk(self.kb), (1, 0, 0, 0))

    def test_wraps_both_ways(self):
        tap(self.kb, BSPC)
        self.assertEqual(self.walk(self.kb), (5, 2, 13, 0))
        tap(self.kb, SPACE)
        self.assertEqual(self.walk(self.kb), (0, 0, 0, 0))

    def test_single_sink_only(self):
        for pos, n in (((0, 0, 0), 20), ((3, 2, 9), 200)):
            self.set_walk(*pos)
            for i, regs in enumerate(snapshots_after(self.kb, "led_enable_sink", n)):
                self.assertEqual(regs.sinks_high(), {pos[:2]}, f"walk {pos}, stop {i}")

    def test_stale_sinks_cleared(self):
        # every sink forced high before each subframe: only the walk LED's
        # sink may be high when led_enable_sink returns
        self.set_walk(3, 2, 9)
        for i, regs in enumerate(snapshots_after_stale_sinks(self.kb, 20)):
            self.assertEqual(regs.sinks_high(), {(3, 2)}, f"stop {i}: stale sinks left on")

    def test_only_selected_column_has_duty(self):
        for pos in ((0, 0, 0), (4, 1, 9), (5, 2, 13)):
            self.set_walk(*pos)
            for regs in snapshots_after(self.kb, "led_enable_sink", 3):
                duties = regs.column_duties()
                col = pos[2]
                self.assertEqual({c for c, d in duties.items() if d}, {col}, f"walk {pos}: {duties}")
                self.assertEqual(duties[col] * 4, regs.bank_period(DUTY2[col][3]),
                                 f"walk {pos}: column {col} is not at 25 % duty")

    def test_blank_during_scan(self):
        self.set_walk(2, 1, 5)
        for regs in snapshots_after(self.kb, "indicators_update_step", 1):
            self.assertEqual(regs.sinks_high(), {(2, 1)}, "the LED must be lit between scans")
            self.assertNotEqual(regs.pwm_outputs_on(), [], "the PWM must drive the columns between scans")
        for i, regs in enumerate(snapshots_at_row_reads(self.kb, 3)):
            self.assertEqual(regs.sinks_high(), set(), f"row read {i}: a sink is on during the scan")
            self.assertEqual(regs.pwm_outputs_on(), [], f"row read {i}: PWM still drives the columns")

    def test_enter_types_position(self):
        self.set_walk(4, 1, 7)          # smk LED row 3, green, column 7
        before = len(self.kb.ep1_reports())
        tap(self.kb, ENTER)
        new = self.kb.ep1_reports()[before:]
        typed = [(r[0], r[2]) for r in new if r[2]]
        # r 3 G(shift+g) 0 7 Enter
        self.assertEqual(typed, [(0, 0x15), (0, 0x20), (0x02, 0x0A), (0, 0x27), (0, 0x24), (0, 0x28)], new)
        self.assertEqual(new[-1], [0] * 8, "every typed key must be released")

    def test_enter_types_row_x(self):
        self.set_walk(0, 0, 12)
        before = len(self.kb.ep1_reports())
        tap(self.kb, ENTER)
        typed = [(r[0], r[2]) for r in self.kb.ep1_reports()[before:] if r[2]]
        # x 0 R(shift+r) 1 2 Enter
        self.assertEqual(typed, [(0, 0x1B), (0, 0x27), (0x02, 0x15), (0, 0x1E), (0, 0x1F), (0, 0x28)])

    def test_all_mode_one_sink_at_a_time(self):
        tap(self.kb, KEY_2)
        self.assertEqual(self.walk(self.kb)[1::2], (1, 1), "'2' turns all mode on in green")
        seen = set()
        for i, regs in enumerate(snapshots_after(self.kb, "led_enable_sink", 200)):
            on = regs.sinks_high()
            self.assertEqual(len(on), 1, f"stop {i}: sinks {on}")
            self.assertEqual({c for _, c in on}, {1}, f"stop {i}: only green sinks may be on, got {on}")
            seen |= on
            if i < 6:
                self.assertEqual(set(regs.column_duties().values()), {0x40},
                                 "all columns at 25 % in all mode")
        self.assertEqual(seen, {(r, 1) for r in range(WALK_ROWS)}, "every LED row must be lit in green")

    def test_all_mode_toggles(self):
        tap(self.kb, KEY_3)
        self.assertEqual(self.walk(self.kb)[1::2], (2, 1))
        tap(self.kb, KEY_3)
        self.assertEqual(self.walk(self.kb)[3], 0, "the same key again turns all mode off")
        tap(self.kb, KEY_1)
        tap(self.kb, KEY_2)
        self.assertEqual(self.walk(self.kb)[1::2], (1, 1), "another colour key switches the colour")

    def test_settings_never_marked_dirty(self):
        """The walk image never writes flash: no code refers to
        settings_mark_dirty(), and the delayed save (settings_changed()) is not
        in the image."""
        self.assertEqual(code_refs_to(LEDWALK, "settings_mark_dirty"), [],
                         "ledwalk code refers to settings_mark_dirty()")
        self.assertNotIn("settings_changed", load_symbols(Path(LEDWALK).with_suffix(".map")),
                         "ledwalk has the delayed settings save")

    def test_early_isp_still_works(self):
        result, sess = power_on([ESC], firmware=LEDWALK)
        try:
            self.assertEqual(result, "isp")
            self.assertEqual(sess.firmware, LEDWALK)
            self.assertEqual(power_on([ENTER], sess=sess)[0], "isp")
            self.assertEqual(power_on([SPACE], sess=sess)[0], "app")
        finally:
            sess.close()

    def test_isp_report_jumps(self):
        sim = Sim(firmware=LEDWALK)
        out = sim.trigger_isp_jump()
        self.assertEqual(sim.stopped_at(out), sim.ISP_BOOTLOADER, out)
        self.assertEqual((sim.acc(out), sim.reg_b(out)), (sim.ISP_MAGIC_ACC, sim.ISP_MAGIC_B))


# --- RGB matrix of the default image -----------------------------------------
FN1, FN2 = (9, 4), (12, 4)
KEY_8, KEY_9, KEY_0, MINUS, EQUAL = (8, 0), (9, 0), (10, 0), (11, 0), (12, 0)
KEY_A, KEY_Q, LSHIFT, RCTRL, LGUI = (1, 2), (1, 1), (0, 3), (13, 4), (1, 4)

# user_settings_t (src/smk/settings.h) byte offsets
LED_EFFECT, LED_BRIGHTNESS, LED_SPEED, LED_COLOR = 0, 1, 2, 3
HUE_WHITE = 16                                  # led_effect.h LED_SOLID_WHITE
FX_RADIAL, FX_HORIZONTAL, FX_SOLID, FX_OFF = 0, 1, 3, 4     # src/smk/led_effect.h
LED_BRIGHTNESS_STEP = 32

# Layer indication (layouts/default/layout.c layer_led_color, indicators.c)
KEY_F = (4, 2)
KEY_B = (5, 3)
LED_ROWS = WALK_ROWS - 1
FROW = 1                                        # _FROW
ORANGE, CYAN, GREEN = (255, 80, 0), (0, 200, 255), (0, 255, 0)   # _FROW, _FN1, _FNUM
LAYER_LED_MIN_BRIGHTNESS = 64
WHITE = (255, 190, 140)                         # indicators.c white_rgb (Solid white)
BACKGROUND = tuple(c >> 2 for c in WHITE)       # Solid white at 255 under a layer: >> 2
NUMBER_ROW = [(c, 0) for c in range(1, 13)]     # 1 ... =


def scaled(rgb, scale):
    """A layer colour at `scale` (indicators.c: c * scale >> 8)."""
    return tuple(c * scale >> 8 for c in rgb)

# The settings sector: smk puts it two 512-byte sectors below the bootloader
# (meson.build: FLASH_CFG_ADDR = flash_size - bootloader_size - 2 * 512), so on
# the SH68F90 (64 KiB, 4 KiB bootloader) it is 0xEC00-0xEDFF: clear of the
# stock reset stub at 0xEFFB-0xEFFF and of the stock bootloader at 0xF000.
FLASH_CFG_ADDR, FLASH_SECTOR = 0xEC00, 0x200
IB_CON1, IB_CON5, XPAGE, IB_OFFSET = 0xF2, 0xF6, 0xF7, 0xFB
SSP_ERASE, SSP_PROGRAM = 0xE6, 0x6E



def flash_log(kb):
    """Breakpoint commands that dump IB_CON1..IB_OFFSET (op, XPAGE, offset) at
    every flash erase/program commit: right after flash.c's ssp_run() writes
    the last key (`mov IB_CON5,#0x06`, 75 F6 06). (uCsim does not run the
    commands of a `break sfr w` event breakpoint, so a fetch breakpoint.)
    A debug .map has ssp_run's static start/end labels; a release .map has
    none, so then the whole image is searched: the instruction must occur
    exactly once, so every flash commit is still logged."""
    pat = re.compile(r"^C:\s+([0-9A-Fa-f]+)\s+(X?)Fflash\$ssp_run\$")
    ends = {}
    with open(Path(kb.firmware).with_suffix(".map")) as f:
        for line in f:
            m = pat.match(line)
            if m:
                ends[m.group(2)] = int(m.group(1), 16)
    if ends:
        lo, hi = ends[""], ends["X"]
        code = K530Sim.parse_dump(kb.cmd("dump rom 0x%x 0x%x" % (lo, hi)))
    else:
        code = read_intel_hex(kb.firmware)
        lo, hi = 0, max(code) + 1
    commits = [a for a in range(lo, hi) if [code.get(a + i) for i in range(3)] == [0x75, IB_CON5, 0x06]]
    assert len(commits) == 1, "ssp_run commit not found: %r" % commits
    return ["break 0x%x" % (commits[0] + 3), "commands dump sfr 0x%x 0x%x;go" % (IB_CON1, IB_OFFSET)]


def code_refs_to(firmware, name):
    """Addresses in the image where code calls, jumps to or takes the address
    of the code symbol `name`: LCALL / LJMP / MOV DPTR,#addr. (SDCC emits
    ACALL/AJMP only with --acall-ajmp, which smk does not use.) settings_task()
    writes only a dirty record, and two things make it dirty: settings_mark_dirty()
    and the end of the wait that settings_changed() starts. An image in which
    nothing refers to the first and which does not have the second never writes
    flash."""
    addr = load_symbols(Path(firmware).with_suffix(".map"))[name]
    mem = read_intel_hex(firmware)
    hi, lo = addr >> 8, addr & 0xFF
    return [hex(a) for a in mem if mem[a] in (0x12, 0x02, 0x90) and mem.get(a + 1) == hi and mem.get(a + 2) == lo]


def flash_ops(out):
    """[(op, address)] of the flash commits logged by flash_log()."""
    ops = []
    for part in re.split(r"^(?=\s*0xf2\b)", out, flags=re.M)[1:]:
        mem = K530Sim.parse_dump(part)
        ops.append((mem[IB_CON1], mem[XPAGE] << 8 | mem[IB_OFFSET]))
    return ops


def keycodes(report):
    return [b for b in report[2:] if b]


class TestRgb(unittest.TestCase):
    """The RGB matrix of the default image, on one booted simulator. setUp
    puts the LED settings back to the defaults and releases every key."""

    REQUIRED = ("led_enable_sink", "indicators_update_step", "user_settings")

    @classmethod
    def setUpClass(cls):
        cls.kb = kb = K530Sim(firmware=DEFAULT)
        # A blank settings sector must give the defaults in RAM without any
        # flash write.
        cls.boot_flash_ops = cls.reboot(kb)
        cls.boot_settings = cls.settings(kb) if "user_settings" in kb.sym else None
        cls._effect_snaps = None

    @staticmethod
    def reboot(kb):
        """Boot by hand with the flash commit log on (code memory, so the
        settings sector, survives the reset); the flash commits of the boot."""
        kb.cmd("reset")
        kb.cmd("set mem rom 0x%x 0x22" % kb._a("delay_us"))   # RET
        kb.cmd("set mem rom 0x%x 0x22" % kb._a("delay_ms"))   # RET
        out = kb.batch(["delete"] + flash_log(kb) + ["break 0x%x 30" % kb._a("kb_update_switches"), "run"])[-1]
        kb.cmd("delete")
        kb.mark_usb_configured()
        return flash_ops(out)

    @classmethod
    def tearDownClass(cls):
        cls.kb.close()

    @staticmethod
    def settings(kb):
        """(led_effect, led_brightness, led_speed, led_color)"""
        a = kb._a("user_settings")
        return tuple(kb.get_xram(a, 4))

    def set_settings(self, effect=FX_RADIAL, brightness=255, speed=4, color=HUE_WHITE):
        a = self.kb._a("user_settings")
        self.kb.cmd("set mem xram 0x%x 0x%02x 0x%02x 0x%02x 0x%02x" % (a, effect, brightness, speed, color))

    def setUp(self):
        missing = [n for n in self.REQUIRED if n not in self.kb.sym]
        self.assertEqual(missing, [], "default image has no RGB matrix")
        if self.kb.matrix.pressed:
            self.kb.matrix.clear()
            drive(self.kb)
        self.set_settings()
        if self.layer_state():                       # a failed layer test left a layer on
            self.kb.cmd("set mem xram 0x%x 0" % self.kb._a("layer_state"))
            main_loops(self.kb, 2)

    def layer_state(self):
        return self.kb.get_xram(self.kb._a("layer_state"))[0]

    def effect_snaps(self):
        """600 Regs at led_enable_sink return with the default effect, shared
        by the tests that only read them."""
        if TestRgb._effect_snaps is None:
            TestRgb._effect_snaps = snapshots_after(self.kb, "led_enable_sink", 600)
        return TestRgb._effect_snaps

    def new_reports(self, before):
        return self.kb.ep1_reports()[before:]

    # --- defaults and flash ----------------------------------------------
    def save_now(self):
        """End the wait after the last LED key (kbdef.h SETTINGS_SAVE_DELAY_MS)
        and run until the main loop has saved; the flash commits."""
        kb = self.kb
        ticks = kb._a("timer_ticks")
        lo, hi = kb.get_xram(ticks, 2)
        t = (lo | hi << 8) + K530_SAVE_TICKS & 0xFFFF
        kb.cmd("set mem xram 0x%x 0x%02x 0x%02x" % (ticks, t & 0xFF, t >> 8))
        return flash_ops(drive(kb, scans=kb.SETTLE_SCANS + 3, before=flash_log(kb)))

    def test_led_keys_save_once_after_the_wait(self):
        """Several LED keys: no flash write while the wait runs, then one
        erase. A change taken back: no write at all."""
        kb = self.kb
        self.set_settings(effect=FX_SOLID, color=3)
        self.save_now()                         # the record in flash = these settings, or no wait pending
        kb.cmd("set mem rom 0x%x 0xff" % FLASH_CFG_ADDR)   # no record, so the next save must write
        log = []
        HUE_UP, HUE_DN = (11, 2), (10, 2)
        kb.matrix.press(*FN2)
        log += flash_ops(drive(kb, before=flash_log(kb)))
        for key in (HUE_UP, HUE_UP, HUE_UP):
            for down in (True, False):
                (kb.matrix.press if down else kb.matrix.release)(*key)
                log += flash_ops(drive(kb, before=flash_log(kb)))
        self.assertEqual(self.settings(kb)[LED_COLOR], 6)
        self.assertEqual(log, [], "no flash write while the wait runs")
        self.assertEqual([op for op, _ in self.save_now()].count(SSP_ERASE), 1, "one erase for three keys")
        self.assertEqual(self.save_now(), [], "nothing more to save")
        tap_held(kb, HUE_UP, [FN2])
        tap_held(kb, HUE_DN, [FN2])
        release(kb, FN2)
        self.assertEqual(self.save_now(), [], "a change taken back writes nothing")

    def test_blank_sector_boots_defaults_without_write(self):
        self.assertEqual(self.boot_settings, (FX_SOLID, 128, 4, 0), "defaults: Solid, brightness 128, speed 4, red")
        self.assertEqual(self.boot_flash_ops, [], "no flash write may happen at boot")

    def test_save_writes_only_settings_sector(self):
        kb = self.kb
        rom_out = lambda lo, hi: kb.cmd("dump rom 0x%x 0x%x" % (lo, hi))
        outside_before = rom_out(FLASH_CFG_ADDR + FLASH_SECTOR, 0xFFFF)
        press(kb, FN2)
        tap_held(kb, KEY_9, [FN2])
        release(kb, FN2)
        ops = self.save_now()
        self.assertIn(SSP_ERASE, [op for op, _ in ops], f"Fn2+9 must save the settings; flash ops {ops}")
        outside = [(hex(op), hex(a)) for op, a in ops if not FLASH_CFG_ADDR <= a < FLASH_CFG_ADDR + FLASH_SECTOR]
        self.assertEqual(outside, [], "flash written outside the settings sector")
        self.assertEqual(rom_out(FLASH_CFG_ADDR + FLASH_SECTOR, 0xFFFF), outside_before,
                         "code memory above the settings sector changed")
        rec = K530Sim.parse_dump(rom_out(FLASH_CFG_ADDR, FLASH_CFG_ADDR + 3))
        self.assertEqual([rec[FLASH_CFG_ADDR + i] for i in range(4)], [0x5A, 0xA4, 9, FX_HORIZONTAL],
                         "settings record: magic (NVM_RECORD_VERSION 1), length, led_effect")

    # --- multiplex (Review Focus 5) --------------------------------------
    def test_one_sink_at_a_time(self):
        for i, regs in enumerate(self.effect_snaps()):
            on = regs.sinks_high()
            self.assertEqual(len(on), 1, f"stop {i}: sinks {on}")

    def test_all_15_sinks_used(self):
        seen = set()
        for regs in self.effect_snaps():
            seen |= regs.sinks_high()
        self.assertEqual(seen, RGB_SINKS, "every row/colour sink must be lit by the effect")

    def test_row_x_never_enabled(self):
        snaps = self.effect_snaps() + snapshots_at_row_reads(self.kb, 2)
        for i, regs in enumerate(snaps):
            self.assertEqual(regs.sinks_high() & ROW_X, set(), f"stop {i}: a row X sink is high")
        regs = snaps[-1]
        self.assertEqual(regs.mem[SINK_PORT_CR[P4]] & 0x03, 0x03, "P4.0/P4.1 must be driven (outputs)")
        self.assertEqual(regs.mem[SINK_PORT_CR[P6]] & 0x01, 0x01, "P6.0 must be driven (output)")

    def test_stale_sinks_cleared(self):
        for i, regs in enumerate(snapshots_after_stale_sinks(self.kb, 45)):
            on = regs.sinks_high()
            self.assertEqual(len(on), 1, f"stop {i}: stale sinks left on: {on}")
            self.assertEqual(on & ROW_X, set(), f"stop {i}: row X on")

    def test_blank_during_scan(self):
        self.set_settings(effect=FX_SOLID)      # every row and colour lit
        lit = set()
        for regs in snapshots_after(self.kb, "indicators_update_step", 30):
            lit |= regs.sinks_high()
        self.assertEqual(lit, RGB_SINKS, "the effect must drive every row before the scan check")
        for i, regs in enumerate(snapshots_at_row_reads(self.kb, 3)):
            self.assertEqual(regs.sinks_high(), set(), f"row read {i}: a sink (rows 0-4 or X) is on")
            self.assertEqual(regs.pwm_outputs_on(), [], f"row read {i}: PWM still drives the columns")

    def test_pwm_output_only_on_led_columns(self):
        self.set_settings(effect=FX_SOLID)
        for i, regs in enumerate(snapshots_after(self.kb, "indicators_update_step", 30)):
            self.assertEqual(regs.pwm_pins_on(), LED_PWM, f"stop {i}: PWM pin outputs")
            self.assertEqual(regs.bank2_cons(), [0] * 6, f"stop {i}: bank 2 must stay off")

    def test_solid_full_duty_on_every_column(self):
        # FX_SOLID white at brightness 255: every column of a plane at the white's duty
        self.set_settings(effect=FX_SOLID)
        repaint(self.kb)
        for i, regs in enumerate(snapshots_after(self.kb, "led_enable_sink", 15)):
            (_, plane), = regs.sinks_high()
            self.assertEqual(set(regs.column_duties().values()), {WHITE[plane]}, f"stop {i}")

    def test_led_map(self):
        """Framebuffer position (LED row r, plane p, column c) -> the DUTY2
        register of column c (DUTY2 table above, from kbdef.h/sh68f90.h) while
        the sink of (row r, plane p) (SINKS table) is the one high. Every
        position gets a different value, so a swapped column, row or plane
        fails. indicators_render() is made a RET for the test so the effect
        does not repaint the staged frame."""
        kb = self.kb
        if not Path(kb.firmware).with_suffix(".cdb").exists():
            # A release build (no --debug, so no .cdb) has no static symbols
            # in its .map. In a debug build a missing led_fb fails below.
            self.skipTest("release image: the .map has no static symbols (led_fb); the debug run covers the map")
        fb = kb._xdata_static("indicators", "led_fb")
        value = lambda r, p, c: 1 + r * 3 * COLS + p * COLS + c       # 1..210, all different
        self.set_settings(effect=FX_SOLID)
        render = kb._a("indicators_render")
        first = K530Sim.parse_dump(kb.cmd("dump rom 0x%x 0x%x" % (render, render)))[render]
        kb.cmd("set mem rom 0x%x 0x22" % render)                      # RET: no repaint
        try:
            main_loops(kb, 1)       # out of any repaint the last stop interrupted
            kb.batch(["set mem xram 0x%x " % (fb + (r * 3 + p) * COLS)
                      + " ".join("0x%02x" % value(r, p, c) for c in range(COLS))
                      for r in range(WALK_ROWS - 1) for p in range(COLOURS)])
            seen = set()
            for i, regs in enumerate(snapshots_after(kb, "led_enable_sink", 30)):
                on = regs.sinks_high()
                self.assertEqual(len(on), 1, f"stop {i}: sinks {on}")
                (walk_row, plane), = on
                r = walk_row - 1
                seen.add((r, plane))
                want = {c: value(r, plane, c) for c in range(COLS)}
                self.assertEqual(regs.column_duties(), want, f"stop {i}: LED row {r}, plane {plane}")
            self.assertEqual(seen, {(r, p) for r in range(WALK_ROWS - 1) for p in range(COLOURS)},
                             "every LED row and plane must be shown")
        finally:
            kb.cmd("set mem rom 0x%x 0x%02x" % (render, first))
            self.set_settings()
            repaint(kb)             # paint over the staged frame before the next test

    # --- Fn2 LED keys ----------------------------------------------------
    def test_fn2_9_changes_effect(self):
        self.set_settings(effect=FX_SOLID)
        before = len(self.kb.ep1_reports())
        press(self.kb, FN2)
        tap_held(self.kb, KEY_9, [FN2])
        self.assertEqual(self.settings(self.kb)[LED_EFFECT], FX_RADIAL, "the last effect wraps to the first")
        tap_held(self.kb, KEY_9, [FN2])
        self.assertEqual(self.settings(self.kb)[LED_EFFECT], FX_HORIZONTAL)
        tap_held(self.kb, KEY_8, [FN2])
        self.assertEqual(self.settings(self.kb)[LED_EFFECT], FX_RADIAL, "Fn2+8: previous effect")
        tap_held(self.kb, KEY_8, [FN2])
        self.assertEqual(self.settings(self.kb)[LED_EFFECT], FX_SOLID, "the first effect wraps to the last")
        release(self.kb, FN2)
        new = self.new_reports(before)
        self.assertEqual([r for r in new if keycodes(r) or r[0]], [],
                         f"no keycode (no 9 or 8) may be sent: {new}")

    def test_fn2_0_toggles_leds(self):
        self.set_settings(effect=FX_HORIZONTAL)
        press(self.kb, FN2)
        tap_held(self.kb, KEY_0, [FN2])
        release(self.kb, FN2)     # keys are only held during drive()
        self.assertEqual(self.settings(self.kb)[LED_EFFECT], FX_OFF)
        for i, regs in enumerate(snapshots_after(self.kb, "indicators_update_step", 45)):
            self.assertEqual(regs.sinks_high(), set(), f"LEDs off, but a sink is high at stop {i}")
        press(self.kb, FN2)
        tap_held(self.kb, KEY_0, [FN2])
        release(self.kb, FN2)
        self.assertEqual(self.settings(self.kb)[LED_EFFECT], FX_HORIZONTAL, "Fn2+0 again: previous effect")

    def test_brightness_clamps(self):
        self.set_settings(brightness=0)
        press(self.kb, FN2)
        seen = []
        for _ in range(20):
            tap_held(self.kb, EQUAL, [FN2])
            seen.append(self.settings(self.kb)[LED_BRIGHTNESS])
        self.assertEqual(seen, sorted(seen), f"Fn2+= must never lower the brightness: {seen}")
        self.assertEqual(seen[-1], 255)
        self.assertEqual(seen[0], LED_BRIGHTNESS_STEP)
        seen = []
        for _ in range(20):
            tap_held(self.kb, MINUS, [FN2])
            seen.append(self.settings(self.kb)[LED_BRIGHTNESS])
        release(self.kb, FN2)
        self.assertEqual(seen, sorted(seen, reverse=True), f"Fn2+- must never wrap: {seen}")
        self.assertEqual(seen[-1], 0, "the nuphy minimum is 0")

    def test_speed_keys(self):
        self.set_settings(speed=4)
        press(self.kb, FN2)
        tap_held(self.kb, (12, 1), [FN2])        # ]
        self.assertEqual(self.settings(self.kb)[LED_SPEED], 5)
        tap_held(self.kb, (11, 1), [FN2])        # [
        tap_held(self.kb, (11, 1), [FN2])
        release(self.kb, FN2)
        self.assertEqual(self.settings(self.kb)[LED_SPEED], 3)

    # --- Solid colour (led_color, HUE_DN / HUE_UP) --------------------------
    def solid_planes(self, color):
        """Solid at brightness 255 with led_color = `color`: {plane: duty} of
        the lit subframes (a plane whose framebuffer is all 0 raises no sink,
        so it is missing). Every column of a plane must have the same duty.
        Reads the PWM registers, so it runs on a release image too."""
        self.set_settings(effect=FX_SOLID, color=color)
        repaint(self.kb)
        planes = {}
        for i, regs in enumerate(snapshots_after(self.kb, "led_enable_sink", 15)):
            (row, plane), = regs.sinks_high()
            duties = set(regs.column_duties().values())
            self.assertEqual(len(duties), 1, f"stop {i}: Solid gives every column one duty: {duties}")
            planes.setdefault(plane, set()).update(duties)
        return {p: d.pop() for p, d in planes.items() if len(d) == 1}

    def test_solid_hue_red(self):
        self.assertEqual(self.solid_planes(0), {0: 255 * 255 >> 8}, "hue 0: red only")

    def test_solid_hue_mid(self):
        # hue 8: wheel index 128 = (0, 129, 126) (led_color_wheel), scaled by 255
        self.assertEqual(self.solid_planes(8), {1: 129 * 255 >> 8, 2: 126 * 255 >> 8}, "hue 8: green + blue")

    def test_solid_white(self):
        self.assertEqual(self.solid_planes(HUE_WHITE), dict(enumerate(WHITE)), "hue 16: balanced white")

    def test_hue_keys_step_and_wrap(self):
        HUE_DN, HUE_UP = (10, 2), (11, 2)                 # ; and '
        self.set_settings(effect=FX_SOLID, color=15)
        before = len(self.kb.ep1_reports())
        press(self.kb, FN2)
        seen = []
        for _ in range(3):
            tap_held(self.kb, HUE_UP, [FN2])
            seen.append(self.settings(self.kb)[LED_COLOR])
        for _ in range(3):
            tap_held(self.kb, HUE_DN, [FN2])
            seen.append(self.settings(self.kb)[LED_COLOR])
        release(self.kb, FN2)
        self.assertEqual(seen, [16, 0, 1, 0, 16, 15], "Fn2 + ' / ; step the hue and wrap 0..16")
        new = self.new_reports(before)
        self.assertEqual([r for r in new if keycodes(r) or r[0]], [], f"the hue keys send no keycode: {new}")

    def test_hue_key_saves_settings(self):
        """Fn2 + ' marks the settings dirty: the record in the settings sector
        holds the new led_color, and the next boot reads it back."""
        kb = self.kb
        self.set_settings(effect=FX_SOLID, color=3)
        press(kb, FN2)
        tap_held(kb, (11, 2), [FN2])
        release(kb, FN2)
        self.assertIn(SSP_ERASE, [op for op, _ in self.save_now()], "Fn2 + ' must save the settings")
        rec = K530Sim.parse_dump(kb.cmd("dump rom 0x%x 0x%x" % (FLASH_CFG_ADDR, FLASH_CFG_ADDR + 7)))
        self.assertEqual([rec[FLASH_CFG_ADDR + i] for i in range(7)], [0x5A, 0xA4, 9, FX_SOLID, 255, 4, 4],
                         "record: magic, length, led_effect, led_brightness, led_speed, led_color")
        self.set_settings(effect=FX_RADIAL, color=0)
        self.assertEqual(self.reboot(kb), [], "a boot with a valid record writes no flash")
        self.assertEqual(self.settings(kb), (FX_SOLID, 255, 4, 4), "the boot restores led_color")

    def test_old_record_dropped_once(self):
        """A record of the earlier images (magic 5A A5, NVM_RECORD_VERSION 0)
        is not valid any more: the boot gives the defaults, without a flash
        write (the sector is rewritten at the next settings save only)."""
        kb = self.kb
        payload = [FX_RADIAL, 255, 4, 0, 0, 0, 0, 0, 0]
        rec = [0x5A, 0xA5, len(payload)] + payload + [sum(payload) & 0xFF]
        for i, b in enumerate(rec):
            kb.cmd("set mem rom 0x%x 0x%02x" % (FLASH_CFG_ADDR + i, b))
        self.assertEqual(self.reboot(kb), [], "no flash write at boot")
        self.assertEqual(self.settings(kb), (FX_SOLID, 128, 4, 0), "old record ignored: the defaults")
        # The same record with this version's magic is still read: only the magic drops it.
        kb.cmd("set mem rom 0x%x 0xa4" % (FLASH_CFG_ADDR + 1))
        self.assertEqual(self.reboot(kb), [])
        self.assertEqual(self.settings(kb), (FX_RADIAL, 255, 4, 0), "record with magic 5A A4 is loaded")

    # --- typing with the LEDs running (Task 1 key checks) -----------------
    def test_typing_still_works(self):
        kb = self.kb

        def typed(keys, held=()):
            """Tap `keys` (one at a time) with `held` down; the new reports."""
            before = len(kb.ep1_reports())
            if held:
                press(kb, *held)
            for k in keys:
                tap_held(kb, k, held)
            if held:
                release(kb, *held)
            return self.new_reports(before)

        for key, code in ((KEY_A, 0x04), ((0, 0), 0x29), ((5, 4), 0x2C)):
            new = typed([key])
            self.assertIn(code, [r[2] for r in new], f"key {key}: {new}")
            self.assertEqual(new[-1], [0] * 8, f"key {key} must be released: {new}")
        new = typed([RCTRL])
        self.assertIn(0x10, [r[0] for r in new], f"RCtrl: {new}")
        self.assertEqual(typed([(12, 2), (10, 4)]), [], "KC_NO positions must send nothing")

        self.assertIn(0x3A, [r[2] for r in typed([(1, 0)], [FN1])], "Fn1+1 = F1")
        self.assertIn(0x50, [r[2] for r in typed([KEY_A], [FN1])], "Fn1+A = Left")
        self.assertEqual([r for r in typed([KEY_Q], [FN1]) if keycodes(r)], [], "Fn1+Q sends nothing")
        self.assertIn(0x02, [r[0] for r in typed([LSHIFT], [FN1])], "Fn1+Shift passes")

        new = typed([FN2])
        self.assertIn(0x65, [r[2] for r in new], f"an Fn2 tap sends Menu: {new}")
        self.assertEqual(new[-1], [0] * 8, f"Menu must be released: {new}")
        new = typed([KEY_Q], [FN2])
        self.assertEqual([r for r in new if keycodes(r)], [], f"Fn2+Q sends nothing: {new}")

        self.assertEqual(kb.get_sfr(P7) & 0x80, 0x80, "P7.7 held high")
        new = typed([LGUI], [FN1])
        self.assertIn(0x08, [r[0] for r in new], f"Fn1+LGui sends Gui: {new}")
        self.assertEqual(new[-1], [0] * 8, f"Fn1+LGui must be released: {new}")
        self.assertEqual(kb.get_sfr(P7) & 0x80, 0x80, "Fn1+LGui is no lock: P7.7 stays high")
        self.assertIn(0x08, [r[0] for r in typed([LGUI])], "LGui is not blocked")

    def test_early_isp_still_works(self):
        result, sess = power_on([ESC], firmware=DEFAULT)
        try:
            self.assertEqual(result, "isp")
            self.assertEqual(power_on([ENTER], sess=sess)[0], "isp")
            self.assertEqual(power_on([SPACE], sess=sess)[0], "app")
        finally:
            sess.close()

    # --- layer indication --------------------------------------------------
    def frame(self):
        """{(col, row): (R, G, B)} of the framebuffer led_fb[row][plane][col]."""
        kb = self.kb
        if not Path(kb.firmware).with_suffix(".cdb").exists():
            # As test_led_map: a release .map has no static symbols (led_fb).
            self.skipTest("release image: the .map has no static symbols (led_fb); the debug run covers the layer colours")
        fb = kb._xdata_static("indicators", "led_fb")
        raw = kb.get_xram(fb, LED_ROWS * COLOURS * COLS)
        return {(c, r): tuple(raw[(r * COLOURS + p) * COLS + c] for p in range(COLOURS))
                for r in range(LED_ROWS) for c in range(COLS)}

    def toggle_frow(self, log=None):
        """Fn2 + F, then the main loop paints. `log`: a list that collects the
        flash commits of the run (flash_log)."""
        kb = self.kb
        before = flash_log(kb) if log is not None else ()
        for k, down in ((FN2, True), (KEY_F, True), (KEY_F, False), (FN2, False)):
            (kb.matrix.press if down else kb.matrix.release)(*k)
            out = drive(kb, before=before)
            if log is not None:
                log += flash_ops(out)
        main_loops(kb, 2)

    def assert_keys(self, frame, keys, rgb, msg):
        self.assertEqual({k: frame[k] for k in keys}, {k: rgb for k in keys}, msg)

    def test_frow_number_row_orange(self):
        self.set_settings(effect=FX_SOLID)
        repaint(self.kb)
        before = self.frame()
        self.toggle_frow()
        self.assertEqual(self.layer_state(), 1 << FROW)
        frame = self.frame()
        self.assert_keys(frame, NUMBER_ROW, scaled(ORANGE, 255), "_FROW: number row orange")
        self.assert_keys(frame, [ESC, BSPC, KEY_A, SPACE], BACKGROUND, "transparent keys: background >> 2")
        # the duties the LEDs really get: LED row 0 (walk row 1), each plane
        for i, regs in enumerate(snapshots_after(self.kb, "led_enable_sink", 15)):
            on = regs.sinks_high()
            self.assertEqual(len(on), 1, f"stop {i}: sinks {on}")
            (walk_row, plane), = on
            if walk_row == 1:
                want = {c: scaled(ORANGE, 255)[plane] if 1 <= c <= 12 else BACKGROUND[plane] for c in range(COLS)}
                self.assertEqual(regs.column_duties(), want, f"stop {i}: plane {plane}")
        self.toggle_frow()
        self.assertEqual(self.layer_state(), 0)
        self.assertEqual(self.frame(), before, "_FROW off: the frame before the toggle")

    def test_fn1_held_colours(self):
        self.set_settings(effect=FX_SOLID)
        press(self.kb, FN1)
        main_loops(self.kb, 2)
        frame = self.frame()
        release(self.kb, FN1)
        self.assertEqual(frame[KEY_A], scaled(CYAN, 255), "Fn1: A (Left) cyan")
        self.assertEqual(frame[KEY_Q], (0, 0, 0), "Fn1: Q (KC_NO) off")
        self.assertEqual(frame[LSHIFT], BACKGROUND, "Fn1: LShift (transparent) background")

    def test_fn2_link_keys_colours(self):
        """Fn2 held: Z/X/C (2.4G/BT1/BT2) lit, the active link blue, the others
        green; the K1 link unless Fn2 + Z/X/C chose one."""
        kb = self.kb
        self.set_settings(effect=FX_SOLID)
        k1, sel = kb._a("wl_k1_link"), kb._a("wl_sel_link")
        saved = kb.get_xram(k1)[0], kb.get_xram(sel)[0]
        keys = (KEY_Z, KEY_X, KEY_C)
        try:
            for k1_v, sel_v, active in ((0, 0xFF, KEY_Z), (1, 0xFF, KEY_X), (0, 2, KEY_C)):
                kb.cmd("set mem xram 0x%x 0x%02x" % (k1, k1_v))
                kb.cmd("set mem xram 0x%x 0x%02x" % (sel, sel_v))
                press(kb, FN2)
                main_loops(kb, 2)
                frame = self.frame()
                release(kb, FN2)
                want = {k: (0, 0, 255) if k == active else (0, 255, 0) for k in keys}
                self.assertEqual({k: frame[k] for k in keys}, want, f"k1={k1_v} sel={sel_v}")
        finally:
            kb.cmd("set mem xram 0x%x 0x%02x" % (k1, saved[0]))
            kb.cmd("set mem xram 0x%x 0x%02x" % (sel, saved[1]))

    def test_frow_and_fn1_show_fnum(self):
        self.set_settings(effect=FX_SOLID)
        self.toggle_frow()
        press(self.kb, FN1)
        main_loops(self.kb, 2)
        frame = self.frame()
        release(self.kb, FN1)
        self.toggle_frow()
        self.assert_keys(frame, NUMBER_ROW, scaled(GREEN, 255), "_FNUM: number row green")
        self.assertEqual(frame[KEY_A], scaled(CYAN, 255), "A: _FN1 cyan")

    def test_led_off_shows_layer_only(self):
        self.set_settings(effect=FX_OFF)
        self.toggle_frow()
        frame = self.frame()
        self.assert_keys(frame, NUMBER_ROW, scaled(ORANGE, 255), "LEDs off: number row orange")
        others = [k for k in frame if k not in NUMBER_ROW]
        self.assert_keys(frame, others, (0, 0, 0), "LEDs off: every other key dark")
        lit = set()
        for i, regs in enumerate(snapshots_after(self.kb, "led_enable_sink", 20)):
            on = regs.sinks_high()
            self.assertEqual(len(on), 1, f"stop {i}: sinks {on}")
            lit |= on
        self.assertEqual(lit, {(1, 0), (1, 1)}, "only LED row 0, R and G (orange)")
        self.toggle_frow()
        self.assertEqual(set(self.frame().values()), {(0, 0, 0)}, "layer off: no stale colour")
        for i, regs in enumerate(snapshots_after(self.kb, "indicators_update_step", 45)):
            self.assertEqual(regs.sinks_high(), set(), f"LEDs off, but a sink is high at stop {i}")

    def test_brightness_zero_floor(self):
        self.set_settings(effect=FX_SOLID, brightness=0)
        self.toggle_frow()
        frame = self.frame()
        self.toggle_frow()
        self.assert_keys(frame, NUMBER_ROW, scaled(ORANGE, LAYER_LED_MIN_BRIGHTNESS),
                         "brightness 0: the number row at the floor")
        self.assertNotEqual(frame[KEY_1], (0, 0, 0))

    def test_one_sink_at_a_time_with_layer(self):
        self.toggle_frow()
        try:
            for i, regs in enumerate(snapshots_after_stale_sinks(self.kb, 45)):
                on = regs.sinks_high()
                self.assertEqual(len(on), 1, f"stop {i}: sinks {on}")
                self.assertEqual(on & ROW_X, set(), f"stop {i}: row X on")
        finally:
            self.toggle_frow()

    def test_layer_toggle_writes_no_settings(self):
        before = self.settings(self.kb)
        log = []
        self.toggle_frow(log)
        self.toggle_frow(log)
        self.kb.matrix.press(*FN1)
        log += flash_ops(drive(self.kb, before=flash_log(self.kb)))
        self.kb.matrix.release(*FN1)
        log += flash_ops(drive(self.kb, before=flash_log(self.kb)))
        self.assertEqual(log, [], "a layer change must not write flash")
        self.assertEqual(self.settings(self.kb), before)

    def test_fn2_9_changes_effect_with_frow(self):
        self.set_settings(effect=FX_SOLID)
        self.toggle_frow()
        press(self.kb, FN2)
        tap_held(self.kb, KEY_9, [FN2])
        release(self.kb, FN2)
        self.toggle_frow()
        self.assertEqual(self.settings(self.kb)[LED_EFFECT], FX_RADIAL, "Fn2 + 9 above _FROW: next effect")

    # --- battery level (Fn2 + B) -------------------------------------------
    BAT_COLOUR, BAT_SHOW_TICKS = 128, 3300          # indicators.c
    LPDCON, LPDSEL = 0xB3, 0x89
    P7_6 = 0x40

    def force_lpd(self, k):
        """Patch battery_lpd_below() (the only LPDF read; the simulator has no
        detector) to return LPDSEL >= k: VUSB is below level k and above
        level k - 1. Returns the bytes to restore."""
        kb, a = self.kb, self.kb._a("battery_lpd_below")
        code = [0xE5, self.LPDSEL, 0x24, (256 - k) & 0xFF, 0xE4, 0x33, 0xF5, DPL, 0x22]
        old = K530Sim.parse_dump(kb.cmd("dump rom 0x%x 0x%x" % (a, a + len(code) - 1)))
        kb.cmd("set mem rom 0x%x %s" % (a, " ".join("0x%02x" % b for b in code)))
        return [old[a + i] for i in range(len(code))]

    def set_bat_ticks(self, n):
        self.kb.cmd("set mem xram 0x%x 0x%02x 0x%02x" % (self.kb._a("bat_ticks"), n & 0xFF, n >> 8))

    def bat_ticks(self):
        lo, hi = self.kb.get_xram(self.kb._a("bat_ticks"), 2)
        return hi << 8 | lo

    def fn2_b(self):
        press(self.kb, FN2)
        tap_held(self.kb, KEY_B, [FN2])
        release(self.kb, FN2)

    def shown_bar(self):
        """The duties the LEDs get while the bar shows: {col: (R, G, B)} of
        LED row 0. No other LED row may be driven."""
        self.set_bat_ticks(1000)
        duties = {}
        for i, regs in enumerate(snapshots_after(self.kb, "led_enable_sink", 9)):
            on = regs.sinks_high()
            self.assertEqual(len(on), 1, f"stop {i}: sinks {on}")
            (walk_row, plane), = on
            self.assertEqual(walk_row, 1, f"stop {i}: only LED row 0 shows the bar")
            duties[plane] = regs.column_duties()
        return {c: tuple(duties.get(p, {}).get(c, 0) for p in range(COLOURS)) for c in range(COLS)}

    def end_bar(self):
        self.set_bat_ticks(1)
        repaint(self.kb)

    def battery_bar(self, k):
        """Fn2 + B on battery with VUSB at LPD level k: (bar, P7.6 after)."""
        kb = self.kb
        old = self.force_lpd(k)
        kb.set_cable(False)
        try:
            self.fn2_b()
            self.assertEqual(kb.get_sfr(self.LPDCON), 0, "LPD left on")
            self.assertEqual(kb.get_sfr(self.LPDSEL), 0, "LPDSEL not back to 0")
            p76 = kb.get_sfr(P7) & self.P7_6
            return self.shown_bar(), p76
        finally:
            kb.set_cable(True)
            kb.cmd("set mem rom 0x%x %s" % (kb._a("battery_lpd_below"), " ".join("0x%02x" % b for b in old)))
            self.end_bar()

    def assert_bar(self, bar, n, rgb, msg):
        want = {c: rgb if 1 <= c <= n else (0, 0, 0) for c in range(COLS)}
        self.assertEqual(bar, want, msg)

    def test_battery_bar_levels(self):
        c = self.BAT_COLOUR
        for k, n, rgb in ((3, 1, (c, 0, 0)), (6, 2, (c, 0, 0)), (7, 4, (c, c, 0)), (8, 6, (c, c, 0)),
                          (9, 8, (0, c, 0)), (10, 10, (0, c, 0)), (16, 10, (0, c, 0))):
            with self.subTest(k=k):
                bar, p76 = self.battery_bar(k)
                self.assert_bar(bar, n, rgb, f"LPD level {k}: {n} keys")
                self.assertEqual(p76, self.P7_6, "the boost is back on (P7.6 = 1) on battery")

    def test_battery_on_cable_blue(self):
        """With cable power: ten blue keys, no measurement (P7.6 stays 0, the
        LPD stays off), no keycode, no settings change, no flash write."""
        kb = self.kb
        self.set_settings(effect=FX_OFF, brightness=0)
        before, was = len(kb.ep1_reports()), self.settings(kb)
        hit = kb._a("battery_lpd_below")
        kb.cmd("set mem rom 0x%x 0x80 0xfe" % hit)        # SJMP to itself: a read would hang the run
        try:
            log = []
            for k, down in ((FN2, True), (KEY_B, True), (KEY_B, False), (FN2, False)):
                (kb.matrix.press if down else kb.matrix.release)(*k)
                log += flash_ops(drive(kb, before=flash_log(kb)))
            self.assertEqual(log, [], "Fn2 + B writes no flash")
            self.assertEqual(kb.get_sfr(P7) & self.P7_6, 0, "P7.6 stays 0 on cable")
            self.assert_bar(self.shown_bar(), 10, (0, 0, self.BAT_COLOUR), "on cable: ten blue keys, LEDs off or not")
            self.assertEqual(self.settings(kb), was)
            new = self.new_reports(before)
            self.assertEqual([r for r in new if keycodes(r) or r[0]], [], f"no keycode (no B) may be sent: {new}")
        finally:
            kb.cmd("set mem rom 0x%x 0xe5 0x%02x" % (hit, self.LPDCON))
            self.set_settings()     # the next test starts from a lit frame
            self.end_bar()

    def test_battery_dark_then_bar_then_effect(self):
        """Dark while the boost settles, then the bar, then the effect again."""
        kb = self.kb
        self.set_settings(effect=FX_SOLID)
        repaint(kb)
        # per colour plane: Solid white differs from plane to plane (WHITE)
        planes = lambda snaps: {p: r.column_duties() for r in snaps for (_, p) in r.sinks_high()}
        solid = planes(snapshots_after(kb, "led_enable_sink", 3))
        self.fn2_b()
        self.assertGreater(self.bat_ticks(), self.BAT_SHOW_TICKS, "still in the dark lead-in after the key")
        self.set_bat_ticks(self.BAT_SHOW_TICKS + 40)
        for i, regs in enumerate(snapshots_after(kb, "indicators_update_step", 30)):
            self.assertEqual(regs.sinks_high(), set(), f"lead-in: a sink is high at stop {i}")
        self.assert_bar(self.shown_bar(), 10, (0, 0, self.BAT_COLOUR), "then the bar")
        self.end_bar()
        self.assertEqual(self.bat_ticks(), 0)
        self.assertEqual(planes(snapshots_after(kb, "led_enable_sink", 3)), solid, "after the bar: the Solid frame again")

    # --- low-battery mode ----------------------------------------------------
    def low_battery_frames(self, k, n=40, low=True):
        """Fn2 + B on battery at LPD level k; after the bar, the sinks and the
        Esc red duties of n LED subframes with a sink on. Still on battery."""
        kb = self.kb
        old = self.force_lpd(k)
        kb.set_cable(False)
        try:
            self.fn2_b()
        finally:
            kb.cmd("set mem rom 0x%x %s" % (kb._a("battery_lpd_below"), " ".join("0x%02x" % b for b in old)))
        self.end_bar()
        sinks, reds = set(), []
        for regs in snapshots_after(kb, "led_enable_sink", n):
            on = regs.sinks_high()
            sinks |= on
            if low and on == {(1, 0)}:
                d = regs.column_duties()
                self.assertEqual({c: v for c, v in d.items() if c and v}, {}, "only Esc is lit")
                reds.append(d[0])
        return sinks, reds

    def test_low_battery_mode(self):
        """A reading at level 6 or lower on battery: the effect goes off and
        Esc pulses red; cable power ends the mode. Nothing is saved."""
        kb = self.kb
        self.set_settings(effect=FX_SOLID)
        was = self.settings(kb)
        try:
            sinks, reds = self.low_battery_frames(6)
            self.assertEqual(sinks, {(1, 0)}, "low battery: only LED row 0, red")
            for _ in range(6):                      # about 1.6 s more: the pulse moves
                repaint(kb)
                reds.append(snapshots_after(kb, "led_enable_sink", 1)[0].column_duties()[0])
            self.assertGreater(len(set(reds)), 3, f"Esc red must pulse: {reds}")
            self.assertTrue(all(8 <= r <= 192 for r in reds), f"pulse range: {reds}")
            self.assertEqual(self.settings(kb), was, "the stored effect is not changed")
        finally:
            kb.set_cable(True)
        repaint(kb)
        lit = set()
        for regs in snapshots_after(kb, "led_enable_sink", 30):
            lit |= regs.sinks_high()
        self.assertEqual(lit, RGB_SINKS, "cable power: the effect is back on every row")

    def test_no_low_battery_above_the_level(self):
        try:
            self.set_settings(effect=FX_SOLID)
            sinks, _ = self.low_battery_frames(7, n=30, low=False)
            self.assertEqual(sinks, RGB_SINKS, "level 7: the effect stays on")
        finally:
            self.kb.set_cable(True)
            repaint(self.kb)

    # --- state dump (Fn2 + D) ----------------------------------------------
    KEY_D = (3, 2)
    DUMP_RE = (r"# smk k530 default\n"
               r"# tr=1 link=ff k1=[0-9a-f]{2} sel=ff cable=1 boost=0\n"
               r"# bat=[0-9a-f]{2} low=0\n"
               r"# layers=00 fx=03 bri=ff spd=04 hue=10 saved=[01]\n"
               r"# sleeps=00 wake=[0-9a-f]{2}\n")

    @staticmethod
    def typed(reports):
        """The text of 6KRO reports: one character per report with a key."""
        chars = {0x2C: " ", 0x2E: "=", 0x28: "\n", 0x27: "0"}
        chars.update({0x04 + i: chr(ord("a") + i) for i in range(26)})
        chars.update({0x1E + i: chr(ord("1") + i) for i in range(9)})
        text = ""
        for r in reports:
            keys = keycodes(r)
            if keys:
                assert len(keys) == 1, f"one key per report: {r}"
                c = chars[keys[0]]
                text += "#" if (c == "3" and r[0] & 0x02) else c
        return text

    def scans(self, n):
        """Run n key scans with no key down."""
        kb, a = self.kb, self.kb._a("user_matrix_scan_post")
        out = kb.batch(["delete", "break 0x%x %d" % (a, n), "commands delete", "run"])[-1]
        self.assertEqual(kb.stopped_at(out), a)

    def run_dump(self, before, rounds=24):
        """Key scans until no new report comes; the reports since `before`."""
        kb, n = self.kb, -1
        for _ in range(rounds):
            self.scans(500)
            new = self.new_reports(before)
            if len(new) == n:
                return new
            n = len(new)
        self.fail("the dump did not end")

    def test_dump_types_the_state(self):
        kb = self.kb
        self.set_settings(effect=FX_SOLID)
        before = len(kb.ep1_reports())
        press(kb, FN2)
        tap_held(kb, self.KEY_D, [FN2])
        self.assertEqual(self.new_reports(before), [], "nothing is typed while Fn2 is down")
        release(kb, FN2)
        new = self.run_dump(before)
        self.assertRegex(self.typed(new), "^" + self.DUMP_RE + "$")
        self.assertFalse(keycodes(new[-1]) or new[-1][0], f"ends with every key up: {new[-1]}")

    def test_dump_stops_on_a_key(self):
        kb = self.kb
        before = len(kb.ep1_reports())
        press(kb, FN2)
        tap_held(kb, self.KEY_D, [FN2])
        release(kb, FN2)
        self.scans(200)
        part = len(self.new_reports(before))
        self.assertGreater(part, 2, "the dump has started")
        press(kb, KEY_A)
        release(kb, KEY_A)
        self.scans(300)
        new = self.new_reports(before)
        text = self.typed(new)
        self.assertLess(len(text), 30, f"the key press stops the dump: {text!r}")
        self.assertEqual([keycodes(r) for r in new[part:] if keycodes(r)], [], "nothing typed after the stop, no A")
        self.assertFalse(keycodes(new[-1]) or new[-1][0], f"ends with every key up: {new[-1]}")


if __name__ == "__main__":
    unittest.main()

#!/usr/bin/env python3
"""Redragon K530 Pro: LED drive, driven through the patched uCsim simulator.

Only what a look at the board cannot protect: the LED current and the flash
writes. Effects, colours and keys are checked on the board.

TestLedWalk checks the LED walk test image (layout `ledwalk`): one LED
position lit at 25 % duty, also with the whole matrix in one colour, the LEDs
blank during the key scan, no flash write, and both ways to the bootloader.

TestRgb checks the RGB matrix of the default image: one of the 15 row/colour
sinks at a time, row X never on, blank during the key scan, the PWM outputs and
the full duty, and the settings save (after the wait, inside the settings sector
only, never at boot).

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
WALK_ROWS, COLOURS = 6, 3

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

ESC, SPACE, ENTER, KEY_2 = (0, 0), (5, 4), (13, 2), (2, 0)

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
    return snapshots_after(kb, "indicators$led_enable_sink", n, before=force)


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

    def test_single_sink_only(self):
        for pos, n in (((0, 0, 0), 20), ((3, 2, 9), 200)):
            self.set_walk(*pos)
            for i, regs in enumerate(snapshots_after(self.kb, "indicators$led_enable_sink", n)):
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
            for regs in snapshots_after(self.kb, "indicators$led_enable_sink", 3):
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

    def test_all_mode_one_sink_at_a_time(self):
        tap(self.kb, KEY_2)
        self.assertEqual(self.walk(self.kb)[1::2], (1, 1), "'2' turns all mode on in green")
        seen = set()
        for i, regs in enumerate(snapshots_after(self.kb, "indicators$led_enable_sink", 200)):
            on = regs.sinks_high()
            self.assertEqual(len(on), 1, f"stop {i}: sinks {on}")
            self.assertEqual({c for _, c in on}, {1}, f"stop {i}: only green sinks may be on, got {on}")
            seen |= on
            if i < 6:
                self.assertEqual(set(regs.column_duties().values()), {0x40},
                                 "all columns at 25 % in all mode")
        self.assertEqual(seen, {(r, 1) for r in range(WALK_ROWS)}, "every LED row must be lit in green")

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
FN2, KEY_9, KEY_F = (12, 4), (9, 0), (4, 2)

LED_COLOR = 3                                   # user_settings_t (src/smk/settings.h) byte offset
HUE_WHITE = 16                                  # led_effect.h LED_SOLID_WHITE
FX_RADIAL, FX_HORIZONTAL, FX_SOLID = 0, 1, 3    # src/smk/led_effect.h
WHITE = (255, 190, 140)                         # indicators.c white_rgb (Solid white)

# The settings sector: smk puts it two 512-byte sectors below the bootloader
# (meson.build: FLASH_CFG_ADDR = flash_size - bootloader_size - 2 * 512), so on
# the SH68F90 (64 KiB, 4 KiB bootloader) it is 0xEC00-0xEDFF: clear of the
# stock reset stub at 0xEFFB-0xEFFF and of the stock bootloader at 0xF000.
FLASH_CFG_ADDR, FLASH_SECTOR = 0xEC00, 0x200
IB_CON1, IB_CON5, XPAGE, IB_OFFSET = 0xF2, 0xF6, 0xF7, 0xFB
SSP_ERASE = 0xE6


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


class TestRgb(unittest.TestCase):
    """The RGB matrix of the default image, on one booted simulator. setUp
    puts the LED settings back to the defaults and releases every key."""

    REQUIRED = ("indicators_update_step", "user_settings")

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
            TestRgb._effect_snaps = snapshots_after(self.kb, "indicators$led_enable_sink", 600)
        return TestRgb._effect_snaps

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

    def test_record_boots_without_write(self):
        """A saved record, and one with a wrong sum: no flash write at the boot,
        nor when the save wait is over. (The loaded values are checked on the
        board.)"""
        kb = self.kb
        payload = [FX_RADIAL, 255, 4, 0] + [0] * 5   # sizeof(user_settings_t) = 9
        for bad_sum in (0, 1):
            with self.subTest(bad_sum=bad_sum):
                rec = [0x5A, 0xA4, len(payload)] + payload + [sum(payload) + bad_sum & 0xFF]
                kb.cmd("set mem rom 0x%x %s" % (FLASH_CFG_ADDR, " ".join("0x%02x" % b for b in rec)))
                self.assertEqual(self.reboot(kb), [], "flash write at boot")
                self.assertEqual(self.save_now(), [], "flash write after the save wait")
        kb.cmd("set mem rom 0x%x 0xff 0xff" % FLASH_CFG_ADDR)   # no record again
        self.assertEqual(self.reboot(kb), [])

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
        for i, regs in enumerate(snapshots_after(self.kb, "indicators$led_enable_sink", 15)):
            (_, plane), = regs.sinks_high()
            self.assertEqual(set(regs.column_duties().values()), {WHITE[plane]}, f"stop {i}")

    def test_early_isp_still_works(self):
        result, sess = power_on([ESC], firmware=DEFAULT)
        try:
            self.assertEqual(result, "isp")
            self.assertEqual(power_on([ENTER], sess=sess)[0], "isp")
            self.assertEqual(power_on([SPACE], sess=sess)[0], "app")
        finally:
            sess.close()

    # --- layer indication --------------------------------------------------
    def toggle_frow(self):
        """Fn2 + F, then the main loop paints."""
        press(self.kb, FN2)
        tap_held(self.kb, KEY_F, [FN2])
        release(self.kb, FN2)
        main_loops(self.kb, 2)

    def test_one_sink_at_a_time_with_layer(self):
        self.toggle_frow()
        try:
            for i, regs in enumerate(snapshots_after_stale_sinks(self.kb, 45)):
                on = regs.sinks_high()
                self.assertEqual(len(on), 1, f"stop {i}: sinks {on}")
                self.assertEqual(on & ROW_X, set(), f"stop {i}: row X on")
        finally:
            self.toggle_frow()


if __name__ == "__main__":
    unittest.main()

#!/usr/bin/env python3
"""Redragon K530 Pro: LED drive, driven through the patched uCsim simulator.

TestLedWalk checks the LED walk test image (layout `ledwalk`): one LED
position lit at 25 % duty, Space/Bsp walk it, Enter types the position, 1/2/3
light the whole matrix in one colour, and the LEDs are blank during the key
scan (redragon plan, Review Focus 5).

Run from the repo root (inside `nix develop`, after building firmware):

    meson compile -C build redragon-k530-pro_ledwalk_smk.hex
    python3 -m unittest discover -s tests -p test_k530_leds.py -v

Override the image with SMK_K530_LEDWALK_FIRMWARE. Walk rows: 0 = the extra
LED row X (stock LED row 0), 1-5 = smk LED rows 0-4. Colours 0/1/2 = R/G/B.
Row/col of keys are smk matrix indices (stock row - 1).
"""

import re
import unittest

from sim import Sim, find_board_firmware
from devices import K530Sim, P5, P7, power_on

LEDWALK = find_board_firmware("redragon-k530-pro", "ledwalk")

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

# Registers dumped at each stop: every SFR, and the XDATA PWM block.
SNAPSHOT = "dump sfr 0x80 0xff;dump xram 0xff80 0xffff"

DPL = 0x82   # SDCC passes a function's first uint8_t argument in DPL


# --- helpers shared with the RGB matrix tests -------------------------------
# uCsim answers a lone command only every 100 ms once it has run for 2 s (see
# UcsimSession.batch). So the helpers let uCsim do the work at each stop with
# breakpoint `commands` that end in `go`, and stop it once, with a hit count.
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


def snapshots(kb, at, stop, stop_hits):
    """Run until the stop_hits-th fetch of `stop`, taking a Regs snapshot at
    every fetch of `at` on the way (uCsim dumps and goes on by itself)."""
    out = kb.batch(["delete", "break 0x%x" % at, "commands " + SNAPSHOT + ";go",
                    "break 0x%x %d" % (stop, stop_hits), "run"])[-1]
    kb.cmd("delete")
    if kb.stopped_at(out) != stop:
        raise AssertionError("stopped at %r, not at 0x%x" % (kb.stopped_at(out), stop))
    # each snapshot starts with the P0 line of its SFR dump
    parts = re.split(r"^(?=0x80 )", out, flags=re.M)[1:]
    return [Regs(p) for p in parts]


def return_site(kb, func):
    """The return address of `func` (a function with a single call site)."""
    out = kb.batch(["delete", "break 0x%x" % kb._a(func), "run"])[-1]
    if kb.stopped_at(out) != kb._a(func):
        raise AssertionError("%s never ran" % func)
    sp = kb.get_sfr(SP)
    lo, hi = kb.get_iram(sp - 1, 2)
    kb.cmd("delete")
    return hi << 8 | lo


def snapshots_after(kb, func, n):
    """Regs at n consecutive returns from `func`. return_site() leaves the
    session at the entry of `func`, a fetch the hit count does not see, so
    the n-th counted entry is the (n+1)-th call and n returns lie before it."""
    snaps = snapshots(kb, return_site(kb, func), kb._a(func), n)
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
    out = kb.batch(["delete"] + idle.split(";") + ["break 0x%x" % lpr, "run"])[-1]
    kb.cmd("delete")
    if kb.stopped_at(out) != lpr:
        raise AssertionError("release of %r never reached layout_process_record" % (key,))


def setUpModule():
    if LEDWALK is None:
        raise unittest.SkipTest("no redragon-k530-pro ledwalk firmware .hex "
                                "(build it: meson compile -C build redragon-k530-pro_ledwalk_smk.hex)")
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

    def test_early_isp_still_works(self):
        result, sess = power_on([ESC], firmware=LEDWALK)
        try:
            self.assertEqual(result, "isp")
            self.assertEqual(sess.firmware, LEDWALK)
        finally:
            sess.close()

    def test_isp_report_jumps(self):
        sim = Sim(firmware=LEDWALK)
        out = sim.trigger_isp_jump()
        self.assertEqual(sim.stopped_at(out), sim.ISP_BOOTLOADER, out)
        self.assertEqual((sim.acc(out), sim.reg_b(out)), (sim.ISP_MAGIC_ACC, sim.ISP_MAGIC_B))


if __name__ == "__main__":
    unittest.main()

#!/usr/bin/env python3
"""Redragon K530 Pro, default image: wired / wireless transport
(k530_wireless.c). The BK3632 never answers, so every check reads
the frames the firmware sends (k530_link_tx_byte arguments, as
test_k530_host_leds does):

- transport decision: USB while the cable is in (P7.5) and the host sends
  SOFs, else cmd 0x01 [0, link] for the K1 position (two equal reads);
- key frames (cmd 0x02): the first five keys in bytes 1-5, any further key in
  the bitmap (bytes 7-20), byte 6 always 0, at most one frame per slot (8
  scans), then the release resend (phantom with 0x01 in k5, then empty);
- consumer frames (cmd 0x05) [0, 0, 0, 0, 0, 1, lo, hi, 0, 0];
- Fn2 + Esc: 12 pairing frames cmd 0x01 [1, link], 36 slots apart.

The simulator has no SOF: K530Sim.set_usb_sof() replaces usb_take_sof().

Run from the repo root (inside `nix develop`, after building firmware):

    meson compile -C build redragon-k530-pro_default_smk.hex
    python3 -m unittest discover -s tests -p test_k530_wireless.py

Override the image with SMK_K530_FIRMWARE.
"""

import unittest

from sim import Sim, find_board_firmware
from devices import K530Sim
from test_k530_host_leds import USB_MODE, LEDS_OFF, FORBIDDEN

FIRMWARE = find_board_firmware("redragon-k530-pro")

DPL, DPH, SP = 0x82, 0x83, 0x81

# Matrix positions (layouts/default/layout.c): (column, smk row)
ESC, FN2 = (0, 0), (12, 4)
KEY_1, KEY_2, KEY_3 = (1, 3), (2, 3), (3, 3)   # Z/X/C; Fn2: 2.4G, BT1, BT2
Q, W, E, R, T, Y, U = (1, 1), (2, 1), (3, 1), (4, 1), (5, 1), (6, 1), (7, 1)
KC = {Q: 0x14, W: 0x1A, E: 0x08, R: 0x15, T: 0x17, Y: 0x1C, U: 0x18}
LSFT = (0, 3)
KC_APP = 0x65

SLOT_SCANS = 8
SLOT_SCANS_BT = 11  # Bluetooth: the BK3632 drops frames that come closer
POLL_SLOTS = 36
# Scans to wait for the first pairing frame after the Esc press: up to one slot,
# plus 9 (6 scans of debounce, a main loop pass that can last 2 scans, and the
# scan that sends the frame). With the longer slot it holds on every link.
PAIR_WAIT_SCANS = SLOT_SCANS_BT + 9

KB = None


def setUpModule():
    global KB
    if FIRMWARE is None:
        raise unittest.SkipTest("no redragon-k530-pro default firmware .hex "
                                "(build it: meson compile -C build redragon-k530-pro_default_smk.hex)")
    reason = Sim(firmware=FIRMWARE).available()
    if reason:
        raise unittest.SkipTest(reason)
    KB = K530Sim(firmware=FIRMWARE)


def tearDownModule():
    if KB is not None:
        KB.close()


def chk(frame):
    return (0x55 - sum(frame)) & 0xFF


def frame(cmd, payload):
    f = [0xAA, len(payload) + 1, cmd] + list(payload)
    return f + [chk(f)]


def link(pairing, ln):
    return frame(0x01, [pairing, ln])


def keys(mods=0, slots=(), bitmap=()):
    p = [mods] + (list(slots) + [0] * 5)[:5] + [0] + [0] * 14 + [0] * 7
    for u in bitmap:
        p[7 + (u >> 3)] |= 1 << (u & 7)
    return frame(0x02, p)


EMPTY = keys()
PHANTOM = keys(slots=(0, 0, 0, 0, 0x01))


def consumer(usage):
    return frame(0x05, [0, 0, 0, 0, 0, 1, usage & 0xFF, usage >> 8, 0, 0] if usage else [0] * 10)


def xram(name):
    return KB.get_xram(KB._a(name))[0]


def set_xram(name, v):
    KB.cmd("set mem xram 0x%x 0x%02x" % (KB._a(name), v))


def run_scans(kb, scans, stop=None, forbid=()):
    """run_scans_once in pieces: uCsim keeps a breakpoint hit count in 8 bits."""
    frames = []
    kb.last_stop = None
    while scans > 0 and kb.last_stop is None:
        n = min(scans, 200)
        frames += run_scans_once(kb, n, stop, forbid)
        scans -= n
    return frames


def run_scans_once(kb, scans, stop=None, forbid=()):
    """Run `scans` (at most 255) key scans with the keys in kb.matrix.pressed held (the
    staging of K530Sim.drive) and return the frames sent, as
    (scan count at k530_link_send, bytes). Fails on any FORBIDDEN function or one
    named in `forbid`. `stop`: an address that ends the run early
    (kb.last_stop is then set to it, else None)."""
    send, tx = kb._a("k530_link$k530_link_send"), kb._a("k530_link$k530_link_tx_byte")
    bad = {kb.sym[n]: n for n in FORBIDDEN + tuple(forbid) if n in kb.sym}
    kb.last_stop = None
    count = kb._a("k530_scan_count")
    idle7, idle5 = kb.matrix.levels(None)
    e7, e5 = "%d" % idle7, "%d" % idle5
    for col in sorted({c for c, _ in kb.matrix.pressed}):
        p7, p5 = kb.matrix.levels(col)
        e7 += "-(sfr[0x%x]==%d)*%d" % (DPL, col, idle7 - p7)
        e5 += "-(sfr[0x%x]==%d)*%d" % (DPL, col, idle5 - p5)
    stage = lambda v7, v5: '"(xram[0x%x]=%s)*0+(xram[0x%x]=%s)*0"' % (
        kb.PIN_STAGE[0xF8], v7, kb.PIN_STAGE[0x88], v5)
    post = kb._a("user_matrix_scan_post")
    out = kb.batch(["delete",
                    "set mem xram 0x%x 0x%02x" % (kb.PIN_STAGE[0xF8], idle7),
                    "set mem xram 0x%x 0x%02x" % (kb.PIN_STAGE[0x88], idle5),
                    "break 0x%x 1 if %s" % (kb._a("user_matrix_col_select"), stage(e7, e5)),
                    "break 0x%x 1 if %s" % (kb._a("user_matrix_col_deselect"), stage(idle7, idle5)),
                    "break 0x%x" % send, "break 0x%x" % tx]
                   + ["break 0x%x" % a for a in bad]
                   + (["break 0x%x" % stop] if stop is not None else [])
                   + ["break 0x%x %d" % (post, scans), "run"])[-1]
    frames = []
    try:
        while True:
            pc = kb.stopped_at(out)
            if pc == post:
                break
            if stop is not None and pc == stop:
                kb.last_stop = pc
                break
            if pc in bad:
                raise AssertionError("%s() ran" % bad[pc])
            if pc == send:
                frames.append((kb.get_xram(count)[0], []))
            elif pc == tx:
                assert frames, "k530_link_tx_byte() outside k530_link_send()"
                frames[-1][1].append(kb.get_sfr(DPL))
            else:
                raise AssertionError("stopped at %r" % (pc,))
            out = kb.cmd("run")
    finally:
        kb.cmd("delete")
    return frames


def sent(frames):
    return [b for _, b in frames]


def call(kb, name, arg16):
    """Cold-call `name(uint16_t arg16)` from the main loop stop and come back
    there (return frame onto a NOP sled at 0x9000)."""
    sp = kb.get_sfr(SP)
    kb.cmd("set mem rom 0x9000 " + " ".join(["0x00"] * 4))
    kb.cmd("set mem iram 0x%x 0x00 0x90" % (sp + 1))
    kb.set_sfr(SP, sp + 2)
    kb.set_sfr(DPL, arg16 & 0xFF)
    kb.set_sfr(DPH, arg16 >> 8)
    out = kb.batch(["delete", "pc 0x%x" % kb._a(name), "break 0x9000", "run"])[-1]
    assert kb.stopped_at(out) == 0x9000, out
    kb.cmd("delete")
    kb.set_sfr(SP, sp)
    kb.cmd("pc 0x%x" % kb._a("kb_update_switches"))


class Base(unittest.TestCase):
    sof, cable, k1 = True, True, (1, 1)

    def setUp(self):
        KB.matrix.clear()
        KB.set_usb_sof(self.sof)
        KB.set_cable(self.cable)
        KB.set_k1(*self.k1)
        KB.boot()       # stops at the first kb_update_switches (before the first poll)
        KB.set_k1(*self.k1)   # the reset set P1 back to 0xFF

    def tearDown(self):
        KB.matrix.clear()
        KB.set_usb_sof(True)
        KB.set_cable(True)
        KB.set_k1(1, 1)

    def first_frames(self):
        return sent(run_scans(KB, 1))

    def poll_now(self):
        """Make the next slot run the transport poll."""
        set_xram("k530_wireless$wl_poll_left", 1)

    def press(self, *ks, scans=12):
        for k in ks:
            KB.matrix.press(*k)
        return run_scans(KB, scans)

    def release(self, *ks, scans=12):
        for k in ks:
            KB.matrix.release(*k)
        return run_scans(KB, scans)

    def select(self, key):
        """Fn2 + key, both released again; the frames of the press."""
        self.press(FN2, scans=12)
        f = self.press(key, scans=2 * SLOT_SCANS_BT + 4)
        f += self.release(key, FN2, scans=40)
        return sent(f)


class TestTransportUsb(Base):
    def test_boot_usb(self):
        """Cable and SOF: USB mode, then the host LEDs; nothing else."""
        self.assertEqual(self.first_frames(), [USB_MODE, LEDS_OFF])
        self.assertEqual(xram("wl_transport"), 1)
        self.poll_now()
        self.assertEqual(sent(run_scans(KB, 2 * SLOT_SCANS)), [], "resent without a change")

    def test_usb_keys_no_rf(self):
        """USB transport: a key goes to EP1, no key frame to the BK3632."""
        self.first_frames()
        KB.mark_usb_configured()
        before = len(KB.ep1_reports())
        frames = self.press(Q, scans=40)
        frames += self.release(Q, scans=40)
        self.assertEqual(sent(frames), [])
        typed = [r[2] for r in KB.ep1_reports()[before:]]
        self.assertEqual(typed, [KC[Q], 0])

    def test_pair_key_in_usb_does_nothing(self):
        self.first_frames()
        KB.mark_usb_configured()
        before = len(KB.ep1_reports())
        frames = self.press(FN2, scans=12) + self.press(ESC, scans=12)
        frames += self.release(ESC, FN2, scans=40)
        self.assertEqual(sent(frames), [])
        self.assertEqual(xram("k530_wireless$wl_pair_left"), 0)
        # Esc is eaten by Fn2 (no Esc); Fn2 itself sends nothing
        self.assertEqual([r for r in KB.ep1_reports()[before:] if any(r)], [])

    def test_usb_to_wireless_and_back(self):
        self.first_frames()
        KB.set_usb_sof(False)
        self.poll_now()
        self.assertEqual(sent(run_scans(KB, SLOT_SCANS + 1)), [link(0, 0)])
        self.assertEqual(xram("wl_transport"), 2)
        KB.set_usb_sof(True)
        self.poll_now()
        self.assertEqual(sent(run_scans(KB, SLOT_SCANS + 1)), [USB_MODE, LEDS_OFF])
        # leaving USB again always resends the link
        KB.set_usb_sof(False)
        self.poll_now()
        self.assertEqual(sent(run_scans(KB, SLOT_SCANS + 1)), [link(0, 0)])

    def test_cable_out_is_wireless(self):
        """SOF flag set but no cable power: wireless."""
        self.first_frames()
        KB.set_cable(False)
        self.poll_now()
        self.assertEqual(sent(run_scans(KB, SLOT_SCANS + 1)), [link(0, 0)])


class TestTransportWireless(Base):
    sof = False

    def test_boot_24g(self):
        self.assertEqual(self.first_frames(), [link(0, 0)])
        self.assertEqual(xram("wl_transport"), 2)
        self.poll_now()
        self.assertEqual(sent(run_scans(KB, 2 * SLOT_SCANS)), [], "resent without a change")

    def test_k1_change_needs_two_reads(self):
        self.first_frames()
        KB.set_k1(1, 0)     # BT1
        self.poll_now()
        self.assertEqual(sent(run_scans(KB, SLOT_SCANS + 1)), [], "accepted after one read")
        self.poll_now()
        self.assertEqual(sent(run_scans(KB, SLOT_SCANS + 1)), [link(0, 1)])
        KB.set_k1(0, 0)     # between positions: keep BT1
        for _ in range(2):
            self.poll_now()
            self.assertEqual(sent(run_scans(KB, SLOT_SCANS + 1)), [])
        KB.set_k1(0, 1)     # BT2
        for expect in ([], [link(0, 2)]):
            self.poll_now()
            self.assertEqual(sent(run_scans(KB, SLOT_SCANS + 1)), expect)

    def test_no_usb_mode_or_leds_in_wireless(self):
        """No cmd 0x06 and no cmd 0x07 in wireless, even with a host LED change."""
        self.first_frames()
        KB.cmd("set mem xram 0x%x 0x02" % KB._a("keyboard_state"))   # led_state = Caps
        self.assertEqual(sent(run_scans(KB, 3 * SLOT_SCANS)), [])


class TestTransportBoot(Base):
    sof = False

    def test_boot_bt1(self):
        KB.set_k1(1, 0)
        KB.boot()
        KB.set_k1(1, 0)
        self.assertEqual(self.first_frames(), [link(0, 1)])

    def test_boot_bt2(self):
        KB.set_k1(0, 1)
        KB.boot()
        KB.set_k1(0, 1)
        self.assertEqual(self.first_frames(), [link(0, 2)])

    def test_boot_between_positions(self):
        """K1 (0, 0) at boot: no link frame (the module keeps its own)."""
        KB.set_k1(0, 0)
        KB.boot()
        KB.set_k1(0, 0)
        self.assertEqual(self.first_frames(), [])
        self.assertEqual(xram("wl_transport"), 2)


class TestKeyFrames(Base):
    sof = False

    def setUp(self):
        super().setUp()
        self.first_frames()          # link frame

    def test_press_release_resend(self):
        f = self.press(Q, scans=20)
        self.assertEqual(sent(f), [keys(slots=[KC[Q]])])
        f = self.release(Q, scans=6 * SLOT_SCANS)
        self.assertEqual(sent(f), [EMPTY, PHANTOM, EMPTY])
        t = [c for c, _ in f]
        gaps = [(b - a) & 0xFF for a, b in zip(t, t[1:])]
        # phantom 3 slots after the release frame, empty one slot later
        self.assertEqual(gaps, [3 * SLOT_SCANS, SLOT_SCANS])
        self.assertEqual(sent(run_scans(KB, 6 * SLOT_SCANS)), [], "more release frames")

    def test_no_resend_while_held(self):
        self.press(LSFT, scans=20)
        self.assertEqual(sent(run_scans(KB, 6 * SLOT_SCANS)), [])

    def test_modifier(self):
        f = self.press(LSFT, Q, scans=6 + 3 * SLOT_SCANS)
        self.assertEqual(sent(f)[-1], keys(mods=0x02, slots=[KC[Q]]))

    def press_each(self, ks):
        out = []
        for k in ks:
            out += sent(self.press(k, scans=2 * SLOT_SCANS))
        return out

    def test_slots_then_bitmap_6kro(self):
        f = self.press_each([Q, W, E, R, T, Y])
        self.assertEqual(f[-1], keys(slots=[KC[k] for k in (Q, W, E, R, T)], bitmap=[KC[Y]]))
        for b in f:
            self.assertEqual(b[3 + 6], 0, "byte 6 not 0")

    def test_slots_then_bitmap_nkro(self):
        """Report protocol (NKRO bitmap): seven keys, five slots + two bits."""
        KB.cmd("set mem xram 0x%x 0x01" % KB._a("interface0_protocol"))
        f = self.press_each([Q, W, E, R, T, Y, U])
        self.assertEqual(f[-1], keys(slots=[KC[k] for k in (Q, W, E, R, T)], bitmap=[KC[Y], KC[U]]))

    def test_key_keeps_its_place(self):
        """A key in the bitmap stays there when a slot frees up; a new key
        takes the free slot."""
        KB.cmd("set mem xram 0x%x 0x01" % KB._a("interface0_protocol"))
        self.press_each([Q, W, E, R, T, Y])
        f = sent(self.release(W, scans=2 * SLOT_SCANS))
        self.assertEqual(f, [keys(slots=[KC[k] for k in (Q, E, R, T)], bitmap=[KC[Y]])])
        f = sent(self.press(U, scans=2 * SLOT_SCANS))
        self.assertEqual(f, [keys(slots=[KC[k] for k in (Q, E, R, T, U)], bitmap=[KC[Y]])])

    def test_tap_in_one_pass_both_frames(self):
        """A key press and its release in one main loop pass (two keyboard
        reports, as the Fn2 Menu tap sends); both go out, one slot apart."""
        # keyboard_report.keys[0] (report.h; add_key() is inline, so a
        # release image has no symbol for it)
        slot0 = KB._a("keyboard_report") + 2
        KB.cmd("set mem xram 0x%x 0x%02x" % (slot0, KC_APP))
        call(KB, "send_keyboard_report", 0)
        KB.cmd("set mem xram 0x%x 0x00" % slot0)
        call(KB, "send_keyboard_report", 0)
        f = run_scans(KB, 3 * SLOT_SCANS)
        self.assertEqual(sent(f)[:2], [keys(slots=[KC_APP]), EMPTY])
        self.assertEqual((f[1][0] - f[0][0]) & 0xFF, SLOT_SCANS)

    def test_fn2_tap_sends_menu(self):
        """Fn2 tapped alone: Menu and its release, one slot apart."""
        self.assertEqual(sent(self.press(FN2, scans=20)), [], "the Fn2 press sends nothing")
        f = self.release(FN2, scans=3 * SLOT_SCANS)
        self.assertEqual(sent(f)[:2], [keys(slots=[KC_APP]), EMPTY])
        self.assertEqual((f[1][0] - f[0][0]) & 0xFF, SLOT_SCANS)

    def test_fn2_long_hold_sends_nothing(self):
        """Fn2 held past the tap term (200 ms = 230 scans): no Menu, also
        after the 8-bit scan count has wrapped."""
        for scans in (240, 300):
            self.press(FN2, scans=scans)
            f = self.release(FN2, scans=3 * SLOT_SCANS)
            self.assertEqual(sent(f), [], "hold of %d scans" % scans)

    def test_fn2_with_a_key_sends_no_menu(self):
        self.press(FN2, scans=20)
        self.press(Q, scans=20)        # KC_NO on _FN2
        self.release(Q, scans=20)
        f = self.release(FN2, scans=3 * SLOT_SCANS)
        self.assertEqual(sent(f), [])

    def test_rate_limit(self):
        """Frames at least one slot apart, whatever comes in between."""
        f = []
        for k in (Q, W, E):
            KB.matrix.press(*k)
            f += run_scans(KB, 7)
        f += self.release(Q, W, E, scans=10 * SLOT_SCANS)
        t = [c for c, _ in f]
        self.assertTrue(len(t) >= 4, sent(f))
        for a, b in zip(t, t[1:]):
            self.assertGreaterEqual((b - a) & 0xFF, SLOT_SCANS)
        self.assertEqual(sent(f)[-3:], [EMPTY, PHANTOM, EMPTY])

    def test_consumer_press_and_release(self):
        """A consumer press and its release queued in one pass both go out."""
        call(KB, "host_consumer_send", 0x00E9)
        call(KB, "host_consumer_send", 0x0000)
        f = run_scans(KB, 3 * SLOT_SCANS)
        self.assertEqual(sent(f), [consumer(0x00E9), consumer(0)])
        self.assertEqual((f[1][0] - f[0][0]) & 0xFF, SLOT_SCANS)


class TestPairing(Base):
    sof, k1 = False, (0, 1)

    def test_fn2_esc_pairs_active_link(self):
        self.assertEqual(self.first_frames(), [link(0, 2)])
        f = self.press(FN2, scans=12) + self.press(ESC, scans=PAIR_WAIT_SCANS)
        self.assertEqual(sent(f), [link(1, 2)])
        self.assertEqual(xram("k530_wireless$wl_pair_left"), 11)
        self.assertGreaterEqual(xram("k530_wireless$wl_pair_wait"), POLL_SLOTS - 3)
        f = self.release(ESC, FN2, scans=40)
        self.assertEqual(sent(f), [], "Esc sent")
        got = 1
        for _ in range(20):
            set_xram("k530_wireless$wl_pair_wait", 0)           # fast-forward the 250 ms wait
            set_xram("k530_wireless$wl_poll_left", POLL_SLOTS)  # and keep the poll away
            got += len([b for b in sent(run_scans(KB, SLOT_SCANS + 1)) if b == link(1, 2)])
        self.assertEqual(got, 12)
        self.assertEqual(xram("k530_wireless$wl_pair_left"), 0)

    def test_pairing_spacing(self):
        """The second pairing frame comes POLL_SLOTS slots after the first."""
        self.first_frames()
        self.press(FN2, scans=12)
        f = self.press(ESC, scans=PAIR_WAIT_SCANS)
        self.assertEqual(sent(f), [link(1, 2)])
        set_xram("k530_wireless$wl_poll_left", 200)
        steps = []
        for i in range(POLL_SLOTS + 4):
            if [b for b in sent(run_scans(KB, SLOT_SCANS_BT)) if b[2] == 0x01]:  # BT2: longer slots
                steps.append(i)
        # the first frame came at most one slot before this loop: the next one 36 slots
        # (~250 ms) after it
        self.assertEqual(len(steps), 1, steps)
        self.assertIn(steps[0], (POLL_SLOTS - 2, POLL_SLOTS - 1, POLL_SLOTS))


    def test_bluetooth_frames_are_a_long_slot_apart(self):
        """On a Bluetooth link two queued key frames go out SLOT_SCANS_BT scans
        apart (the module drops a frame that comes sooner); 2.4G keeps
        SLOT_SCANS (TestKeyFrames.test_tap_in_one_pass_both_frames)."""
        self.assertEqual(self.first_frames(), [link(0, 2)])
        slot0 = KB._a("keyboard_report") + 2
        KB.cmd("set mem xram 0x%x 0x%02x" % (slot0, KC_APP))
        call(KB, "send_keyboard_report", 0)
        KB.cmd("set mem xram 0x%x 0x00" % slot0)
        call(KB, "send_keyboard_report", 0)
        f = run_scans(KB, 3 * SLOT_SCANS_BT)
        self.assertEqual(sent(f)[:2], [keys(slots=[KC_APP]), EMPTY])
        self.assertEqual((f[1][0] - f[0][0]) & 0xFF, SLOT_SCANS_BT)


class TestLinkKeys(Base):
    """Fn2 + Z/X/C select 2.4G/BT1/BT2 (RAM only) until K1 moves."""
    sof = False

    def test_fn2_2_selects_bt1(self):
        self.assertEqual(self.first_frames(), [link(0, 0)])
        self.assertEqual(self.select(KEY_2), [link(0, 1)])
        self.assertEqual(xram("wl_sel_link"), 1)
        self.poll_now()
        self.assertEqual(sent(run_scans(KB, SLOT_SCANS_BT + 1)), [], "K1 (2.4G, not moved) took over")

    def test_active_link_key_sends_nothing(self):
        self.first_frames()
        self.assertEqual(self.select(KEY_1), [])
        self.assertEqual(xram("wl_sel_link"), 0xFF)

    def test_k1_move_takes_over(self):
        self.first_frames()
        self.assertEqual(self.select(KEY_3), [link(0, 2)])
        KB.set_k1(0, 0)     # between positions: the choice stays
        for _ in range(2):
            self.poll_now()
            self.assertEqual(sent(run_scans(KB, SLOT_SCANS_BT + 1)), [])
        self.assertEqual(xram("wl_sel_link"), 2)
        KB.set_k1(1, 0)     # BT1
        for expect in ([], [link(0, 1)]):
            self.poll_now()
            self.assertEqual(sent(run_scans(KB, SLOT_SCANS_BT + 1)), expect)
        self.assertEqual(xram("wl_sel_link"), 0xFF)

    def test_k1_back_to_its_old_position_takes_over(self):
        """K1 2.4G, choice BT2, K1 to BT1 and back to 2.4G: 2.4G."""
        self.first_frames()
        self.assertEqual(self.select(KEY_3), [link(0, 2)])
        got = []
        for pos in ((1, 0), (1, 0), (1, 1), (1, 1)):
            KB.set_k1(*pos)
            self.poll_now()
            got += sent(run_scans(KB, SLOT_SCANS_BT + 1))
        self.assertEqual(got, [link(0, 1), link(0, 0)])

    def test_select_stops_pairing(self):
        self.first_frames()
        self.press(FN2, scans=12)
        self.assertEqual(sent(self.press(ESC, scans=PAIR_WAIT_SCANS)), [link(1, 0)])
        self.release(ESC, scans=12)
        f = self.press(KEY_2, scans=2 * SLOT_SCANS_BT + 4)
        self.release(KEY_2, FN2, scans=12)
        self.assertEqual(sent(f), [link(0, 1)])
        self.assertEqual(xram("k530_wireless$wl_pair_left"), 0)


class TestLinkKeysUsb(Base):
    sof = True

    def test_select_in_usb_applies_on_unplug(self):
        """In USB the choice is kept and nothing goes out; leaving USB sends it."""
        self.assertEqual(self.first_frames(), [USB_MODE, LEDS_OFF])
        KB.mark_usb_configured()
        before = len(KB.ep1_reports())
        self.assertEqual(self.select(KEY_3), [])
        self.assertEqual([r for r in KB.ep1_reports()[before:] if any(r)], [], "a key went to USB")
        self.assertEqual(xram("wl_sel_link"), 2)
        KB.set_usb_sof(False)
        self.poll_now()
        self.assertEqual(sent(run_scans(KB, SLOT_SCANS + 1)), [link(0, 2)])


class TestImageMap(unittest.TestCase):
    def test_no_nuphy_link_code(self):
        """The NuPhy link (status reads, ACK waits, wake/resync) is not in the image
        (rf_controller.c and sleep.c build it only with RF_ENABLED)."""
        for name in ("rf_wake", "rf_wake_nudge", "rf_update_keyboard_state"):
            self.assertNotIn(name, KB.sym, "%s in the .map" % name)


if __name__ == "__main__":
    unittest.main()

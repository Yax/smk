#!/usr/bin/env python3
"""Sleep core tests (power.c, extint.c, usb.c, tick.c, sleep.c), driven
through the patched uCsim on the NuPhy Air60 `default` image.

Run from tests/ (inside `nix develop`, after building firmware):

    python3 -m unittest -v test_sleep_core

USB sleep: the Air60 CONN_MODE switch idles at USB; the device is marked
configured and a SUSPIF reaches the USB vector, so the main loop's
sleep_task() enters POWERDOWN_KEEP_USB_ALIVE. RF sleep: CONN_MODE low and
sleep_requested set by hand (POWERDOWN_RELEASE_USB).

Simulator limits (tools/ucsim/sh68f90.cc), worked around here, not patched:
- uCsim's 8051 core enters power-down on PCON.PD and leaves it only by reset.
  A breakpoint on the PCON.PD write reads the entry state; the test then
  steps over that write and raises the wake source (EXF1 for INT4, a USBIF1
  flag for USB), so its interrupt runs where the real wake runs it.
- The USB vector is requested only by USBIF1.SETUPIF (and the EP0 flags), so
  each SUSPIF / RESMIF goes in with SETUPIF and a harmless GET_STATUS(device)
  setup packet; usb_irq_dispatch() handles the bus flag and the setup in the
  same interrupt.
- Bit variables (usb_suspended, usb_remote_wakeup) have no address in the .map:
  remote wakeup is set by real SET/CLEAR_FEATURE transfers, and usb_suspended
  is checked by its effect (sleep_task() does not enter again).
"""

import re
import unittest

from sim import Sim
from devices import Air60Sim, P0

# SFR addresses (src/sino51lib/sh68f90/sh68f90.h)
IEN0, IEN1, CLKCON = 0xA8, 0xA9, 0xB2
EXF0, EXF1, IENC = 0xB6, 0xE8, 0xBA
USBCON, USBIF1, USBADDR = 0x91, 0x92, 0x96
P0CR = 0xE1
PCON, PD = 0x87, 0x02

ET2, EX4 = 0x01, 0x02          # IEN0 bits
EUSB, EPWM3 = 0x01, 0x10       # IEN1 bits
HFON = 0x08                    # CLKCON bit
GOSUSP, WKUP = 0x01, 0x02      # USBCON bits
USBRSTIF, SUSPIF, RESMIF, SETUPIF, PUPIF = 0x01, 0x02, 0x04, 0x10, 0x80
# src/smk/usb.c: the bus counts as suspended after this many SUSPIFs in a row
USB_SUSPEND_SLEEP_IRQS = 202
SOFIF = 0x08

POWER_WAKE_INT4, POWER_WAKE_USB_RESUME = 0x01, 0x02

SETUP_BUF = 0x1100
GET_STATUS_DEVICE = [0x80, 0x00, 0x00, 0x00, 0x00, 0x00, 0x02, 0x00]
SET_FEATURE_REMOTE_WAKEUP = [0x00, 0x03, 0x01, 0x00, 0x00, 0x00, 0x00, 0x00]
CLEAR_FEATURE_REMOTE_WAKEUP = [0x00, 0x01, 0x01, 0x00, 0x00, 0x00, 0x00, 0x00]


def setUpModule():
    reason = Sim().available()
    if reason:
        raise unittest.SkipTest(reason)


class SleepSim(Air60Sim):
    def static(self, module, name):
        """Address of a module-static symbol (code or xdata)."""
        try:
            return self._xdata_static(module, name)
        except KeyError:
            raise AssertionError("firmware has no static %s$%s" % (module, name))

    def sym_(self, name):
        if name not in self.sym:
            raise AssertionError("firmware has no %s" % name)
        return self.sym[name]

    @property
    def halt(self):
        """The `orl PCON,#PD` instruction in halt_until_wake (after the SUSLO
        key write). uCsim's 8051 core leaves power-down only by reset, so the
        tests stop here, read the entry state, and step over it (wake())."""
        if getattr(self, "_halt", None) is None:
            start = self.static("power", "halt_until_wake")
            out = self.cmd("dump rom 0x%x 0x%x" % (start, start + 15))
            code = []
            for line in out.splitlines():
                m = re.match(r"\s*0x[0-9a-fA-F]+\s+((?:[0-9a-fA-F]{2} )+)", line)
                if m:
                    code += [int(x, 16) for x in m.group(1).split()]
            for i in range(len(code) - 2):
                if code[i:i + 3] == [0x43, PCON, PD]:
                    self._halt = start + i
                    break
            else:
                raise AssertionError("no `orl PCON,#PD` in halt_until_wake: %s" % code)
        return self._halt

    def wake(self, sfr=None, value=None):
        """At the halt: step over the PCON.PD write (the CPU is now "woken"),
        then raise the wake source; its interrupt runs on the next run, in the
        nops after PD, where the real wake runs it."""
        self.cmd("pc 0x%x" % (self.halt + 3))
        if sfr is not None:
            self.set_sfr(sfr, value)

    def run_to(self, *addrs, before=()):
        out = self.batch(["delete"] + list(before) + ["break 0x%x" % a for a in addrs] + ["run"])[-1]
        self.cmd("delete")
        pc = self.stopped_at(out)
        if pc not in addrs:
            raise AssertionError("stopped at %r, expected one of %s"
                                 % (pc, ", ".join("0x%x" % a for a in addrs)))
        return pc

    def loops(self, n=1):
        """Run n main loops (stop at kb_update_switches)."""
        a = self._a("kb_update_switches")
        out = self.batch(["delete", "break 0x%x %d" % (a, n), "commands delete", "run"])[-1]
        if self.stopped_at(out) != a:
            raise AssertionError("main loop did not come round (stopped at %r)" % (self.stopped_at(out),))

    def usb_irq(self, flags, setup=GET_STATUS_DEVICE, prime=True):
        """Raise USBIF1 `flags` together with SETUPIF (the only flag the model
        vectors on) and a setup packet; the interrupt runs on the next run.
        With SUSPIF and `prime`, the SUSPIF run is preset so this SUSPIF is
        the one that marks the bus suspended (one interrupt instead of 202)."""
        if (flags & SUSPIF) and prime:
            self.set_suspend_run(USB_SUSPEND_SLEEP_IRQS - 1)
        self.cmd("set mem xram 0x%x %s" % (SETUP_BUF, " ".join("0x%02x" % b for b in setup)))
        self.set_sfr(USBIF1, (self.get_sfr(USBIF1) or 0) | flags | SETUPIF)

    def set_suspend_run(self, n):
        self.cmd("set mem xram 0x%x 0x%02x" % (self.static("usb", "usb_suspend_run"), n))

    def suspend_run(self):
        return self.get_xram(self.static("usb", "usb_suspend_run"))[0]

    def control(self, setup):
        self.usb_irq(0, setup)
        self.loops(2)

    def bit_sfr(self, addr, mask, on):
        v = self.get_sfr(addr)
        self.set_sfr(addr, (v | mask) if on else (v & ~mask & 0xFF))

    def usb_sleep_to_halt(self):
        """From the main loop: SUSPIF while configured, run to the halt."""
        self.usb_irq(SUSPIF)
        self.run_to(self.halt)

    def rf_sleep_to_halt(self):
        """From the main loop of an RF boot: request the sleep, run to the halt."""
        self.cmd("set mem xram 0x%x 0x00" % self.static("sleep", "activity_seen"))
        self.cmd("set mem xram 0x%x 0x01" % self.static("sleep", "sleep_requested"))
        self.run_to(self.halt)

    def int4_wake(self):
        """At the halt: a key pulls a row low (EXF1); run to user_sleep_wake."""
        # uCsim requests an interrupt only when all bits of the source mask
        # are set, and the model's INT4 mask is the whole EXF1 byte.
        self.wake(EXF1, 0xFF)
        self.run_to(self.sym_("user_sleep_wake"))

    def rom(self, start, n):
        out = self.cmd("dump rom 0x%x 0x%x" % (start, start + n - 1))
        code = []
        for line in out.splitlines():
            m = re.match(r"\s*0x[0-9a-fA-F]+\s+((?:[0-9a-fA-F]{2} )+)", line)
            if m:
                code += [int(x, 16) for x in m.group(1).split()]
        return code[:n]

    def int4_reti(self):
        """Where key_during_entry(held=True) re-raises EXF1 after each INT4: the
        instruction right after the handler's `lcall extint_wake_clear`. (The
        handler may end in RETI or in an ljmp to SDCC's shared interrupt exit,
        depending on the layout.) The flag is set again before the RETI, as a
        row held low would."""
        start, clear = self.sym_("int4_interrupt_handler"), self.sym_("extint_wake_clear")
        code = self.rom(start, 64)
        call = [0x12, clear >> 8, clear & 0xFF]
        for i in range(len(code) - 2):
            if code[i:i + 3] == call:
                return start + i + 3
        raise AssertionError("no lcall extint_wake_clear in int4_interrupt_handler: %s" % code)

    def key_during_entry(self, held=False):
        """Stopped at clock_tree_stop (INT4 already armed by the board): a key
        edge arrives. held=True: the row stays low, so a level trigger
        requests INT4 again after every RETI (a never-true condition on the
        RETI re-raises EXF1). Runs to user_sleep_wake or the halt and returns
        (stop address, simulated ticks)."""
        self.set_sfr(EXF1, 0xFF)
        before = ["break 0x%x 1 if \"(sfr[0x%x]=0xff)*0\"" % (self.int4_reti(), EXF1)] if held else []
        out = self.batch(["delete"] + before + ["break 0x%x" % self.halt,
                                                "break 0x%x" % self.sym_("user_sleep_wake"), "run"])[-1]
        self.cmd("delete")
        ticks = [int(t) for t in re.findall(r"Simulated (\d+) ticks", out)]
        return self.stopped_at(out), (ticks[-1] if ticks else None)

    def clear_wkup(self):
        self.bit_sfr(USBCON, WKUP, False)


class SleepCase(unittest.TestCase):
    usb = True

    def setUp(self):
        self.kb = SleepSim()
        self.kb.boot(usb=self.usb)
        if self.usb:
            self.kb.mark_usb_configured()

    def tearDown(self):
        self.kb.close()


class TestUsbSleep(SleepCase):
    def test_extint_default_unchanged(self):
        kb = self.kb
        kb.usb_sleep_to_halt()
        self.assertEqual(kb.get_sfr(IENC), 0xF3)
        self.assertEqual(kb.get_sfr(EXF0), 0x40)
        self.assertTrue(kb.get_sfr(IEN0) & EX4, "EX4 armed at the halt")

    def _key_wake_wkup(self):
        kb = self.kb
        kb.usb_sleep_to_halt()
        kb.clear_wkup()
        kb.int4_wake()
        wkup = bool(kb.get_sfr(USBCON) & WKUP)
        kb.loops(1)
        return wkup

    def test_wkup_needs_remote_wakeup(self):
        kb = self.kb
        self.assertFalse(self._key_wake_wkup(), "WKUP without the host's permission")
        kb.control(SET_FEATURE_REMOTE_WAKEUP)
        self.assertTrue(self._key_wake_wkup(), "WKUP after SET_FEATURE(DEVICE_REMOTE_WAKEUP)")
        kb.control(CLEAR_FEATURE_REMOTE_WAKEUP)
        self.assertFalse(self._key_wake_wkup(), "WKUP after CLEAR_FEATURE(DEVICE_REMOTE_WAKEUP)")

    def test_no_wkup_on_usb_resume_wake(self):
        kb = self.kb
        kb.control(SET_FEATURE_REMOTE_WAKEUP)
        kb.usb_sleep_to_halt()
        kb.clear_wkup()
        kb.wake()
        kb.usb_irq(RESMIF)
        kb.run_to(kb.sym_("user_sleep_wake"))
        self.assertFalse(kb.get_sfr(USBCON) & WKUP, "no WKUP when the host resumed the bus")
        wake = kb.get_xram(kb.static("power", "last_wake"))[0]
        self.assertTrue(wake & POWER_WAKE_USB_RESUME, "wake cause 0x%02x" % wake)
        self.assertFalse(wake & POWER_WAKE_INT4, "wake cause 0x%02x" % wake)

    def test_ien1_restored_after_wake(self):
        kb = self.kb
        # A board interrupt the sleep must give back (on the K530 bridge it is
        # _EPWM2). Not _EPWM2 here: the Air60 runs the PWM2 bank with PWM2IF
        # set, so the unused PWM2 handler would clear the bit at once. The
        # model has no PWM3 source, so _EPWM3 stays as set.
        kb.bit_sfr(IEN1, EPWM3, True)
        before = kb.get_sfr(IEN1)
        self.assertEqual(before, EUSB | EPWM3)
        kb.usb_sleep_to_halt()
        self.assertEqual(kb.get_sfr(IEN1), EUSB)
        kb.int4_wake()
        self.assertEqual(kb.get_sfr(IEN1), before)

    def test_int4_isr_is_one_shot(self):
        kb = self.kb
        kb.usb_sleep_to_halt()
        kb.int4_wake()
        self.assertFalse(kb.get_sfr(IEN0) & EX4, "EX4 still set when user_sleep_wake runs")

    def test_hfon_option_usb(self):
        kb = self.kb
        kb.usb_sleep_to_halt()
        self.assertFalse(kb.get_sfr(CLKCON) & HFON, "default: HFON off in USB sleep")
        kb.int4_wake()
        kb.loops(1)
        kb.cmd("set mem xram 0x%x 0x01" % kb.static("power", "usb_sleep_hfon"))
        kb.usb_sleep_to_halt()
        self.assertTrue(kb.get_sfr(CLKCON) & HFON, "option on: HFON stays on in USB sleep")

    def test_suspend_counter_saturates(self):
        kb = self.kb
        # Not configured, so no SUSPIF starts a sleep: count interrupts only.
        kb.cmd("set mem xram 0x%x 0x00" % kb._a("usb_device_state"))
        counter = kb.sym_("usb_suspend_irqs")
        kb.cmd("set mem xram 0x%x 0x00" % counter)
        kb.cmd("set mem xram 0x%x %s" % (SETUP_BUF, " ".join("0x%02x" % b for b in GET_STATUS_DEVICE)))
        # One batch: a never-true condition at kb_update_switches raises
        # SUSPIF + SETUPIF on every main loop; usb_task stops after 300 loops.
        raise_irq = '"(sfr[0x%x]=0x%x)*0"' % (USBIF1, SUSPIF | SETUPIF)
        out = kb.batch(["delete",
                        "break 0x%x 1 if %s" % (kb._a("kb_update_switches"), raise_irq),
                        "break 0x%x 300" % kb._a("usb_task"), "run"])[-1]
        kb.cmd("delete")
        self.assertEqual(kb.stopped_at(out), kb._a("usb_task"))
        self.assertEqual(kb.get_xram(counter)[0], 255)

    def _sleeps_within(self, loops=5):
        kb = self.kb
        a = kb._a("usb_task")
        out = kb.batch(["delete", "break 0x%x" % kb.halt, "break 0x%x %d" % (a, loops), "run"])[-1]
        kb.cmd("delete")
        return kb.stopped_at(out) == kb.halt

    def test_sleep_needs_a_run_of_suspends(self):
        """Like stock: one SUSPIF is no sleep; the 202nd in a row is. A RESMIF or
        SOF restarts the run, and the run after a wake starts from zero (a key wake
        must stay awake while the host resumes the hubs above it)."""
        kb = self.kb
        kb.usb_irq(SUSPIF, prime=False)
        self.assertFalse(self._sleeps_within(), "slept on the first SUSPIF")
        self.assertEqual(kb.suspend_run(), 1)
        kb.set_suspend_run(USB_SUSPEND_SLEEP_IRQS - 2)
        kb.usb_irq(RESMIF)
        kb.loops(1)
        self.assertEqual(kb.suspend_run(), 0, "RESMIF did not restart the run")
        kb.set_suspend_run(USB_SUSPEND_SLEEP_IRQS - 2)
        kb.usb_irq(SOFIF)
        kb.loops(1)
        self.assertEqual(kb.suspend_run(), 0, "SOF did not restart the run")
        kb.set_suspend_run(USB_SUSPEND_SLEEP_IRQS - 2)
        kb.usb_irq(SUSPIF, prime=False)
        self.assertFalse(self._sleeps_within(), "slept one SUSPIF early")
        kb.usb_irq(SUSPIF, prime=False)
        self.assertTrue(self._sleeps_within(), "no sleep at the end of the run")
        self.assertEqual(kb.suspend_run(), 0)
        kb.wake()
        kb.run_to(kb.sym_("user_sleep_wake"))
        kb.usb_irq(SUSPIF, prime=False)
        self.assertFalse(self._sleeps_within(), "slept again on the first SUSPIF after a wake")

    def test_resume_during_entry_wakes_and_clears_gosusp(self):
        kb = self.kb
        kb.set_sfr(USBADDR, 0x05)
        kb.usb_irq(SUSPIF)
        # past sleep_due() and usb_park() (GOSUSP set), before the halt
        kb.run_to(kb.static("power", "clock_tree_stop"))
        self.assertTrue(kb.get_sfr(USBCON) & GOSUSP)
        kb.usb_irq(RESMIF)
        kb.run_to(kb.halt)
        kb.wake()           # the real chip wakes at once on the resume
        kb.run_to(kb.sym_("user_sleep_wake"))
        self.assertFalse(kb.get_sfr(USBCON) & GOSUSP, "GOSUSP left set")
        self.assertEqual(kb.get_sfr(USBADDR), 0x05, "USB address lost")
        # usb_suspended == 0: the next main loops do not sleep again
        a = kb._a("kb_update_switches")
        out = kb.batch(["delete", "break 0x%x" % kb.halt, "break 0x%x 3" % a, "run"])[-1]
        kb.cmd("delete")
        self.assertEqual(kb.stopped_at(out), a, "sleep_task entered again: usb_suspended still set")

    def test_key_during_entry_skips_halt(self):
        """A key edge after the board armed INT4 but before PD is the wake:
        the halt is skipped (it would wait for the next edge) and the wake
        path runs with the key as its cause."""
        kb = self.kb
        kb.control(SET_FEATURE_REMOTE_WAKEUP)
        kb.usb_irq(SUSPIF)
        kb.run_to(kb.static("power", "clock_tree_stop"))
        kb.clear_wkup()
        pc, _ = kb.key_during_entry()
        self.assertEqual(pc, kb.sym_("user_sleep_wake"), "core halted after a key seen during entry")
        self.assertEqual(kb.get_xram(kb.static("power", "last_wake"))[0] & POWER_WAKE_INT4, POWER_WAKE_INT4)
        self.assertTrue(kb.get_sfr(USBCON) & WKUP, "key wake with remote wakeup allowed drives WKUP")
        self.assertFalse(kb.get_sfr(IEN0) & EX4)

    def test_tick_not_resumed_if_it_was_off(self):
        kb = self.kb
        kb.bit_sfr(IEN0, ET2, False)
        kb.usb_sleep_to_halt()
        kb.int4_wake()
        kb.loops(1)
        self.assertFalse(kb.get_sfr(IEN0) & ET2, "tick resumed though it was off")
        kb.bit_sfr(IEN0, ET2, True)
        kb.usb_sleep_to_halt()
        kb.int4_wake()
        kb.loops(1)
        self.assertTrue(kb.get_sfr(IEN0) & ET2, "tick not resumed though it was on")


class TestRfSleep(SleepCase):
    usb = False

    def test_hfon_option_rf(self):
        kb = self.kb
        kb.cmd("set mem xram 0x%x 0x01" % kb.static("power", "usb_sleep_hfon"))
        kb.rf_sleep_to_halt()
        self.assertFalse(kb.get_sfr(CLKCON) & HFON, "release sleep always clears HFON")

    def _rf_entry_to_clock_tree_stop(self):
        kb = self.kb
        kb.cmd("set mem xram 0x%x 0x00" % kb.static("sleep", "activity_seen"))
        kb.cmd("set mem xram 0x%x 0x01" % kb.static("sleep", "sleep_requested"))
        kb.run_to(kb.static("power", "clock_tree_stop"))

    def test_key_during_entry_skips_halt_rf(self):
        """Release sleep has IEN1 = 0: a lost key wake there would never wake."""
        kb = self.kb
        self._rf_entry_to_clock_tree_stop()
        pc, _ = kb.key_during_entry()
        self.assertEqual(pc, kb.sym_("user_sleep_wake"), "core halted after a key seen during entry")
        self.assertEqual(kb.get_xram(kb.static("power", "last_wake"))[0], POWER_WAKE_INT4)

    def test_held_key_at_entry_does_not_starve(self):
        """Level trigger with the key held: INT4 re-enters after every RETI.
        The 8051 runs one main instruction after each RETI, so entry still
        reaches the wake path, and the INT4 storm ends at EX4 = 0."""
        kb = self.kb
        self._rf_entry_to_clock_tree_stop()
        pc, ticks = kb.key_during_entry(held=True)
        self.assertEqual(pc, kb.sym_("user_sleep_wake"), "held key: wake path not reached")
        self.assertFalse(kb.get_sfr(IEN0) & EX4)
        print("\n  held key: clock_tree_stop -> user_sleep_wake in %s ticks" % ticks)

    def test_usb_pins_low_option(self):
        kb = self.kb
        kb.cmd("set mem xram 0x%x 0x01" % kb.static("power", "release_usb_pins_low"))
        kb.rf_sleep_to_halt()
        self.assertEqual(kb.get_sfr(P0CR) & 0x03, 0x03, "D+/D- not outputs at the halt")
        self.assertEqual(kb.get_sfr(P0) & 0x03, 0x00, "D+/D- not low at the halt")
        kb.wake(EXF1, 0xFF)
        kb.run_to(kb.sym_("usb_init"))
        self.assertEqual(kb.get_sfr(P0CR) & 0x03, 0x00, "D+/D- still outputs at usb_init")

    def test_usb_pins_untouched_by_default(self):
        kb = self.kb
        kb.cmd("set mem xram 0x%x 0x00" % kb.static("sleep", "activity_seen"))
        kb.cmd("set mem xram 0x%x 0x01" % kb.static("sleep", "sleep_requested"))
        kb.run_to(kb.sym_("power_enter_powerdown"))
        before = kb.get_sfr(P0CR) & 0x03
        kb.run_to(kb.halt)
        self.assertEqual(kb.get_sfr(P0CR) & 0x03, before)


if __name__ == "__main__":
    unittest.main()

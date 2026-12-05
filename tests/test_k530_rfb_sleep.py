#!/usr/bin/env python3
"""RF bridge image: its LED power gate (layouts/rfbridge/rfb_leds.h) across a
K530 sleep. On battery the sleep drops P7.6 (boost off) and the wake sets it
again, all inside sleep_task(): the gate must start its BOOST_SETTLE_MS wait
over, and no LED sink may be raised before it ends, not even by the first
tick subframe after the wake (the tick resumes before the next bridge pass).

Run from tests/ (inside `nix develop`, after building firmware):

    meson compile -C build redragon-k530-pro_rfbridge_smk.hex redragon-k530-pro_default_smk.hex
    python3 -m unittest -v test_k530_rfb_sleep
"""

import re
import unittest
from pathlib import Path

from test_k530_sleep import K530SleepCase, RFBRIDGE, P7
import test_k530_sleep

LEDS_H = Path(__file__).resolve().parent.parent / "src/keyboards/redragon-k530-pro/layouts/rfbridge/rfb_leds.h"
BOOST_SETTLE_MS = int(re.search(r"#define BOOST_SETTLE_MS\s+(\d+)", LEDS_H.read_text()).group(1))
SETTLE_STEPS = -(-BOOST_SETTLE_MS // 10)   # whole 10 ms steps the firmware waits at least
OP_LEDS, ST_OK = 0x10, 0
PWR_DOWN, PWR_SETTLING, PWR_OK = 0, 1, 2
P7_6 = 0x40


def setUpModule():
    test_k530_sleep.setUpModule()


def data_sym(kb, name):
    """Address of a __data global (kb.sym holds code and xdata only)."""
    with open(Path(kb.firmware).with_suffix(".map")) as f:
        for line in f:
            parts = line.split()
            if len(parts) >= 2 and parts[1] == name:
                return int(parts[0], 16)
    raise AssertionError("%s not in the .map" % name)


class TestRfbLedGateAcrossSleep(K530SleepCase):
    firmware = RFBRIDGE

    def time_now(self):
        lo, hi = self.kb.get_iram(data_sym(self.kb, "_rfb_time_10ms"), 2)
        return lo | hi << 8

    def first_lit(self, max_steps):
        """Run until a sink is raised (led_enable_sink) or max_steps time base
        interrupts pass: (time base, P7.6) at the lit subframe, or None."""
        kb = self.kb
        isr, sink = kb._a("rfb_time_interrupt_handler"), kb._a("led_enable_sink")
        out = kb.batch(["delete", "break 0x%x" % sink, "break 0x%x %d" % (isr, max_steps), "run"])[-1]
        pc = kb.stopped_at(out)
        kb.cmd("delete")
        if pc == sink:
            return self.time_now(), 1 if kb.get_sfr(P7) & P7_6 else 0
        self.assertEqual(pc, isr, "stopped at %r" % (pc,))
        return None

    def test_battery_sleep_restarts_settle_before_any_led(self):
        kb = self.kb
        pwr = data_sym(kb, "_rfb_leds_pwr")
        kb.set_cable(False)
        kb.loops(1)
        self.assertEqual(kb.rfb_exec(0x81, OP_LEDS, 1, 255)[0], ST_OK)
        self.assertIsNotNone(self.first_lit(SETTLE_STEPS + 15), "LEDs never lit on a settled boost")
        self.assertEqual(kb.get_iram(pwr, 1)[0], PWR_OK)
        kb.loops(1)

        self.rf_sleep(rf_after=0)
        self.assertEqual(kb.get_sfr(P7) & P7_6, 0, "P7.6 not 0 in sleep")
        kb.int4_wake()
        t_wake = self.time_now()
        # The first subframe after the wake (tick resumed, bridge pass not yet run).
        kb.run_to(kb._a("indicators_update_step"))
        self.assertIn(kb.get_iram(pwr, 1)[0], (PWR_DOWN, PWR_SETTLING),
                      "LED gate not reset at the first subframe after a battery wake")
        hit = self.first_lit(SETTLE_STEPS + 15)
        self.assertIsNotNone(hit, "LEDs never lit again after the wake")
        t, p76 = hit
        self.assertEqual(p76, 1, "lit with P7.6 = 0")
        self.assertGreaterEqual((t - t_wake) & 0xFFFF, SETTLE_STEPS,
                                "lit %d steps after the wake" % ((t - t_wake) & 0xFFFF))

    def test_cable_sleep_keeps_gate(self):
        """Cable power: no settle wait after a sleep (VUSB is USB 5 V)."""
        kb = self.kb
        pwr = data_sym(kb, "_rfb_leds_pwr")
        self.assertEqual(kb.rfb_exec(0x82, OP_LEDS, 1, 255)[0], ST_OK)
        kb.loops(2)
        self.assertEqual(kb.get_iram(pwr, 1)[0], 3)   # RFB_PWR_CABLE
        self.usb_sleep()
        kb.int4_wake()
        kb.run_to(kb._a("indicators_update_step"))
        self.assertEqual(kb.get_iram(pwr, 1)[0], 3, "cable gate changed by a USB sleep")


if __name__ == "__main__":
    unittest.main()

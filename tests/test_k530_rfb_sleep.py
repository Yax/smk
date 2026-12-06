#!/usr/bin/env python3
"""RF bridge image: the SLEEP op (rfbridge_proto.h, layouts/rfbridge/rfb_sleep.c)
and its LED power gate (layouts/rfbridge/rfb_leds.h) across a
K530 sleep. On battery the sleep drops P7.6 (boost off) and the wake sets it
again, all inside sleep_task(): the gate must start its BOOST_SETTLE_MS wait
over, and no LED sink may be raised before it ends, not even by the first
tick subframe after the wake (the tick resumes before the next bridge pass).

Run from tests/ (inside `nix develop`, after building firmware):

    meson compile -C build redragon-k530-pro_rfbridge_smk.hex redragon-k530-pro_default_smk.hex
    python3 -m unittest -v test_k530_rfb_sleep

SLEEP op: ops go in through KB.rfb_exec; a USB sleep is a SUSPIF while
configured and its wake a RESMIF, an RF sleep wakes on a key (EXF1), as in
test_k530_sleep. The wake record is written by the first bridge pass after
the wake (rfb_sleep_poll), before that pass's op runs.
"""

import re
import unittest
from pathlib import Path

from test_k530_sleep import K530SleepCase, RFBRIDGE, P7, IEN0, IEN1, USBCON, SUSPIF, ET2, ENUSB
from test_k530_rfbridge import telemetry_frames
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


# SLEEP op (rfbridge_proto.h)
OP_PING, OP_TLOG, OP_SLEEP = 0x00, 0x0F, 0x11
ST_BUSY, ST_BAD_ARG = 1, 3
S_READ, S_DISARM, S_ARM_USB, S_NOW_RF, S_COUNT, S_CONFIG, S_LOG, S_CLEAR = range(8)
ARM_OFF, ARM_USBON, ARM_RF, ARM_CNT = range(4)
CFG_HFON, CFG_TRIG_USB, CFG_TRIG_RF, CFG_P70, CFG_RF_BEFORE, CFG_RF_AFTER, CFG_USB_PINS, CFG_K1A_PU, CFG_BT = range(9)
CFG_READ = 0xFF
CFG_DEFAULT = [1, 2, 0, 1, 0, 1, 1, 1, 1]
_cap = re.search(r"#define RFB_SLEEP_LOG_CAP\s+(\d+)", (LEDS_H.parent / "rfbridge_proto.h").read_text())
LOG_CAP = int(_cap.group(1)) if _cap else None
BT_SEQ = 0xE000
POWER_WAKE_INT4, POWER_WAKE_USB_RESUME = 0x01, 0x02
RESMIF = 0x04
EPWM2 = 0x08
# k530_sleep_cfg_t offsets
CFG_OFF_TRIG_USB, CFG_OFF_TRIG_RF, CFG_OFF_RF_AFTER = 2, 3, 6


def u32(d, i):
    return d[i] | d[i + 1] << 8 | d[i + 2] << 16 | d[i + 3] << 24


def decode_state(d):
    k = d[9]
    return dict(arm=d[0], allow=d[1], sleeps=d[2], log_total=d[3], susp=d[4], now=u32(d, 5), k=k,
                stamps=[d[10 + 2 * i] | d[11 + 2 * i] << 8 for i in range(k)], n=len(d))


def decode_rec(r):
    return dict(seq=r[0], mode=r[1], wake=r[2], pins=r[3], rows=r[4], cfg=r[5] | r[6] << 8,
                t_before=u32(r, 7), t_after=u32(r, 11), susp=r[15])


class TestRfbSleepOp(K530SleepCase):
    firmware = RFBRIDGE

    seq = 0x40

    def time_now(self):
        lo, hi = self.kb.get_iram(data_sym(self.kb, "_rfb_time_10ms"), 2)
        return lo | hi << 8

    def op(self, *params):
        self.seq = (self.seq + 1) & 0xFF
        return self.kb.rfb_exec(self.seq, OP_SLEEP, *params)

    def ok(self, *params):
        st, n, d = self.op(*params)
        self.assertEqual(st, 0, "SLEEP %s: status %d" % (params, st))
        return d

    def state(self):
        return decode_state(self.ok(S_READ))

    def config(self):
        return self.ok(S_CONFIG, CFG_READ)

    def log(self, i):
        d = self.ok(S_LOG, i)
        return d[0], d[1], d[2], (decode_rec(d[3:]) if len(d) > 3 else None), d[3:]

    def run_steps_or_halt(self, steps):
        """Run until `steps` time base interrupts or the halt: the stop address."""
        kb = self.kb
        isr = kb._a("rfb_time_interrupt_handler")
        out = kb.batch(["delete", "break 0x%x" % kb.halt, "break 0x%x %d" % (isr, steps), "run"])[-1]
        kb.cmd("delete")
        return kb.stopped_at(out)

    def loops_no_pd(self, n):
        kb = self.kb
        pd, loop = kb.sym_("power_enter_powerdown"), kb._a("kb_update_switches")
        out = kb.batch(["delete", "break 0x%x" % pd, "break 0x%x %d" % (loop, n), "run"])[-1]
        kb.cmd("delete")
        self.assertEqual(kb.stopped_at(out), loop, "power_enter_powerdown reached")

    def usb_cycle(self):
        """One USB sleep and its resume wake; back at the main loop."""
        self.kb.usb_sleep_to_halt()
        self.kb.resume_wake()
        self.kb.wake_done()

    def rf_now_and_wake(self):
        """NOW_RF 0, run to the halt, key wake, back at the main loop."""
        kb = self.kb
        self.ok(S_NOW_RF, 0, 0)
        kb.run_to(kb.halt)
        kb.int4_wake()
        kb.wake_done()

    def test_ping_reports_proto_2(self):
        st, n, d = self.kb.rfb_exec(0x10, OP_PING)
        self.assertEqual((st, d[0]), (0, 2))

    def test_boot_state_and_config(self):
        s = self.state()
        self.assertEqual((s["arm"], s["allow"], s["sleeps"], s["log_total"]), (ARM_OFF, 0, 0, 0))
        self.assertEqual(s["n"], 10 + 2 * s["k"])
        self.assertEqual(self.config(), CFG_DEFAULT)
        self.assertEqual(self.op(8)[0], ST_BAD_ARG, "unknown action accepted")

    def test_config_reaches_production_struct(self):
        kb = self.kb
        cfg = kb.cfg_addr()
        self.assertEqual(self.ok(S_CONFIG, CFG_TRIG_USB, 1)[CFG_TRIG_USB], 1)
        self.assertEqual(kb.get_xram(cfg + CFG_OFF_TRIG_USB)[0], 0x40)
        self.ok(S_CONFIG, CFG_TRIG_RF, 2)
        self.assertEqual(kb.get_xram(cfg + CFG_OFF_TRIG_RF)[0], 0xC0)
        self.ok(S_CONFIG, CFG_RF_AFTER, 3)
        self.assertEqual(kb.get_xram(cfg + CFG_OFF_RF_AFTER)[0], 3)
        self.assertEqual(self.config(), [1, 1, 2, 1, 0, 3, 1, 1, 1])

    def test_config_bad_args_change_nothing(self):
        for key, val in ((9, 0), (0xFE, 0), (CFG_TRIG_USB, 3), (CFG_TRIG_RF, 3), (CFG_RF_AFTER, 4),
                         (CFG_HFON, 2), (CFG_RF_BEFORE, 2), (CFG_BT, 2)):
            with self.subTest(key=key, val=val):
                self.assertEqual(self.op(S_CONFIG, key, val), (ST_BAD_ARG, 0, []))
        self.assertEqual(self.config(), CFG_DEFAULT)

    def test_disarmed_never_sleeps(self):
        self.ok(S_CONFIG, CFG_HFON, 0)
        self.assert_no_powerdown(50)
        self.assertEqual(self.state()["sleeps"], 0)

    def test_count_suspend_counts_and_stamps(self):
        kb = self.kb
        s = decode_state(self.ok(S_COUNT))
        self.assertEqual((s["arm"], s["allow"], s["susp"], s["k"]), (ARM_CNT, 0, 0, 0))
        for _ in range(3):
            kb.usb_irq(SUSPIF)
            self.loops_no_pd(5)
        s = self.state()
        self.assertEqual((s["susp"], s["k"], s["sleeps"]), (3, 3, 0))
        self.assertEqual(s["stamps"], sorted(s["stamps"]), "stamps not in time order")
        self.assertEqual(s["n"], 16)
        s = decode_state(self.ok(S_DISARM))
        self.assertEqual((s["arm"], s["k"]), (ARM_OFF, 3))

    def test_arm_usb_sleeps_and_logs(self):
        kb = self.kb
        s = decode_state(self.ok(S_ARM_USB))
        self.assertEqual((s["arm"], s["allow"]), (ARM_USBON, 0x01))
        self.usb_cycle()
        total, held, idx, r, _ = self.log(0)
        self.assertEqual((total, held, idx), (1, 1, 0))
        self.assertEqual(r["seq"], 0)
        self.assertEqual(r["mode"], 2)
        self.assertTrue(r["wake"] & POWER_WAKE_USB_RESUME, "wake 0x%02x" % r["wake"])
        self.assertEqual(r["pins"] & 0x03, 0x01, "pins 0x%02x" % r["pins"])
        self.assertEqual(r["cfg"], 0x0EA5)
        self.assertGreaterEqual(r["t_after"], r["t_before"])
        self.assertGreaterEqual(r["susp"], 1)
        s = self.state()
        self.assertEqual((s["arm"], s["allow"], s["sleeps"], s["log_total"]), (ARM_USBON, 0x01, 1, 1))
        kb.usb_sleep_to_halt()   # armed until DISARM: sleeps again

    def test_now_rf_delay_then_sleep(self):
        kb = self.kb
        s = decode_state(self.ok(S_NOW_RF, 100, 0))
        self.assertEqual(s["arm"], ARM_RF)
        isr = kb._a("rfb_time_interrupt_handler")
        self.assertEqual(self.run_steps_or_halt(9), isr, "power-down before 10 steps")
        self.loops_no_pd(2)
        self.assertEqual(self.run_steps_or_halt(3), kb.halt, "no power-down after 10 steps")
        self.assertEqual(kb.get_sfr(IEN1), 0)
        kb.int4_wake()
        kb.wake_done()
        total, held, _, r, _ = self.log(0)
        self.assertEqual((total, held), (1, 1))
        self.assertEqual(r["mode"], 1)
        self.assertTrue(r["wake"] & POWER_WAKE_INT4, "wake 0x%02x" % r["wake"])
        self.assertGreaterEqual(r["t_after"], r["t_before"])
        s = self.state()
        self.assertEqual((s["allow"], s["arm"], s["sleeps"]), (0, ARM_OFF, 1))
        self.assertTrue(kb.get_sfr(USBCON) & ENUSB, "USB not enabled again")
        self.assert_no_powerdown(20)

    def test_now_rf_bad_delay(self):
        self.assertEqual(self.op(S_NOW_RF, 5001 & 0xFF, 5001 >> 8), (ST_BAD_ARG, 0, []))
        self.assertEqual(self.state()["arm"], ARM_OFF)
        self.assertEqual(decode_state(self.ok(S_NOW_RF, 5000 & 0xFF, 5000 >> 8))["arm"], ARM_RF)
        self.ok(S_DISARM)

    def test_now_rf_busy_while_tlog(self):
        self.assertEqual(self.kb.rfb_exec(0x20, OP_TLOG, 1, 0xFF, 0xFF, 0, 0)[0], 0)   # START
        self.assertEqual(self.op(S_NOW_RF, 0, 0)[0], ST_BUSY)
        self.assertEqual(self.state()["arm"], ARM_OFF)
        self.kb.rfb_exec(0x21, OP_TLOG, 2)   # STOP

    def test_disarm_cancels_pending_now_rf(self):
        kb = self.kb
        self.ok(S_NOW_RF, 1000 & 0xFF, 1000 >> 8)
        st, n, d = self.op(S_DISARM)
        self.assertEqual(st, 0)
        self.assertEqual(kb.rfb_response()[1], self.seq, "DISARM response seq")
        self.assertEqual((decode_state(d)["arm"], decode_state(d)["allow"]), (ARM_OFF, 0))
        for i in range(15):   # 150 steps, 10 per run (a long run times out the console)
            self.assertEqual(self.run_steps_or_halt(10), kb._a("rfb_time_interrupt_handler"),
                             "power-down after DISARM (step %d)" % (10 * i))

    def test_log_ring_wraps(self):
        self.assertIsNotNone(LOG_CAP, "no RFB_SLEEP_LOG_CAP in rfbridge_proto.h")
        self.ok(S_ARM_USB)
        for _ in range(LOG_CAP + 1):
            self.usb_cycle()
        total, held, idx, r, _ = self.log(0)
        self.assertEqual((total, held, idx, r["seq"]), (LOG_CAP + 1, LOG_CAP, 0, 1))
        self.assertEqual(self.log(LOG_CAP - 1)[3]["seq"], LOG_CAP)
        self.assertEqual(self.log(LOG_CAP)[3], None, "record past the end")
        self.ok(S_CLEAR)
        total, held, _, r, _ = self.log(0)
        self.assertEqual((held, r), (0, None))

    def bt_frames(self, rec_seq, rec):
        rec = list(rec) + [0, 0]
        out = []
        for i in range(3):
            out += telemetry_frames(BT_SEQ + rec_seq * 4 + i, rec[6 * i:6 * i + 6])
        return out

    def test_bt_report_on_battery(self):
        kb = self.kb
        kb.set_cable(False)
        kb.loops(1)
        self.ok(S_NOW_RF, 0, 0)
        kb.run_to(kb.halt)
        kb.int4_wake()
        kb.wake_done()
        self.kb.rfb_submit(0x30, OP_SLEEP, S_READ)
        got = kb.capture_spi()
        _, _, _, r, raw = self.log(0)
        self.assertEqual(r["seq"], 0)
        self.assertEqual(r["pins"] & 0x01, 0)
        self.assertEqual(got, self.bt_frames(0, raw))
        # CFG_BT 0: no frame
        self.ok(S_CONFIG, CFG_BT, 0)
        self.ok(S_NOW_RF, 0, 0)
        kb.run_to(kb.halt)
        kb.int4_wake()
        kb.wake_done()
        self.kb.rfb_submit(0x31, OP_SLEEP, S_READ)
        self.assertEqual(kb.capture_spi(), [])
        self.assertEqual(self.log(1)[3]["seq"], 1)
        # cable 1: no frame
        self.ok(S_CONFIG, CFG_BT, 1)
        kb.set_cable(True)
        self.ok(S_NOW_RF, 0, 0)
        kb.run_to(kb.halt)
        kb.int4_wake()
        kb.wake_done()
        self.kb.rfb_submit(0x32, OP_SLEEP, S_READ)
        self.assertEqual(kb.capture_spi(), [])
        self.assertEqual(self.log(2)[3]["seq"], 2)

    def test_unarmed_rf_sleep_leaves_allow_alone(self):
        """An RF sleep the bridge did not arm (k530_sleep_cfg written directly,
        as test_k530_sleep does) is logged, but its wake changes neither allow
        nor arm: the next request sleeps again."""
        kb = self.kb
        self.rf_sleep(rf_after=0)   # allow = FORCE_RF | ALLOW_RF, written in XRAM
        kb.int4_wake()
        kb.wake_done()
        kb.loops(2)
        self.assertEqual(kb.get_xram(kb.cfg_addr())[0], 0x06, "bridge cleared allow it did not set")
        s = self.state()
        self.assertEqual((s["arm"], s["sleeps"], s["log_total"]), (ARM_OFF, 1, 1))
        kb.rf_request()
        kb.run_to(kb.halt)

    def test_wake_keeps_tick_off_and_time_base_on(self):
        kb = self.kb
        self.rf_now_and_wake()
        self.assertEqual(kb.get_sfr(IEN0) & ET2, 0, "LED tick on after the wake")
        self.assertTrue(kb.get_sfr(IEN1) & EPWM2, "time base interrupt off after the wake")
        t = self.time_now()
        self.assertEqual(self.run_steps_or_halt(3), kb._a("rfb_time_interrupt_handler"))
        self.assertGreater((self.time_now() - t) & 0xFFFF, 0, "time base stopped")


if __name__ == "__main__":
    unittest.main()

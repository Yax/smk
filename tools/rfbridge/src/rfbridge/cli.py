"""Command line, REPL and listener of the rfbridge host tool.

Exit codes: 0 OK, 1 device or request error (or a failed ``expect``),
2 usage error or a refused command (dangerous or key-carrying frame).
"""

from __future__ import annotations

import argparse
import cmd
import json
import os
import re
import shlex
import sys
import time
from pathlib import Path

from . import device
from .commands import COMMANDS, KEY_CMDS, carries_keys, dangerous_reason, dangerous_staged, lookup
from .device import (
    Bridge,
    DeviceError,
    DeviceGone,
    HidNode,
    Listener,
    RequestFailed,
    timeout_for,
)
from .protocol import (
    BUF_SIZE,
    CFG_READ,
    CONFIG_KEYS,
    DRIVE_MODES,
    FRAME_MAGIC,
    FRAME_N_MAX,
    IDLE_MODES,
    LINES,
    PINS_REGS,
    PULLS,
    RECV_SEND_FRAME,
    WATCH_LINES,
    WATCH_MASK,
    WATCH_MS_MAX,
    XFER_CRITICAL,
    XFER_CS,
    XFER_MOT,
    XFER_RELEASE,
    Op,
    Status,
    build_frame,
    decode_config,
    decode_pins,
    decode_watch,
    LPDLOG_ACTIONS,
    LPDLOG_PERIOD_MS,
    decode_code_options,
    decode_info,
    decode_lpd,
    decode_lpdlog,
    lpd_monotonic,
    lpd_range_str,
    LEDS_BRIGHTNESS_MAX,
    P76_MODES,
    TLOG_ACTIONS,
    TLOG_BASE_DEF,
    TLOG_BASE_MAX,
    TLOG_BASE_MIN,
    TLOG_FLAGS,
    TLOG_LINK_DEF,
    TLOG_PROBE_MAX,
    TLOG_BLANK_DEF,
    TLOG_BLANK_MAX,
    TLOG_MID_DEF,
    decode_lpdlog_buckets,
    decode_p76,
    decode_tlog_header,
    decode_tlog_records,
    POWER_WAKE_USB_RESUME,
    SLEEP_ACTIONS,
    SLEEP_ARM,
    SLEEP_CFG_KEYS,
    SLEEP_CFG_READ,
    SLEEP_CFG_VALUES,
    SLEEP_DELAY_MAX,
    SLEEP_TICK_MS,
    decode_sleep_cfg,
    decode_sleep_log,
    decode_sleep_state,
)

SUBCOMMANDS = ("ping", "pins", "pullup", "drive", "config", "xfer", "frame", "recv", "watch",
               "lpd", "lpdlog", "info", "p76", "tlog", "leds", "telemetry", "sleep", "autosuspend",
               "usbreset", "misotest", "listen", "run", "repl")
WIRELESS_CMDS = ("listen", "run", "repl")
DRAIN_S = 0.5  # after a key-carrying frame: read the wireless side this long before ungrab
LISTEN_POLL_S = 0.5

_STATUS_HELP = {
    Status.BAD_OP: "the firmware does not know this op (an older image?)",
    Status.BAD_ARG: "a parameter is out of range; the firmware changed nothing",
    Status.POWER: "refused: on battery with P7.6 held low (p76 low); set `p76 mirror` or `p76 high` first",
}

OPEN_XFER_MSG = ("warning: an xfer without --release left the link lines asserted "
                 "(MOT/CS still low, the BK3632 may be waiting for more bytes). "
                 "Release them: `xfer --release …`, or `drive cs high` then `drive mot high`")
KEY_FLAG_INDEX = 6  # key-report payload [mods, k1..k5, flag, 21 x 00]: the flag is no key

# Ops not retried after a first-request timeout: they act on the BK3632 link,
# and a late answer may mean the bytes went out already.
NO_RETRY_OPS = frozenset({Op.XFER, Op.FRAME, Op.RECV})
SLEEP_CYCLE_SUSPEND_S = 10.0  # cycle: wait for 'suspended' this long after the delay
SLEEP_CYCLE_RESUME_S = 10.0
SLEEP_CYCLE_RECORD_S = 2.0  # cycle: wait for the new wake record this long

PARTIAL_FRAME_MSG = ("ends with the start of a frame (AA…); a following xfer could complete "
                     "a dangerous command; use --force")


class Refused(Exception):
    """A command the tool will not send without --force / --no-grab (exit 2)."""


class UsageError(Exception):
    """Bad arguments (exit 2)."""


# ------------------------------------------------------------------ config


def default_config_dir() -> str:
    """$RFBRIDGE_CONFIG_DIR, else $XDG_CONFIG_HOME/rfbridge, else ~/.config/rfbridge."""
    env = os.environ.get("RFBRIDGE_CONFIG_DIR")
    if env:
        return env
    base = os.environ.get("XDG_CONFIG_HOME") or os.path.join(os.path.expanduser("~"), ".config")
    return os.path.join(base, "rfbridge")


def load_config(config_dir: str) -> dict:
    try:
        with open(os.path.join(config_dir, "config.json")) as f:
            data = json.load(f)
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def save_config(config_dir: str, data: dict) -> str:
    os.makedirs(config_dir, exist_ok=True)
    path = os.path.join(config_dir, "config.json")
    with open(path, "w") as f:
        json.dump(data, f, indent=2, sort_keys=True)
        f.write("\n")
    return path


_VID_PID = re.compile(r"^[0-9a-fA-F]{4}:[0-9a-fA-F]{4}$")


def check_vid_pid(s: str) -> str:
    if not _VID_PID.match(s):
        raise UsageError(f"--dongle-id must be VID:PID in hex (e.g. 1a2b:3c4d), got {s!r}")
    return s.lower()


# ------------------------------------------------------------------ parsing


def parse_hex(tokens) -> bytes:
    """``AA 03``, ``aa03``, ``0xAA``, ``AA:03`` -> bytes."""
    out = bytearray()
    for tok in tokens:
        t = tok.strip().replace(":", "").replace(",", "")
        if t.lower().startswith("0x"):
            t = t[2:]
        if len(t) == 1:
            t = "0" + t
        try:
            if not t or len(t) % 2:
                raise ValueError
            out += bytes.fromhex(t)
        except ValueError:
            raise UsageError(f"not hex bytes: {tok!r}") from None
    return bytes(out)


def _int(s: str, what: str) -> int:
    try:
        return int(s, 0)
    except ValueError:
        raise UsageError(f"{what}: not a number: {s!r}") from None


class LineParser(argparse.ArgumentParser):
    """For REPL and script lines: errors raise UsageError instead of exiting."""

    def error(self, message):
        raise UsageError(f"{self.prog}: {message}")


def _add_wireless(p: argparse.ArgumentParser, what: str) -> None:
    g = p.add_mutually_exclusive_group()
    g.add_argument("--bt", dest="w_bt", nargs="?", const="", metavar="NAME",
                   help=f"{what}: the Bluetooth HID node (NAME: part of its name)")
    g.add_argument("--dongle", dest="w_dongle", action="store_true",
                   help=f"{what}: the USB dongle (id from --dongle-id or the config file)")
    g.add_argument("--hidraw", dest="w_hidraw", metavar="PATH",
                   help=f"{what}: this hidraw node")


def _add_line_flags(p: argparse.ArgumentParser) -> None:
    p.add_argument("--force", action="store_true", default=argparse.SUPPRESS,
                   help="send it even if it is a dangerous BK3632 command")
    p.add_argument("--no-grab", dest="no_grab", action="store_true", default=argparse.SUPPRESS,
                   help="allow key-carrying frames without a grabbed wireless node")


def add_subcommands(parser: argparse.ArgumentParser, line: bool = False) -> None:
    sub = parser.add_subparsers(dest="command", metavar="COMMAND",
                                parser_class=LineParser if line else argparse.ArgumentParser)
    sub.add_parser("ping", help="protocol version and buffer size")
    sub.add_parser("pins", help="line levels and port registers")
    p = sub.add_parser("pullup", help="MISO/ACK pull-up on or off")
    p.add_argument("line", choices=sorted(PULLS))
    p.add_argument("state", choices=("on", "off"))
    p = sub.add_parser("drive", help="set MOT/CS/SCK/MOSI by hand")
    p.add_argument("line", choices=list(LINES))
    p.add_argument("level", choices=("low", "high"))
    p = sub.add_parser("config", help="read, or set KEY=VALUE then read, the link config")
    p.add_argument("settings", nargs="*", metavar="KEY=VALUE",
                   help="keys: " + ", ".join(CONFIG_KEYS) + "; drive_mode: "
                   + "/".join(DRIVE_MODES) + "; idle_mode: " + "/".join(IDLE_MODES))
    p = sub.add_parser("xfer", help="raw SPI transfer (writes HEX, reads MISO)")
    p.add_argument("--mot", action="store_true", help="assert MOT first")
    p.add_argument("--cs", action="store_true", help="assert CS first")
    p.add_argument("--release", action="store_true", help="release the lines after")
    p.add_argument("--critical", action="store_true", help="interrupts off during the bytes")
    _add_line_flags(p)
    p.add_argument("hex", nargs="+", metavar="HEX")
    p = sub.add_parser("frame", help="send one BK3632 frame AA n cmd payload chk")
    _add_line_flags(p)
    p.add_argument("cmd", metavar="NAME|CMD",
                   help="a name (" + ", ".join(c.name for c in COMMANDS) + ") or a number")
    p.add_argument("payload", nargs="*", metavar="HEX")
    p = sub.add_parser("recv", help="read N bytes (clocks out 0xFF)")
    _add_line_flags(p)
    p.add_argument("count", type=int, metavar="N")
    p.add_argument("--query", nargs="+", metavar="NAME|CMD [HEX]",
                   help="send this frame first, then wait query_read_us")
    p = sub.add_parser("watch", help="count MISO/ACK/MOT edges for MS milliseconds")
    p.add_argument("ms", type=int, metavar="MS")
    p.add_argument("lines", nargs="*", choices=list(WATCH_LINES), metavar="LINE",
                   help="miso, ack, mot (default: all)")
    sub.add_parser("lpd", help="one LPD sweep: MCU supply (VUSB pin) range")
    p = sub.add_parser("lpdlog", help="background LPD sampler (~100 ms): start, read or stop")
    p.add_argument("action", choices=list(LPDLOG_ACTIONS))
    sub.add_parser("info", help="read-only: code options and IDs from the flash info block")
    p = sub.add_parser("p76", help="P7.6 (LDO_CTRL): low, high, mirror (!cable, boot default), "
                                   "read, or a firmware-timed pulse")
    p.add_argument("mode", choices=list(P76_MODES))
    p.add_argument("low_ms", nargs="?", type=int, metavar="LOW_MS",
                   help="pulse: P7.6 = 0 for this long (100..25500 ms, 100 ms ticks)")
    p.add_argument("--every", type=int, metavar="MS",
                   help="pulse: repeat with this period (> LOW_MS, at most 25500); default: one pulse")
    p.add_argument("--count", type=int, default=0, metavar="N",
                   help="pulse with --every: N pulses (1..255), 0 = until changed (default)")
    p = sub.add_parser("tlog", help="time series in the keyboard's RAM (+ BT telemetry)")
    p.add_argument("action", choices=[a for a in TLOG_ACTIONS if a not in ("records", "probecfg")] + ["dump"])
    p.add_argument("--period", type=float, default=10.0, metavar="S",
                   help="start: one record every S seconds (0.1..6553.5, 100 ms ticks of the "
                        "firmware's hardware time base; default 10)")
    p.add_argument("--probe", type=int, default=0, metavar="MS",
                   help=f"start: per record, blank the LEDs, P7.6 = 0, wait MS ms (0..{TLOG_PROBE_MAX}), "
                        "sweep k_blank0, then k_blank50 (--mid) and k_blank2 (--blank) after P7.6 = 0; "
                        "LEDs back BOOST_SETTLE_MS after P7.6 = 1 (k_lit is not measured)")
    p.add_argument("--blank", type=int, default=TLOG_BLANK_DEF, metavar="MS",
                   help=f"start: k_blank2 this long after P7.6 = 0 (0..{TLOG_BLANK_MAX}, default {TLOG_BLANK_DEF})")
    p.add_argument("--mid", type=int, default=TLOG_MID_DEF, metavar="MS",
                   help=f"start: k_blank50 this long after P7.6 = 0 (0..--blank, default {TLOG_MID_DEF})")
    for flag, name in (("--bt", "bt"), ("--always", "always"), ("--link-once", "link_once"),
                       ("--link-each", "link_each"), ("--wake", "wake")):
        p.add_argument(flag, dest="tf_" + name, action="store_true",
                       help={"bt": "start: send each record as BT key frames (cable 0 only)",
                             "always": "start: with --bt, also while the cable bit is 1",
                             "link_once": "start: link-mode [0, LINK] before the first burst",
                             "link_each": "start: link-mode [0, LINK] before every burst",
                             "wake": "start: wake frame (cmd 0x0B) before every burst"}[name])
    p.add_argument("--base", type=lambda x: int(x, 0), default=TLOG_BASE_DEF, metavar="USAGE",
                   help=f"btcfg: HID usage of nibble 0 (default {TLOG_BASE_DEF:#04x} = F13)")
    p.add_argument("--link", type=int, default=TLOG_LINK_DEF, metavar="N",
                   help="btcfg: BT link for link-mode (1..3, default 2 = BT2)")
    p.add_argument("--csv", metavar="PATH", help="dump: CSV file (default: out dir tlog-<time>.csv)")
    p.add_argument("--calibrate", action="store_true",
                   help="dump: time the records from the host clock saved by 'tlog start' "
                        "instead of the firmware's 100 ms ticks")
    p = sub.add_parser("leds", help=f"LED drain: all key LEDs white (brightness 0..{LEDS_BRIGHTNESS_MAX}) or off")
    p.add_argument("state", choices=("on", "off"))
    p.add_argument("brightness", nargs="?", type=int, default=LEDS_BRIGHTNESS_MAX)
    p = sub.add_parser("telemetry", help="grab the BLE keyboard and log the BT telemetry records")
    p.add_argument("--name", default=None, metavar="NAME",
                   help="part of the BT HID name (default 'BT5.0 KB')")
    p.add_argument("--base", type=lambda x: int(x, 0), default=TLOG_BASE_DEF, metavar="USAGE")
    p.add_argument("--csv", metavar="PATH", help="default: out dir telemetry-<date>.csv")
    p.add_argument("--seconds", type=float, metavar="S", help="stop after S seconds (default: Ctrl-C)")
    _add_sleep(sub, line)
    sub.add_parser("misotest", help="is MISO/ACK floating, driven, or driven by the BK3632?")
    p = sub.add_parser("listen", help="print the wireless side's input reports (Ctrl-C stops)")
    _add_wireless(p, "listen to")
    p = sub.add_parser("run", help="run a script of commands, sleep and expect lines")
    p.add_argument("script", metavar="SCRIPT")
    _add_wireless(p, "expect reads")
    p = sub.add_parser("repl", help="interactive prompt over the same commands")
    _add_wireless(p, "hold open and grab")


def _add_sleep(sub, line: bool) -> None:
    pc = LineParser if line else argparse.ArgumentParser
    p = sub.add_parser("sleep", help="K530 sleep hooks: arm, trigger, count, config, wake log")
    ss = p.add_subparsers(dest="sleep_action", metavar="ACTION", required=True, parser_class=pc)
    ss.add_parser("read", help="sleep state")
    ss.add_parser("disarm", help="never sleep (boot state); cancels now-rf and count")
    ss.add_parser("arm-usb", help="a USB sleep on each bus suspend (until disarm)")
    q = ss.add_parser("now-rf", help="one RF sleep after MS ms (the keyboard leaves USB)")
    q.add_argument("ms", nargs="?", type=int, default=500, metavar="MS",
                   help=f"delay 0..{SLEEP_DELAY_MAX} ms (default 500)")
    q = ss.add_parser("count", help="count USB suspend IRQs (no sleep)")
    q.add_argument("--seconds", type=float, metavar="N",
                   help="wait N s, then read and print the count, stamps and mean spacing")
    q = ss.add_parser("config", help="read, or set KEY=VALUE then read, the sleep options")
    q.add_argument("settings", nargs="*", metavar="KEY=VALUE",
                   help="; ".join(f"{k}: {'|'.join(v)}" for k, v in SLEEP_CFG_VALUES.items()))
    q = ss.add_parser("log", help="the newest wake record (+ estimated wake time)")
    q.add_argument("--all", action="store_true", help="every record held")
    ss.add_parser("clear", help="empty the wake log (seq numbers run on)")

    p = sub.add_parser("autosuspend", help="USB runtime PM of the bridge (sysfs; needs sudo)")
    sa = p.add_subparsers(dest="as_action", metavar="ACTION", required=True, parser_class=pc)
    q = sa.add_parser("on", help="autosuspend_delay_ms, wakeup, then control = auto")
    q.add_argument("--delay-ms", dest="delay_ms", type=int, default=2000, metavar="MS")
    q.add_argument("--wakeup", choices=("enabled", "disabled"), default="enabled")
    sa.add_parser("off", help="control = on (resumes the device)")
    sa.add_parser("status", help="control, runtime_status, wakeup, delay, suspended time")
    q = sa.add_parser("watch", help="log runtime_status changes and kernel usb lines")
    q.add_argument("--seconds", type=float, required=True, metavar="N")
    q = sa.add_parser("cycle", help="on, suspended, off, active, check the USB-resume record")
    q.add_argument("--count", type=int, required=True, metavar="N")
    q.add_argument("--suspended-ms", dest="suspended_ms", type=int, default=2000, metavar="MS")
    sub.add_parser("usbreset", help="USBDEVFS_RESET on the bridge's /dev/bus/usb node (sudo)")


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="rfbridge",
        description="Host tool for the K530 Pro rfbridge image (BK3632 link bench). "
                    "Needs hidraw access (sudo).",
        epilog="Exit codes: 0 OK, 1 device/request error, 2 usage error or refused command.",
    )
    p.add_argument("--hidraw", metavar="PATH",
                   help="the rfbridge hidraw node (default: scan); it must still be "
                        "258a:0049 iface 1 named 'K530 Pro SMK'")
    p.add_argument("--any-bridge", dest="any_bridge", action="store_true",
                   help="with --hidraw: open that node as the bridge without the identity check")
    p.add_argument("--bt", nargs="?", const="", metavar="NAME",
                   help="also open and grab the Bluetooth HID node (NAME: part of its name)")
    p.add_argument("--dongle-id", metavar="VID:PID", help="the USB dongle's id")
    p.add_argument("--save", action="store_true", help="save --dongle-id in the config file")
    p.add_argument("--force", action="store_true",
                   help="allow dangerous BK3632 commands (cmd 0x03 clear pairings / EMI test)")
    p.add_argument("--no-grab", dest="no_grab", action="store_true",
                   help="allow key-carrying frames without a grabbed wireless node")
    add_subcommands(p)
    return p


def build_line_parser() -> LineParser:
    p = LineParser(prog="", add_help=False)
    add_subcommands(p, line=True)
    return p


def _fix_bt(argv: list[str]) -> list[str]:
    """``--bt listen``: the subcommand is not a NAME."""
    out = []
    for i, tok in enumerate(argv):
        if tok == "--bt" and i + 1 < len(argv) and argv[i + 1] in SUBCOMMANDS:
            tok = "--bt="
        out.append(tok)
    return out


# ------------------------------------------------------------------ output


def _hex(b: bytes) -> str:
    return bytes(b).hex(" ").upper() if b else "(none)"


def format_pins(p: dict) -> str:
    lines = " ".join(f"{n.upper() if n in ('mot', 'cs', 'sck', 'mosi', 'miso', 'ack') else n}"
                     f"={p[n]}" for n in ("mot", "cs", "sck", "mosi", "miso", "ack",
                                          "cable", "charge"))
    pulls = f"pull-ups: MISO {'on' if p['miso_pullup'] else 'off'}, " \
            f"ACK {'on' if p['ack_pullup'] else 'off'}"
    regs = " ".join(f"{r}={p[r]:02X}" for r in PINS_REGS)
    return f"{lines}  K1a={p['k1a']} K1b={p['k1b']}  {pulls}\n{regs}"


def format_config(c: dict) -> str:
    names = {"drive_mode": {v: k for k, v in DRIVE_MODES.items()},
             "idle_mode": {v: k for k, v in IDLE_MODES.items()}}
    return "\n".join(f"{k} = {names.get(k, {}).get(v, v)}" for k, v in c.items())


def _k_span(k_min: int, k_max: int) -> str:
    if k_min == 0xFF:
        return "-"
    if k_min == k_max:
        return f"k={k_min} ({lpd_range_str(k_min)})"
    return f"k={k_min}..{k_max} (low: {lpd_range_str(k_min)}; high: {lpd_range_str(k_max)})"


def format_lpdlog(s) -> str:
    lines = [f"{'running' if s.running else 'stopped'}, {s.count} samples"
             f" (~{s.count * LPDLOG_PERIOD_MS / 1000:.1f} s at ~{LPDLOG_PERIOD_MS} ms each)"
             + (", saturated" if s.count == 0xFFFF else "")]
    if s.count:
        lines.append(f"all:     {_k_span(s.k_min, s.k_max)}")
        lines.append(f"cable 0: {s.count_c0} samples, {_k_span(s.k_min_c0, s.k_max_c0)}")
        lines.append(f"cable 1: {s.count_c1} samples, {_k_span(s.k_min_c1, s.k_max_c1)}")
        p76 = "" if s.last_p76 == 0xFF else f" P7.6={s.last_p76}"
        lines.append(f"last:    mask {s.last_mask:04X} k={s.last_k} cable={s.last_cable}{p76}  "
                     f"{lpd_range_str(s.last_k)}")
        lines.append(f"non-monotonic masks: {s.nonmono}")
    return "\n".join(lines)


def format_buckets(running: int, last_p76: int, buckets) -> str:
    lines = [f"{'running' if running else 'stopped'}; per (cable, P7.6):"]
    for b in buckets:
        mean = "" if b.k_mean is None else f", mean k {b.k_mean:.2f}"
        lines.append(f"cable {b.cable} P7.6 {b.p76}: {b.count} samples, {_k_span(b.k_min, b.k_max)}{mean}")
    lines.append(f"last P7.6: {'-' if last_p76 == 0xFF else last_p76}")
    return "\n".join(lines)


def format_p76(st) -> str:
    out = f"P7.6 mode {st.mode_name}, level {st.level}, cable {st.cable}"
    if st.mode_name == "pulse" or st.done:
        out += (f"; pulse low {st.low * 100} ms, period {st.period * 100 or st.low * 100} ms, "
                f"left {st.count_left or ('endless' if st.mode_name == 'pulse' else 0)}, "
                f"done {st.done}, tick {st.tick}")
    return out


def format_tlog_header(h) -> str:
    fl = " ".join(n for n, v in TLOG_FLAGS.items() if h.flags & v) or "-"
    return (f"{'running' if h.running else 'stopped'}: {h.total} records (ring {h.cap}, "
            f"oldest held {h.oldest}), one per {h.period} ticks (~{h.period / 10:g} s), "
            f"probe {h.probe_ms} ms (blank: {h.mid_ms} / {h.blank_ms} ms), flags {fl}\n"
            f"ticks {h.ticks}, next in {h.next_in}; BT base {h.base:#04x} link {h.link}, "
            f"bursts {h.bursts}, all-ACK bursts {h.acks}")


def format_info(info: dict) -> str:
    lines = [f"code options: {info['code_options'].hex().upper()}"
             f"  (0x1006: {_hex(info['code_options_lo'])} | 0x1100: {_hex(info['code_options_hi'])})"]
    for name in ("part_number", "id_code", "customer_id", "operation_number", "serial_number"):
        lines.append(f"{name}: {_hex(info[name])}")
    lines.append("decoded (bit positions inferred, see protocol.decode_code_options):")
    for k, v in decode_code_options(info["code_options"]).items():
        lines.append(f"  {k}: {v}")
    return "\n".join(lines)


def _key_cmd_in(raw: bytes) -> int | None:
    """A key-carrying cmd in an ``AA n cmd`` at any offset, or None."""
    for i in range(len(raw) - 2):
        if raw[i] == FRAME_MAGIC and raw[i + 2] in KEY_CMDS:
            return raw[i + 2]
    return None


# ----------------------------------------------------------------- session


class Session:
    """One tool run: the bridge (opened on first use, reopened after
    ``DeviceGone``), the optional wireless listener, the open-XFER state."""

    def __init__(self, *, bridge=None, listener_factory=None, scan=None, out=None, err=None,
                 config_dir=None, force=False, no_grab=False, hidraw=None, dongle_id=None,
                 clock=None, sleep=None, any_bridge=False):
        self.bridge = bridge if bridge is not None else Bridge()
        self.listener_factory = listener_factory or Listener
        self.scan = scan or device.scan
        self.out = out or sys.stdout
        self.err = err or sys.stderr
        self.config_dir = config_dir or default_config_dir()
        self.force = force
        self.no_grab = no_grab
        self.hidraw = hidraw
        self.any_bridge = any_bridge
        self.dongle_id = dongle_id
        self.clock = clock or time.monotonic
        self.sleep = sleep or time.sleep
        self.listener = None  # held for the whole session (global --bt, run, repl)
        self._last_node = None
        self.listener_node = None  # the HidNode it was opened on (what it grabbed)
        self.open_xfer = b""  # bytes of the XFER sequence not released yet
        self.keys_sent = False
        self.last_key = None  # (cmd, payload) of the last key-carrying frame sent
        self._warned_xfer = b""
        self._fresh = False  # the bridge was just opened: no request sent yet
        self._line_parser_obj = None

    @property
    def _line_parser(self) -> LineParser:
        """Built on first use: one-shot CLI runs never need it."""
        if self._line_parser_obj is None:
            self._line_parser_obj = build_line_parser()
        return self._line_parser_obj

    # -- output
    def say(self, *parts):
        print(*parts, file=self.out, flush=True)

    def warn(self, msg):
        print(msg, file=self.err, flush=True)

    # -- devices
    def _need_bridge(self):
        if not self.bridge.is_open:
            nodes = self.scan()
            if self.hidraw and self.any_bridge:
                node = next((n for n in nodes if n.path == self.hidraw), None) \
                    or HidNode(self.hidraw, 0, 0, 0, "", None)
                self.warn(f"{self.hidraw}: opened as the bridge without the identity check "
                          "(--any-bridge)")
            elif self.hidraw:
                at = [n for n in nodes if n.path == self.hidraw]
                try:
                    node = device.find_bridge(at)
                except device.NotFound:
                    seen = (f"{at[0].vid:04x}:{at[0].pid:04x} iface {at[0].iface} "
                            f"{at[0].name!r}") if at else "no such hidraw node"
                    raise device.NotFound(
                        f"{self.hidraw} is not the rfbridge ({seen}); the bridge is "
                        f"{device.BRIDGE_VID:04x}:{device.BRIDGE_PID:04x} iface "
                        f"{device.BRIDGE_IFACE} with {device.BRIDGE_NAME!r} in its name. "
                        "Leave out --hidraw to scan, or add --any-bridge to skip this check") \
                        from None
            else:
                node = device.find_bridge(nodes)
            self.open_xfer = b""
            self.bridge.open(node)
            self._fresh = True
        return self.bridge

    def close_bridge(self):
        self.open_xfer = b""
        try:
            self.bridge.close()
        except Exception:
            pass

    def req(self, op, *params) -> bytes:
        bridge = self._need_bridge()
        fresh, self._fresh = self._fresh, False
        try:
            resp = bridge.transact(op, *params, timeout=timeout_for(op, *params))
        except device.Timeout as e:
            # The first request after a (re)plug can time out (seen after the
            # USB disconnect of an RF sleep): send it once more.
            if not fresh or Op(op) in NO_RETRY_OPS:
                raise
            self.warn(f"warning: first request timed out ({e}); sending it once more")
            resp = bridge.transact(op, *params, timeout=timeout_for(op, *params))
        if resp.status != Status.OK:
            st = getattr(resp.status, "name", f"status {resp.status}")
            why = _STATUS_HELP.get(resp.status, "unexpected status")
            raise RequestFailed(f"{Op(op).name} {list(params)}: firmware answered {st} ({why})",
                                resp)
        return resp.data

    def load(self, data: bytes):
        self._need_bridge().load(data)

    def _rx(self, data: bytes, head: int, count: int) -> bytes:
        rx = bytes(data[head:head + count])
        if len(rx) < count:
            more = self.req(Op.RXREAD, len(rx))
            rx += bytes(more[:count - len(rx)])
        return rx

    def _dongle(self) -> str:
        vid_pid = self.dongle_id or load_config(self.config_dir).get("dongle_id")
        if not vid_pid:
            raise UsageError("no dongle id: pass --dongle-id VID:PID "
                             "(add --save to remember it)")
        return vid_pid

    def wireless_node(self, sel) -> HidNode:
        kind, arg = sel
        nodes = self.scan()
        if kind == "hidraw":
            return next((n for n in nodes if n.path == arg), None) or HidNode(arg, 0, 0, 0, "", None)
        if kind == "bt":
            return device.find_bt(nodes, arg or None)
        return device.find_dongle(nodes, self._dongle())

    def open_listener(self, sel):
        """Open a listener (grabbed unless --no-grab). GrabFailed propagates."""
        node = self.wireless_node(sel)
        self._last_node = node
        lis = self.listener_factory()
        lis.open(node, grab=not self.no_grab)
        if not self.no_grab and not lis.grabbed:
            self.warn(f"{node.path}: no evdev node found to grab; key-carrying frames stay "
                      "refused, and keys sent may type on this host")
        return lis

    def hold_listener(self, sel) -> None:
        """Open the session listener; a failed grab is a warning, not an error."""
        try:
            self.listener = self.open_listener(sel)
            self.listener_node = self._last_node
        except device.GrabFailed as e:
            self.warn(f"warning: {e}; key-carrying frames are refused")
            self.listener = None

    def adopt_listener(self, listener) -> None:
        """Use a listener opened elsewhere; its node is looked up by path."""
        self.listener = listener
        self.listener_node = None
        if listener is not None and getattr(listener, "path", None):
            self.listener_node = next(
                (n for n in self.scan() if n.path == listener.path), None)

    def drop_listener(self, why: str) -> None:
        """Close the session listener (releases any grab) and warn."""
        lis, self.listener, self.listener_node = self.listener, None, None
        if lis is not None:
            try:
                lis.close()
            except Exception:
                pass
            self.warn(f"warning: wireless listener closed: {why}; key-carrying frames "
                      "are refused until it is reopened")

    def listener_gone(self, exc: BaseException) -> bool:
        """True (and the listener dropped) if ``exc`` came from the listener."""
        lis = self.listener
        if lis is not None and getattr(lis, "path", None) and str(exc).startswith(lis.path):
            self.drop_listener(str(exc))
            return True
        return False

    def grab_intact(self) -> str | None:
        """None if the session listener still grabs every event node of its
        device, else why not. Re-scans sysfs: a node that vanished, or a new
        event node (a re-paired BT device), means keys could reach the desktop."""
        lis = self.listener
        if lis is None or not lis.grabbed:
            return "no grabbed wireless node is open"
        base = self.listener_node
        if base is None:
            return f"{lis.path}: unknown device, its grab cannot be checked"
        cur = next((n for n in self.scan() if n.path == base.path
                    and (n.bus, n.vid, n.pid) == (base.bus, base.vid, base.pid)), None)
        if cur is None:
            return f"{base.path} ({base.name!r}) is gone"
        grabbed = set(base.event_nodes) | set(base.grab_nodes)
        now = set(cur.event_nodes) | set(cur.grab_nodes)
        if grabbed - now:
            return f"grabbed event node(s) gone: {', '.join(sorted(grabbed - now))}"
        if now - grabbed:
            return f"new event node(s) not grabbed: {', '.join(sorted(now - grabbed))}"
        return None

    def release_keys(self) -> None:
        """If the last key-carrying frame sent held a key, send the empty
        report of the same cmd (same length; key-report keeps its flag byte
        set, as rf_send_kro_report sends an empty report). Only while the
        bridge is still open: it never reopens a device for this. The
        dangerous-frame check still runs; the grab check does not, because an
        empty report types nothing."""
        last, self.last_key = self.last_key, None
        if last is None or not self.bridge.is_open:
            return
        cmd_no, payload = last
        held = [b for i, b in enumerate(payload) if not (cmd_no == 0x02 and i == KEY_FLAG_INDEX)]
        if not any(held):
            return
        empty = bytearray(len(payload))
        if cmd_no == 0x02 and len(payload) > KEY_FLAG_INDEX:
            empty[KEY_FLAG_INDEX] = 1
        empty = bytes(empty)
        try:
            self._check_wire(f"key release (cmd {cmd_no:#04x})", build_frame(cmd_no, empty),
                             force=False, no_grab=True, staged=(cmd_no, empty))
            staged = bytes([cmd_no]) + empty
            self.load(staged)
            self.req(Op.FRAME, len(staged))
            self.open_xfer = b""
            self.warn(f"released held keys: sent an empty cmd {cmd_no:#04x} report")
        except (Refused, DeviceError, OSError) as e:
            self.warn(f"warning: could not release held keys (cmd {cmd_no:#04x}): {e}")

    def warn_open_xfer(self) -> None:
        """Warn once per open XFER sequence that the link lines stay asserted."""
        if self.open_xfer and self.open_xfer != self._warned_xfer and self.bridge.is_open:
            self._warned_xfer = self.open_xfer
            self.warn(OPEN_XFER_MSG)

    def close(self):
        try:
            self.release_keys()
            self.warn_open_xfer()
        except Exception as e:  # never keep the grab because of a failed release
            self.warn(f"warning: {e}")
        try:
            if self.listener is not None:
                if self.keys_sent:
                    self._drain()
                self.listener.close()
        finally:
            self.listener = None
            self.listener_node = None
            self.close_bridge()

    def _drain(self):
        """Show what the wireless side sent after a key frame, before the ungrab."""
        deadline = self.clock() + DRAIN_S
        while (left := deadline - self.clock()) > 0:
            try:
                r = self.listener.read(left)
            except DeviceError as e:
                self.listener_gone(e)
                return
            if r is None:
                return
            self.say(f"wireless: {_hex(r[1])}")

    # -- checks
    def _check_wire(self, label: str, raw: bytes, force: bool, no_grab: bool,
                    staged: tuple[int, bytes] | None = None, continues: bool = False):
        """Refuse dangerous bytes and key frames before anything is sent.

        ``raw``: the bytes this op clocks out. They follow the open XFER
        sequence (CS still asserted), so the check runs on both together.
        ``continues``: the lines stay asserted after this op (xfer without
        --release), so a frame start at the very end is refused too: the
        next xfer could complete a dangerous command."""
        stream = self.open_xfer + raw
        # Zero padding completes a trailing partial prefix harmlessly, so this
        # finds only whole dangerous frames.
        reason = (dangerous_staged(*staged) if staged else None) \
            or dangerous_reason(stream + b"\0\0\0")
        if reason is None and continues and dangerous_reason(stream):
            reason = PARTIAL_FRAME_MSG
        if reason and not force:
            raise Refused(f"refused: {label}: {reason}")
        key = staged[0] if staged and carries_keys(staged[0]) else _key_cmd_in(stream)
        if key is not None and not no_grab:
            why = self.grab_intact()
            if why is not None:
                if self.listener is not None:
                    self.drop_listener(why)
                raise Refused(
                    f"refused: {label}: cmd {key:#04x} carries key data and would type on the "
                    f"paired host ({why}). Open the wireless side with a grab "
                    "(--bt / run|repl --bt, --dongle, --hidraw) or pass --no-grab")
        if key is not None:
            self.keys_sent = True

    def _resolve(self, tokens: list[str], force: bool) -> tuple[str, int, bytes]:
        """NAME|CMD [HEX…] -> (label, cmd, payload)."""
        name, hex_tokens = tokens[0], tokens[1:]
        entry = lookup(name)
        if entry is None:
            try:
                cmd_no = int(name, 0)
            except ValueError:
                raise UsageError(f"unknown BK3632 command {name!r}; known: "
                                 + ", ".join(c.name for c in COMMANDS)) from None
            if not 0 <= cmd_no <= 0xFF:
                raise UsageError(f"cmd must be 0..255, got {name}")
        else:
            cmd_no = entry.cmd
        label = name if entry is None or entry.name == name.lower() else f"{name} ({entry.name})"
        label = f"{label} (cmd {cmd_no:#04x})"
        if hex_tokens:
            payload = parse_hex(hex_tokens)
        elif entry is not None and entry.default_payload is not None:
            payload = entry.default_payload
        elif entry is not None and entry.dangerous and not force:
            raise Refused(f"refused: {label}: no payload given ({entry.payload_hint}); "
                          f"{entry.meaning}: give the payload, and --force for those")
        elif entry is not None:
            raise UsageError(f"{entry.name} needs a payload: {entry.payload_hint}")
        else:
            payload = b""
        if 1 + len(payload) > FRAME_N_MAX:
            raise UsageError(f"payload too long: {len(payload)} bytes, at most {FRAME_N_MAX - 1}")
        return label, cmd_no, payload

    # -- execution
    def execute(self, argv: list[str]) -> int:
        """Parse and run one command line (REPL / script form)."""
        return self.execute_msg(argv)[0]

    def execute_msg(self, argv: list[str]) -> tuple[int, str]:
        try:
            args = self.parse_line(argv)
        except UsageError as e:
            self.warn(str(e))
            return 2, str(e)
        return self.dispatch(args)

    def parse_line(self, argv: list[str]) -> argparse.Namespace:
        try:
            args = self._line_parser.parse_args(argv)
        except SystemExit as e:  # --help in a line
            raise UsageError("") from e
        if args.command is None:
            raise UsageError("no command")
        return args

    def dispatch(self, args) -> tuple[int, str]:
        """Run parsed args; map every failure to (exit code, message)."""
        handler = getattr(self, "cmd_" + args.command)
        try:
            return handler(args) or 0, ""
        except (Refused, UsageError) as e:
            self.warn(str(e))
            return 2, str(e)
        except DeviceGone as e:
            if not self.listener_gone(e):
                self.close_bridge()
            msg = f"error: {e}"
            self.warn(msg)
            return 1, msg
        except (DeviceError, ValueError, OSError) as e:
            msg = f"error: {e}"
            self.warn(msg)
            return 1, msg

    def _flags(self, args) -> tuple[bool, bool]:
        return (self.force or getattr(args, "force", False),
                self.no_grab or getattr(args, "no_grab", False))

    # -- commands
    def cmd_ping(self, args):
        data = self.req(Op.PING)
        magic = bytes(data[2:5]).decode("ascii", "replace")
        self.say(f"rfbridge protocol version {data[0]}, txbuf {data[1]} bytes, magic {magic!r}")

    def cmd_pins(self, args):
        self.say(format_pins(decode_pins(self.req(Op.PINS))))

    def cmd_pullup(self, args):
        data = self.req(Op.PULLUP, PULLS[args.line], 1 if args.state == "on" else 0)
        self.say(format_pins(decode_pins(data)))

    def cmd_drive(self, args):
        data = self.req(Op.DRIVE, LINES[args.line], 1 if args.level == "high" else 0)
        self.open_xfer = b""
        self.say(format_pins(decode_pins(data)))

    def cmd_config(self, args):
        sets = []
        for s in args.settings:
            key, sep, value = s.partition("=")
            key = key.strip().lower()
            if not sep or key not in CONFIG_KEYS:
                raise UsageError(f"config: expected KEY=VALUE with KEY in "
                                 f"{', '.join(CONFIG_KEYS)}, got {s!r}")
            names = {"drive_mode": DRIVE_MODES, "idle_mode": IDLE_MODES}.get(key, {})
            v = names[value] if value in names else _int(value, key)
            if not 0 <= v <= 0xFFFF:
                raise UsageError(f"config: {key} value out of range: {value}")
            sets.append((CONFIG_KEYS[key], v))
        data = None
        for k, v in sets:
            data = self.req(Op.CONFIG, k, v & 0xFF, v >> 8)
        if data is None:
            data = self.req(Op.CONFIG, CFG_READ)
        self.say(format_config(decode_config(data)))

    def cmd_xfer(self, args):
        force, no_grab = self._flags(args)
        raw = parse_hex(args.hex)
        if not 1 <= len(raw) <= BUF_SIZE:
            raise UsageError(f"xfer: 1..{BUF_SIZE} bytes, got {len(raw)}")
        flags = ((XFER_MOT if args.mot else 0) | (XFER_CS if args.cs else 0)
                 | (XFER_RELEASE if args.release else 0) | (XFER_CRITICAL if args.critical else 0))
        assert flags <= 0x0F
        self._check_wire("xfer", raw, force, no_grab, continues=not args.release)
        self.load(raw)
        data = self.req(Op.XFER, len(raw), flags)
        self.open_xfer = b"" if args.release else self.open_xfer + raw
        rx = self._rx(data, 2, len(raw))
        self.say(f"sent {_hex(raw)}  ACK before={data[0]} after={data[1]}"
                 + ("" if args.release else "  (lines held: the next xfer continues)"))
        self.say(f"MISO {_hex(rx)}")

    def cmd_frame(self, args):
        force, no_grab = self._flags(args)
        label, cmd_no, payload = self._resolve([args.cmd, *args.payload], force)
        frame = build_frame(cmd_no, payload)
        self._check_wire(f"frame {label}", frame, force, no_grab, staged=(cmd_no, payload))
        staged = bytes([cmd_no]) + payload
        if carries_keys(cmd_no):
            self.last_key = (cmd_no, payload)  # before sending: a timeout may still have sent it
        self.load(staged)
        data = self.req(Op.FRAME, len(staged))
        self.open_xfer = b""
        rx = self._rx(data, 4, data[2])
        self.say(f"sent {_hex(frame)}")
        self.say(f"ACK before={data[1]} toggled={data[0]}  frame_len={data[2]} chk={data[3]:02X}")
        self.say(f"MISO {_hex(rx)}")

    def cmd_recv(self, args):
        force, no_grab = self._flags(args)
        if not 1 <= args.count <= BUF_SIZE:
            raise UsageError(f"recv: N must be 1..{BUF_SIZE}, got {args.count}")
        flags, n = 0, 0
        if args.query:
            label, cmd_no, payload = self._resolve(args.query, force)
            frame = build_frame(cmd_no, payload)
            self._check_wire(f"recv --query {label}", frame + b"\xff" * args.count, force,
                             no_grab, staged=(cmd_no, payload))
            staged = bytes([cmd_no]) + payload
            if carries_keys(cmd_no):
                self.last_key = (cmd_no, payload)
            self.load(staged)
            flags, n = RECV_SEND_FRAME, len(staged)
        else:
            self._check_wire("recv", b"\xff" * args.count, force, no_grab)
        assert flags <= 0x01
        data = self.req(Op.RECV, args.count, flags, n)
        self.open_xfer = b""
        self.say(f"MISO {_hex(self._rx(data, 1, data[0]))}")

    def cmd_watch(self, args):
        if not 1 <= args.ms <= WATCH_MS_MAX:
            raise UsageError(f"watch: MS must be 1..{WATCH_MS_MAX}, got {args.ms}")
        lines = args.lines or list(WATCH_LINES)
        mask = 0
        for ln in lines:
            mask |= WATCH_MASK[ln]
        data = self.req(Op.WATCH, args.ms & 0xFF, args.ms >> 8, mask)
        w = decode_watch(data, mask)
        watched = [ln for ln in WATCH_LINES if mask & WATCH_MASK[ln]]
        self.say("first levels: " + " ".join(f"{k}={v}" for k, v in w.first_levels.items()))
        self.say("edges: " + ", ".join(
            f"{ln} {'≥ ' if w.edges_saturated[ln] else ''}{w.edges[ln]}" for ln in watched))
        for ev in w.events:
            self.say(f"  {ev.time_str():>12}  {ev.line}")
        if not w.events:
            self.say("  (no edges)")

    def cmd_lpd(self, args):
        r = decode_lpd(self.req(Op.LPD))
        self.say(f"mask {r.mask:04X}  k={r.k}  cable={r.cable}  {lpd_range_str(r.k)}"
                 + ("" if lpd_monotonic(r.mask) else "  (levels disagree: not monotonic)"))

    def cmd_lpdlog(self, args):
        data = self.req(Op.LPDLOG, LPDLOG_ACTIONS[args.action])
        if args.action == "buckets":
            self.say(format_buckets(*decode_lpdlog_buckets(data)))
        else:
            self.say(format_lpdlog(decode_lpdlog(data)))

    def cmd_p76(self, args):
        mode = P76_MODES[args.mode]
        params = [mode]
        if args.mode == "pulse":
            if args.low_ms is None:
                raise UsageError("p76 pulse: give LOW_MS")
            low = round(args.low_ms / 100)
            period = 0 if args.every is None else round(args.every / 100)
            if not 1 <= low <= 255 or (period and not low < period <= 255):
                raise UsageError("p76 pulse: LOW_MS 100..25500, --every > LOW_MS and at most 25500 "
                                 "(100 ms ticks)")
            count = 1 if not period else args.count
            if not 0 <= count <= 255:
                raise UsageError("p76 pulse: --count 0..255")
            if not period and args.count not in (0, 1):
                raise UsageError("p76 pulse: --count needs --every")
            params += [low, period, count]
        elif args.low_ms is not None or args.every is not None:
            raise UsageError("p76: LOW_MS and --every are for 'pulse' only")
        if args.mode == "low":
            self.warn("warning: P7.6 stays 0 until you change it (no auto-restore); "
                      "use 'p76 pulse' for a self-ending test")
        self.say(format_p76(decode_p76(self.req(Op.P76, *params))))

    def cmd_tlog(self, args):
        from . import telemetry as tm

        a = args.action
        if a == "start":
            period = round(args.period * 10)
            if not 1 <= period <= 0xFFFF or not 0 <= args.probe <= TLOG_PROBE_MAX:
                raise UsageError(f"tlog start: --period 0.1..6553.5 s, --probe 0..{TLOG_PROBE_MAX} ms")
            if not 0 <= args.mid <= args.blank <= TLOG_BLANK_MAX:
                raise UsageError(f"tlog start: 0 <= --mid <= --blank <= {TLOG_BLANK_MAX} ms")
            self.req(Op.TLOG, TLOG_ACTIONS["probecfg"], args.blank & 0xFF, args.blank >> 8,
                     args.mid & 0xFF, args.mid >> 8)
            flags = 0
            for name, v in TLOG_FLAGS.items():
                if getattr(args, "tf_" + name):
                    flags |= v
            h = decode_tlog_header(self.req(Op.TLOG, TLOG_ACTIONS["start"], period & 0xFF,
                                            period >> 8, args.probe, flags))
            self.say(format_tlog_header(h))
            st = tm.save_state(tm.out_dir(), time.time(), period)
            self.warn(f"start time saved in {st}")
        elif a == "btcfg":
            if not TLOG_BASE_MIN <= args.base <= TLOG_BASE_MAX or not 1 <= args.link <= 3:
                raise UsageError(f"tlog btcfg: --base {TLOG_BASE_MIN:#04x}..{TLOG_BASE_MAX:#04x}, --link 1..3")
            self.say(format_tlog_header(decode_tlog_header(
                self.req(Op.TLOG, TLOG_ACTIONS["btcfg"], args.base, args.link))))
        elif a == "dump":
            h = decode_tlog_header(self.req(Op.TLOG, TLOG_ACTIONS["read"]))
            now = time.time()
            self.say(format_tlog_header(h))
            recs, seq = [], h.oldest
            while seq < h.total:
                got = decode_tlog_records(self.req(Op.TLOG, TLOG_ACTIONS["records"], seq & 0xFF, seq >> 8))
                if not got:
                    break
                recs += got
                seq = got[-1].seq + 1
            times, _, how = tm.estimate_times(h, recs, now, tm.load_state(tm.out_dir()),
                                              calibrate=args.calibrate)
            self.say(f"times: {how}")
            for r, t in zip(recs, times):
                self.say(tm.format_record(r, tm.iso(t)))
            path = Path(args.csv) if args.csv else \
                tm.out_dir() / f"tlog-{time.strftime('%Y%m%d-%H%M%S')}.csv"
            tm.write_csv(path, [tm.record_row(r, est_time=tm.iso(t)) for r, t in zip(recs, times)])
            self.warn(f"{len(recs)} records -> {path}")
        else:
            self.say(format_tlog_header(decode_tlog_header(self.req(Op.TLOG, TLOG_ACTIONS[a]))))

    def cmd_leds(self, args):
        if not 0 <= args.brightness <= 255:
            raise UsageError("leds: brightness 0..255")
        d = self.req(Op.LEDS, 1 if args.state == "on" else 0, args.brightness)
        clamp = " (clamped by the firmware)" if args.state == "on" and d[1] != args.brightness else ""
        self.say(f"LED drain {'on' if d[0] else 'off'}, brightness {d[1]}{clamp}, tick {'on' if d[2] else 'off'}")

    def cmd_telemetry(self, args):
        from . import telemetry as tm

        path = Path(args.csv) if args.csv else tm.out_dir() / f"telemetry-{time.strftime('%Y%m%d')}.csv"
        return tm.listen(self, args.name or tm.BT_NAME_DEFAULT, args.base, path, args.seconds)

    # -- sleep tests
    def _slog(self, text: str) -> None:
        """Say ``text`` and append it to the sleep log with the host time."""
        from . import sleeplog as sl

        self.say(text)
        try:
            sl.log_line(text)
        except OSError as e:
            self.warn(f"warning: sleep log not written: {e}")

    def _sleep_req(self, action: str, *params) -> bytes:
        return self.req(Op.SLEEP, SLEEP_ACTIONS[action], *params)

    def cmd_sleep(self, args):
        from . import sleeplog as sl

        a = args.sleep_action
        if a == "now-rf":
            if not 0 <= args.ms <= SLEEP_DELAY_MAX:
                raise UsageError(f"sleep now-rf: MS must be 0..{SLEEP_DELAY_MAX}, got {args.ms}")
            data = self._sleep_req("now_rf", args.ms & 0xFF, args.ms >> 8)
            self.close_bridge()  # the keyboard leaves USB: the next command rescans
            sl.save_trigger("now-rf", args.ms)
            self._slog(f"sleep now-rf {args.ms}: {sl.format_state(decode_sleep_state(data))}")
            self.warn("the keyboard drops off USB for the RF sleep and comes back after the "
                      "wake; the next command finds it again")
        elif a == "count":
            st = decode_sleep_state(self._sleep_req("count"))
            if args.seconds is None:
                self._slog(f"sleep count: {sl.format_state(st)}")
                return
            if args.seconds < 0:
                raise UsageError("sleep count: --seconds must be >= 0")
            self._slog(f"sleep count: started, reading in {args.seconds:g} s")
            self.sleep(args.seconds)
            st = decode_sleep_state(self._sleep_req("read"))
            stamps = [t * SLEEP_TICK_MS for t in st.stamps]
            gaps = [b - a for a, b in zip(stamps, stamps[1:])]
            mean = f"{sum(gaps) / len(gaps):.1f} ms" if gaps else "-"
            self._slog(f"sleep count {st.susp_irqs} in {args.seconds:g} s; stamps (ms): "
                       f"{' '.join(map(str, stamps)) or '-'}; mean spacing {mean}")
        elif a == "config":
            sets = []
            for item in args.settings:
                key, sep, value = item.partition("=")
                key, value = key.strip().lower(), value.strip().lower()
                if not sep or key not in SLEEP_CFG_KEYS:
                    raise UsageError(f"sleep config: expected KEY=VALUE with KEY in "
                                     f"{', '.join(SLEEP_CFG_KEYS)}, got {item!r}")
                names = SLEEP_CFG_VALUES[key]
                if value not in names:
                    raise UsageError(f"sleep config: {key} takes {'|'.join(names)}, got {value!r}")
                sets.append((SLEEP_CFG_KEYS[key], names[value]))
            data = None
            for k, v in sets:
                data = self._sleep_req("config", k, v)
            if data is None:
                data = self._sleep_req("config", SLEEP_CFG_READ, 0)
            self._slog(f"sleep config {' '.join(args.settings)}".rstrip() + ":\n"
                       + sl.format_cfg(decode_sleep_cfg(data)))
        elif a == "log":
            st = decode_sleep_state(self._sleep_req("read"))
            host_now = time.time()
            total, held, _, rec = decode_sleep_log(self._sleep_req("log", 0))
            if not held:
                self._slog(f"sleep log: no record held (total {total})")
                return
            lines = [f"sleep log: {held} held, total {total}"]
            for i in range(0 if args.all else held - 1, held):
                if i:
                    rec = decode_sleep_log(self._sleep_req("log", i))[3]
                if rec is None:
                    break
                lines.append(sl.format_record(rec))
                if i == held - 1:
                    lines.append(sl.estimate(rec, st, host_now, sl.load_trigger()))
            self._slog("\n".join(lines))
        else:
            action = a.replace("-", "_")
            self._slog(f"sleep {a}: {sl.format_state(decode_sleep_state(self._sleep_req(action)))}")

    def _usb_dir(self) -> str:
        from . import sleeplog as sl

        path = self.hidraw or device.find_bridge(self.scan()).path
        return sl.usb_dir(path)

    def cmd_autosuspend(self, args):
        from . import sleeplog as sl

        a = args.as_action
        udir = self._usb_dir()
        if a == "on":
            if not 0 <= args.delay_ms <= 600000:
                raise UsageError("autosuspend on: --delay-ms 0..600000")
            self.close_bridge()  # an open hidraw node may hold the device awake
            sl.autosuspend_on(udir, args.delay_ms, args.wakeup)
            sl.save_trigger("autosuspend", args.delay_ms)
            self._slog(f"autosuspend on: delay {args.delay_ms} ms, wakeup {args.wakeup}, "
                       f"control auto ({udir})")
        elif a == "off":
            sl.autosuspend_off(udir)
            self._slog(f"autosuspend off: control on ({udir})")
        elif a == "status":
            p = sl.read_power(udir)
            self.say(f"{udir}\n" + "\n".join(f"{k} {v}" for k, v in p.items()))
        elif a == "watch":
            self.close_bridge()
            n = sl.watch(udir, args.seconds, say=self.say, clock=self.clock, sleep=self.sleep)
            self._slog(f"autosuspend watch: {n} changes in {args.seconds:g} s")
        else:
            return self._cycle(udir, args.count, args.suspended_ms)

    def _cycle(self, udir: str, count: int, suspended_ms: int) -> int:
        from . import sleeplog as sl

        if count < 1 or suspended_ms < 0:
            raise UsageError("autosuspend cycle: --count >= 1, --suspended-ms >= 0")
        delay = 2000
        st = decode_sleep_state(self._sleep_req("read"))
        if st.arm != SLEEP_ARM["usbon"]:
            self.warn(f"warning: sleep arm is {st.arm_name}, not usbon: run 'sleep arm-usb' "
                      "first, or no USB sleep (and no record) follows a suspend")
        passes = fails = 0
        for i in range(1, count + 1):
            why = None
            try:
                total0 = decode_sleep_log(self._sleep_req("log", 0))[0]
                self.close_bridge()
                sl.save_trigger("autosuspend", delay)
                sl.autosuspend_on(udir, delay, "enabled")
                if not sl.wait_status(udir, "suspended", delay / 1000 + SLEEP_CYCLE_SUSPEND_S,
                                      self.clock, self.sleep):
                    why = "never suspended"
                else:
                    self.sleep(suspended_ms / 1000)
                sl.autosuspend_off(udir)
                if not sl.wait_status(udir, "active", SLEEP_CYCLE_RESUME_S, self.clock,
                                      self.sleep):
                    why = why or "never active again"
                if why is None:
                    rec, end = None, self.clock() + SLEEP_CYCLE_RECORD_S
                    while True:
                        total, held, _, _ = decode_sleep_log(self._sleep_req("log", 0))
                        if total != total0 and held:
                            rec = decode_sleep_log(self._sleep_req("log", held - 1))[3]
                            break
                        if self.clock() >= end:
                            break
                        self.sleep(0.2)
                    if rec is None:
                        why = "no new wake record"
                    elif not rec.wake & POWER_WAKE_USB_RESUME:
                        why = f"wake {rec.wake_names}, not USB_RESUME (seq {rec.seq})"
                    else:
                        detail = f"seq {rec.seq} wake {rec.wake_names}"
            except (DeviceError, OSError, ValueError) as e:
                self.close_bridge()
                why = f"error: {e}"
                try:
                    sl.autosuspend_off(udir)
                except OSError:
                    pass
            if why is None:
                passes += 1
                self._slog(f"autosuspend cycle {i}/{count}: pass ({detail})")
            else:
                fails += 1
                self._slog(f"autosuspend cycle {i}/{count}: FAIL ({why})")
        self._slog(f"autosuspend cycle: pass {passes} / fail {fails}")
        return 1 if fails else 0

    def cmd_usbreset(self, args):
        from . import sleeplog as sl

        udir = self._usb_dir()
        self.close_bridge()
        path = sl.usb_reset(udir)
        self._slog(f"usbreset: USBDEVFS_RESET sent to {path}")

    def cmd_info(self, args):
        info = decode_info(self.req(Op.INFO))
        self.say(format_info(info))

    def cmd_misotest(self, args):
        from . import misotest

        result = misotest.run(self._need_bridge(), sleep=self.sleep)
        self.open_xfer = b""  # its FRAME/RECV released the lines
        self.say(misotest.format_report(result))

    def _selection(self, args):
        if getattr(args, "w_bt", None) is not None:
            return ("bt", args.w_bt)
        if getattr(args, "w_dongle", False):
            return ("dongle", None)
        if getattr(args, "w_hidraw", None):
            return ("hidraw", args.w_hidraw)
        return None

    def cmd_listen(self, args):
        sel = self._selection(args)
        own = sel is not None or self.listener is None
        if sel is None and self.listener is None:
            raise UsageError("listen: pick the wireless side: --bt [NAME], --dongle "
                             "or --hidraw PATH")
        try:
            lis = self.open_listener(sel) if own else self.listener
        except device.GrabFailed as e:
            hint = "" if "--no-grab" in str(e) else \
                "; pass --no-grab to listen without a grab (keys sent then type on this host)"
            raise device.GrabFailed(f"{e}{hint}") from e
        try:
            grab = "grabbed" if lis.grabbed else "not grabbed"
            self.warn(f"listening on {lis.path} ({grab}); Ctrl-C stops")
            t0 = self.clock()
            try:
                while True:
                    r = lis.read(LISTEN_POLL_S)
                    if r is None:
                        continue
                    t, data = r
                    self.say(f"{t - t0:10.3f} s  {_hex(data)}")
            except KeyboardInterrupt:
                self.warn("stopped")
        finally:
            if own:
                lis.close()

    def _hold_for(self, args):
        sel = self._selection(args)
        if sel is not None:
            if self.listener is not None:
                self.listener.close()
                self.listener = None
            self.hold_listener(sel)

    def cmd_run(self, args):
        from . import script

        with open(args.script) as f:
            lines = f.read().splitlines()
        self._hold_for(args)
        results = script.run(lines, None, self.listener, session=self)
        failed = [r for r in results if not r.ok]
        if failed:
            r = failed[0]
            self.warn(f"{args.script}:{r.lineno}: {r.line.strip()}: failed")
            return r.code or 1
        self.warn(f"{args.script}: {len(results)} steps OK")
        return 0

    def cmd_repl(self, args):
        self._hold_for(args)
        Repl(self).run()


# -------------------------------------------------------------------- repl


class Repl(cmd.Cmd):
    """Each line goes through the same argparse subcommands."""

    prompt = "rfbridge> "
    intro = "rfbridge REPL: the CLI commands without 'rfbridge'; help, quit. Ctrl-D exits."

    def __init__(self, session: Session, history_file: str | None = "default"):
        super().__init__(stdout=session.out)
        self.session = session
        if history_file == "default":
            history_file = os.path.join(session.config_dir, "history")
        self.history_file = history_file
        self._readline = None

    def preloop(self):
        if not self.history_file or self._readline is not None:
            return
        try:
            import readline
        except ImportError:
            return
        self._readline = readline
        try:
            readline.read_history_file(self.history_file)
        except OSError:
            pass

    def postloop(self):
        if self._readline and self.history_file:
            try:
                os.makedirs(os.path.dirname(self.history_file), exist_ok=True)
                self._readline.set_history_length(1000)
                self._readline.write_history_file(self.history_file)
            except OSError as e:
                self.session.warn(f"history not saved: {e}")

    def run(self):
        while True:
            try:
                self.cmdloop()
                return
            except KeyboardInterrupt:
                self.session.say("^C")
                self.intro = None

    def emptyline(self):
        return False

    def onecmd(self, line: str) -> bool:
        line = line.strip()
        if not line or line.startswith("#"):
            return False
        if line == "EOF":
            self.session.say("")
            self.session.warn_open_xfer()
            return True
        try:
            tokens = shlex.split(line)
        except ValueError as e:
            self.session.warn(f"error: {e}")
            return False
        head = tokens[0]
        if head in ("quit", "exit", "q"):
            self.session.warn_open_xfer()
            return True
        if head in ("help", "?"):
            self._help(tokens[1:])
            return False
        if head == "repl":
            self.session.warn("already in the REPL")
            return False
        try:
            self.session.execute(tokens)
        except SystemExit:  # argparse must never end the REPL
            pass
        return False

    def _help(self, topic):
        parser = self.session._line_parser
        if topic:
            try:
                parser.parse_args([topic[0], "--help"])
            except (SystemExit, UsageError):
                pass
            return
        self.session.say("commands: " + ", ".join(c for c in SUBCOMMANDS if c != "repl")
                         + "; help COMMAND; quit")


# -------------------------------------------------------------------- main


def main(argv=None, *, bridge=None, listener_factory=None, scan=None, out=None, err=None,
         config_dir=None, clock=None, sleep=None) -> int:
    argv = _fix_bt(list(sys.argv[1:] if argv is None else argv))
    parser = build_parser()
    args = parser.parse_args(argv)
    err = err or sys.stderr
    try:
        dongle_id = check_vid_pid(args.dongle_id) if args.dongle_id else None
        if args.any_bridge and not args.hidraw:
            raise UsageError("--any-bridge needs --hidraw PATH (the node to use as the bridge)")
    except UsageError as e:
        print(e, file=err)
        return 2
    s = Session(bridge=bridge, listener_factory=listener_factory, scan=scan, out=out, err=err,
                config_dir=config_dir, force=args.force, no_grab=args.no_grab,
                hidraw=args.hidraw, dongle_id=dongle_id, clock=clock, sleep=sleep,
                any_bridge=args.any_bridge)
    try:
        if args.save:
            if not dongle_id:
                s.warn("--save needs --dongle-id VID:PID")
                return 2
            cfg = load_config(s.config_dir)
            cfg["dongle_id"] = dongle_id
            s.warn(f"saved dongle id {dongle_id} in {save_config(s.config_dir, cfg)}")
        if args.command is None:
            if args.save:
                return 0
            parser.print_usage(err)
            return 2
        if args.bt is not None:
            if args.command in WIRELESS_CMDS and s._selection(args) is None:
                args.w_bt = args.bt  # the global --bt is their wireless side
            elif args.command not in WIRELESS_CMDS:
                try:
                    s.hold_listener(("bt", args.bt))
                except (DeviceError, OSError) as e:
                    s.warn(f"error: {e}")
                    return 1
        code, _ = s.dispatch(args)
        return code
    except KeyboardInterrupt:
        s.warn("interrupted")
        return 130
    finally:
        s.close()


if __name__ == "__main__":
    sys.exit(main())

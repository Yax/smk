"""Sleep tests on the host side: the log file, the trigger state file, the
USB runtime-PM (autosuspend) sysfs of the bridge, and the usbfs reset.

Files go to the output directory (``telemetry.out_dir()``):
``sleep-<date>.log`` (every sleep / autosuspend line with the host time) and
``sleep-state.json`` (host time of the last sleep trigger: ``sleep now-rf``
or ``autosuspend on``).

The sysfs root is ``$RFBRIDGE_SYSFS_ROOT`` (default ``/sys``), so the tests
run on a temp tree. Writes under ``power/`` need root (sudo).
"""

from __future__ import annotations

import datetime as _dt
import errno
import fcntl
import json
import os
import time
from pathlib import Path

from . import device
from .protocol import SLEEP_TICK_MS, SleepRecord, SleepState, sleep_cfg_value_name, unpack_sleep_cfg
from .telemetry import _mkdir, _own, out_dir

BRIDGE_USB_VENDOR = f"{device.BRIDGE_VID:04x}"
POWER_FILES = ("control", "runtime_status", "wakeup", "autosuspend_delay_ms",
               "runtime_suspended_time")
WATCH_POLL_S = 0.1
KMSG = "/dev/kmsg"


# ------------------------------------------------------------------ files


def _iso(t: float) -> str:
    return _dt.datetime.fromtimestamp(t).isoformat(timespec="milliseconds")


def log_path(d: Path | None = None, t: float | None = None) -> Path:
    t = time.time() if t is None else t
    return (d or out_dir()) / f"sleep-{_dt.datetime.fromtimestamp(t).strftime('%Y%m%d')}.log"


def log_line(text: str, d: Path | None = None, t: float | None = None) -> Path:
    """Append ``<host time> <text>`` (each line of text) to sleep-<date>.log."""
    t = time.time() if t is None else t
    p = log_path(d, t)
    _mkdir(p.parent)
    new = not p.exists()
    with open(p, "a") as f:
        for line in text.splitlines() or [""]:
            f.write(f"{_iso(t)} {line}\n")
    if new:
        _own(p)
    return p


def save_trigger(trigger: str, delay_ms: int, d: Path | None = None,
                 t: float | None = None) -> Path:
    """Remember when a sleep was asked for. The sleep should start about
    ``delay_ms`` later (now-rf delay, autosuspend delay)."""
    d = d or out_dir()
    _mkdir(d)
    p = d / "sleep-state.json"
    p.write_text(json.dumps({"trigger": trigger, "host_time": time.time() if t is None else t,
                             "delay_ms": delay_ms}) + "\n")
    _own(p)
    return p


def load_trigger(d: Path | None = None) -> dict | None:
    try:
        data = json.loads(((d or out_dir()) / "sleep-state.json").read_text())
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) and "host_time" in data else None


# ------------------------------------------------------------------ format


def format_state(st: SleepState) -> str:
    out = (f"arm {st.arm_name}, allow {st.allow:#04x}, sleeps {st.sleeps}, "
           f"log total {st.log_total}, suspend IRQs {st.susp_irqs}, "
           f"now {st.now} ({st.now * SLEEP_TICK_MS / 1000:.2f} s awake)")
    if st.stamps:
        out += "\nstamps (ms since COUNT): " + " ".join(str(s * SLEEP_TICK_MS) for s in st.stamps)
    return out


def format_cfg(d: dict) -> str:
    return "\n".join(f"{k} = {sleep_cfg_value_name(k, v)}" for k, v in d.items())


def format_record(r: SleepRecord) -> str:
    cfg = unpack_sleep_cfg(r.cfg)
    cfg_s = " ".join(f"{k}={sleep_cfg_value_name(k, v)}" for k, v in cfg.items())
    pins = (f"P7.5={r.pins & 1} P7.6={r.pins >> 1 & 1} K1a={r.pins >> 2 & 1} "
            f"K1b={r.pins >> 3 & 1}")
    return (f"seq {r.seq}: {r.mode_name} sleep, wake {r.wake_names} ({r.wake:#04x}), "
            f"{pins}, rows {r.rows:05b}, susp IRQs {r.susp_irqs}\n"
            f"  t_before {r.t_before * SLEEP_TICK_MS / 1000:.2f} s, "
            f"t_after {r.t_after * SLEEP_TICK_MS / 1000:.2f} s (awake time), "
            f"cfg {r.cfg:#06x}: {cfg_s}")


def estimate(r: SleepRecord, st: SleepState, host_now: float, trigger: dict | None) -> str:
    """est_wake = host_now - (now - t_after) x 10 ms (the time base stops in
    sleep, so awake time since t_after is wall time); asleep ≈ est_wake minus
    the trigger time (+ its delay) from sleep-state.json."""
    est_wake = host_now - (st.now - r.t_after) * SLEEP_TICK_MS / 1000
    out = f"  est_wake {_iso(est_wake)}"
    if trigger:
        at = trigger["host_time"] + trigger.get("delay_ms", 0) / 1000
        out += (f", asleep ≈ {est_wake - at:.1f} s (since {trigger.get('trigger', '?')} "
                f"at {_iso(trigger['host_time'])} + {trigger.get('delay_ms', 0)} ms)")
    else:
        out += ", asleep: unknown (no sleep-state.json)"
    return out


# ------------------------------------------------------------------ sysfs


def sysfs_root() -> str:
    return os.environ.get("RFBRIDGE_SYSFS_ROOT", "/sys")


def usb_dir(hidraw_path: str) -> str:
    """The USB device dir of a hidraw node: from
    <sysfs>/class/hidraw/hidrawN/device up to the dir whose idVendor is 258a."""
    name = os.path.basename(hidraw_path)
    root = os.path.realpath(sysfs_root())
    start = os.path.join(root, "class", "hidraw", name, "device")
    if not os.path.exists(start):
        raise device.NotFound(f"{start}: no such hidraw device in sysfs")
    d = os.path.realpath(start)
    while d.startswith(root) and d != root:
        try:
            with open(os.path.join(d, "idVendor")) as f:
                if f.read().strip().lower() == BRIDGE_USB_VENDOR:
                    return d
        except OSError:
            pass
        d = os.path.dirname(d)
    raise device.NotFound(f"{name}: no USB device with idVendor {BRIDGE_USB_VENDOR} above {start}")


def read_power(udir: str) -> dict[str, str]:
    out = {}
    for name in POWER_FILES:
        try:
            with open(os.path.join(udir, "power", name)) as f:
                out[name] = f.read().strip()
        except OSError as e:
            out[name] = f"? ({e.strerror})"
    return out


def write_power(udir: str, name: str, value: str) -> None:
    with open(os.path.join(udir, "power", name), "w") as f:
        f.write(value)


def runtime_status(udir: str) -> str:
    with open(os.path.join(udir, "power", "runtime_status")) as f:
        return f.read().strip()


def autosuspend_on(udir: str, delay_ms: int, wakeup: str) -> None:
    write_power(udir, "autosuspend_delay_ms", str(delay_ms))
    write_power(udir, "wakeup", wakeup)
    write_power(udir, "control", "auto")


def autosuspend_off(udir: str) -> None:
    """power/control = on: the kernel resumes the device."""
    write_power(udir, "control", "on")


def usb_dev_node(udir: str, dev_root: str = "/dev") -> str:
    with open(os.path.join(udir, "busnum")) as f:
        bus = int(f.read().strip())
    with open(os.path.join(udir, "devnum")) as f:
        dev = int(f.read().strip())
    return os.path.join(dev_root, "bus", "usb", f"{bus:03d}", f"{dev:03d}")


def usb_reset(udir: str, *, os_open=os.open, os_close=os.close, ioctl=fcntl.ioctl) -> str:
    """USBDEVFS_RESET on /dev/bus/usb/BBB/DDD of this device; returns the path."""
    path = usb_dev_node(udir)
    fd = os_open(path, os.O_WRONLY)
    try:
        ioctl(fd, device.USBDEVFS_RESET, 0)
    finally:
        os_close(fd)
    return path


def wait_status(udir: str, want: str, timeout: float, clock, sleep) -> bool:
    end = clock() + timeout
    while True:
        try:
            if runtime_status(udir) == want:
                return True
        except OSError:
            pass  # gone for a moment (re-enumeration)
        if clock() >= end:
            return False
        sleep(WATCH_POLL_S)


# ------------------------------------------------------------------ watch


class Kmsg:
    """New kernel log lines (non-blocking /dev/kmsg, from its end at open)."""

    def __init__(self, path: str = KMSG):
        self.fd = None
        self.error = None
        try:
            self.fd = os.open(path, os.O_RDONLY | os.O_NONBLOCK)
            os.lseek(self.fd, 0, os.SEEK_END)
        except OSError as e:
            self.error = f"{path}: {e.strerror}"
            self.close()

    def lines(self) -> list[str]:
        out = []
        while self.fd is not None:
            try:
                rec = os.read(self.fd, 8192)
            except BlockingIOError:
                break
            except OSError as e:
                if e.errno == errno.EPIPE:  # overwritten while we read: go on
                    continue
                break
            if not rec:
                break
            text = rec.decode("utf-8", "replace").rstrip("\n")
            _, _, msg = text.partition(";")
            out.append(msg.splitlines()[0] if msg else text)
        return out

    def close(self):
        fd, self.fd = self.fd, None
        if fd is not None:
            os.close(fd)


def watch(udir: str, seconds: float, say, clock=time.monotonic, sleep=time.sleep,
          kmsg_path: str = KMSG, log=log_line) -> int:
    """Poll runtime_status every 100 ms; say and log each change and each new
    kernel line containing 'usb'. Returns the number of status changes."""
    km = Kmsg(kmsg_path)
    if km.error:
        say(f"warning: no kernel lines ({km.error}; needs root)")
    changes, last = 0, None
    end = clock() + seconds
    try:
        while True:
            try:
                st = runtime_status(udir)
            except OSError as e:
                st = f"? ({e.strerror})"
            if st != last:
                msg = f"runtime_status {last or '-'} -> {st}"
                if last is not None:
                    changes += 1
                say(f"{_iso(time.time())} {msg}")
                log(f"autosuspend watch: {msg}")
                last = st
            for line in km.lines():
                if "usb" in line.lower():
                    say(f"{_iso(time.time())} kernel: {line}")
                    log(f"kernel: {line}")
            if clock() >= end:
                break
            sleep(WATCH_POLL_S)
    finally:
        km.close()
    return changes

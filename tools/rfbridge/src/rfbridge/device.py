"""Device access: hidraw discovery through sysfs, feature reports, evdev grab.

Everything that touches the OS (``os.open``, ``fcntl.ioctl``, ``os.read``,
``select``, the clock, ``sleep``) is a constructor argument, so the tests run
with no device and no root.

Timeouts: ``Bridge.transact`` takes ``timeout`` in seconds. Use
``timeout_for(op, *params)`` to pick it: ``DEFAULT_TIMEOUT`` for every op,
except WATCH, which gets ``watch_timeout(ms)`` = ms x 5 + 1 s (the firmware
keeps interrupts on during WATCH, so it runs longer than ``ms``).
"""

from __future__ import annotations

import errno
import fcntl
import glob
import os
import re
import select as _select
import time
from dataclasses import dataclass, field

from .protocol import (
    BUF_SIZE,
    REQ_ID,
    REQ_LEN,
    RESP_ID,
    RESP_LEN,
    Op,
    Response,
    Status,
    decode_response,
    encode_request,
)

# ------------------------------------------------------------------ ioctls

_IOC_WRITE = 1
_IOC_READ = 2


def _IOC(direction: int, type_: str, nr: int, size: int) -> int:
    return (direction << 30) | (size << 16) | (ord(type_) << 8) | nr


def HIDIOCSFEATURE(size: int) -> int:
    return _IOC(_IOC_READ | _IOC_WRITE, "H", 0x06, size)


def HIDIOCGFEATURE(size: int) -> int:
    return _IOC(_IOC_READ | _IOC_WRITE, "H", 0x07, size)


EVIOCGRAB = 0x40044590  # _IOW('E', 0x90, int)
USBDEVFS_RESET = (ord("U") << 8) | 20  # _IO('U', 20): reset a USB device (usbfs)

BUS_USB = 0x03
BUS_BLUETOOTH = 0x05

BRIDGE_VID = 0x258A
BRIDGE_PID = 0x0049
BRIDGE_IFACE = 1
BRIDGE_NAME = "K530 Pro SMK"

DEFAULT_TIMEOUT = 3.0  # s
POLL_INTERVAL = 0.020  # s between GET_FEATURE polls (2 ms polling slowed the board and hung EP0 once)
_GONE_ERRNOS = frozenset({errno.ENODEV, errno.EIO, errno.ENOENT})
_READ_SIZE = 4096  # HID_MAX_BUFFER_SIZE: hidraw returns one report per read


def watch_timeout(ms: int) -> float:
    """Host timeout for a WATCH of ``ms`` milliseconds: ms x 5 + 1 s.
    Measured on the K530 Pro: a 400 ms watch takes about 1.6 s."""
    return ms * 5 / 1000 + 1.0


def timeout_for(op: Op | int, *params: int) -> float:
    """The timeout to pass to ``transact`` for this request."""
    if int(op) == Op.WATCH:
        ms = (params[0] if len(params) > 0 else 0) | (params[1] << 8 if len(params) > 1 else 0)
        return watch_timeout(ms)
    return DEFAULT_TIMEOUT


# --------------------------------------------------------------- exceptions


class DeviceError(Exception):
    """Base class of the errors raised here."""


class NotFound(DeviceError):
    pass


class Ambiguous(DeviceError):
    pass


class DeviceGone(DeviceError):
    """The node vanished (ENODEV, EIO or ENOENT): unplugged or re-enumerated."""


class Timeout(DeviceError):
    pass


class GrabFailed(DeviceError):
    pass


class RequestFailed(DeviceError):
    """A helper request came back with a status other than OK."""

    def __init__(self, message: str, response: Response):
        super().__init__(message)
        self.response = response


def _reraise(path: str | None, exc: OSError):
    """Raise DeviceGone for ENODEV/EIO/ENOENT, else re-raise ``exc`` unchanged."""
    if exc.errno in _GONE_ERRNOS:
        raise DeviceGone(
            f"{path}: device gone ({os.strerror(exc.errno)}); "
            "unplugged or re-enumerated, scan and open it again"
        ) from exc
    raise exc


# ---------------------------------------------------------------- discovery


@dataclass
class HidNode:
    path: str
    bus: int
    vid: int
    pid: int
    name: str
    iface: int | None
    event_nodes: list[str] = field(default_factory=list)
    # Event nodes of every HID sibling on the same physical device (this
    # node's own included): what a Listener must grab so that no key report
    # reaches the desktop, e.g. through a dongle's boot-keyboard interface.
    grab_nodes: list[str] = field(default_factory=list)

    def describe(self) -> str:
        iface = "-" if self.iface is None else str(self.iface)
        return (
            f"{self.path}  bus {self.bus:04x}  {self.vid:04x}:{self.pid:04x}  "
            f"iface {iface}  {self.name!r}"
        )


def _natural_key(s: str):
    return [int(t) if t.isdigit() else t for t in re.split(r"(\d+)", s)]


def _read_uevent(path: str) -> dict[str, str]:
    out = {}
    with open(path) as f:
        for line in f:
            key, sep, value = line.rstrip("\n").partition("=")
            if sep:
                out[key] = value
    return out


_HID_DIR = re.compile(r"^[0-9A-Fa-f]{4}:[0-9A-Fa-f]{4}:[0-9A-Fa-f]{4}\.[0-9A-Fa-f]{4}$")


def _events(hid_dir: str) -> list[str]:
    """eventM names under <HID dir>/input/input*/."""
    return [os.path.basename(p) for p in glob.glob(os.path.join(hid_dir, "input", "input*", "event*"))]


def _sibling_events(hid_dir: str, usb: bool) -> list[str]:
    """eventM names of every HID device on the same physical device.

    USB: every HID dir under every interface of the USB device
    (<usbdev>/<usbdev>:1.N/<HID dir>). Other buses (BT hidp, I2C, uhid):
    every HID dir under the same parent with the same bus:vid:pid, so that a
    shared parent such as uhid never pulls in another device.
    """
    if usb:
        dirs = glob.glob(os.path.join(os.path.dirname(os.path.dirname(hid_dir)), "*", "*"))
    else:
        dirs = glob.glob(os.path.join(os.path.dirname(hid_dir), "*"))
    own_id = os.path.basename(hid_dir).split(".")[0].upper()
    out = []
    for d in dirs:
        base = os.path.basename(d)
        if not _HID_DIR.match(base):
            continue
        if not usb and base.split(".")[0].upper() != own_id:
            continue
        out += _events(d)
    return out


def scan(sysfs_root: str = "/sys/class/hidraw", dev_root: str = "/dev") -> list[HidNode]:
    """List every hidraw node. Reads sysfs only; opens nothing under /dev."""
    try:
        entries = sorted(os.listdir(sysfs_root), key=_natural_key)
    except FileNotFoundError:
        return []
    nodes = []
    for entry in entries:
        dev = os.path.join(sysfs_root, entry, "device")
        try:
            ue = _read_uevent(os.path.join(dev, "uevent"))
            bus, vid, pid = (int(x, 16) for x in ue["HID_ID"].split(":"))
        except (OSError, KeyError, ValueError):
            continue  # vanished mid-scan, or not a HID device
        iface = None
        intf = os.path.dirname(os.path.realpath(dev))
        try:
            with open(os.path.join(intf, "bInterfaceNumber")) as f:
                iface = int(f.read().strip(), 16)
        except (OSError, ValueError):
            pass  # not USB (Bluetooth, I2C, ...)
        events = sorted(_events(dev), key=_natural_key)
        hid_dir = os.path.realpath(dev)
        siblings = sorted(set(_sibling_events(hid_dir, iface is not None)) | set(events),
                          key=_natural_key)
        nodes.append(
            HidNode(
                path=os.path.join(dev_root, entry),
                bus=bus,
                vid=vid,
                pid=pid,
                name=ue.get("HID_NAME", ""),
                iface=iface,
                event_nodes=[os.path.join(dev_root, "input", e) for e in events],
                grab_nodes=[os.path.join(dev_root, "input", e) for e in siblings],
            )
        )
    return nodes


def _seen(nodes: list[HidNode]) -> str:
    if not nodes:
        return "  (no hidraw nodes)"
    return "\n".join("  " + n.describe() for n in nodes)


def _one(matches: list[HidNode], nodes: list[HidNode], what: str) -> HidNode:
    if len(matches) == 1:
        return matches[0]
    if not matches:
        raise NotFound(f"no {what} found. hidraw nodes seen:\n{_seen(nodes)}")
    raise Ambiguous(
        f"{len(matches)} candidates for {what}; not guessing. "
        f"Pick one with --hidraw <path>:\n{_seen(matches)}"
    )


def find_bridge(nodes: list[HidNode]) -> HidNode:
    """The rfbridge image: USB 258a:0049, interface 1, name contains 'K530 Pro SMK'."""
    matches = [
        n for n in nodes
        if n.bus == BUS_USB and n.vid == BRIDGE_VID and n.pid == BRIDGE_PID
        and n.iface == BRIDGE_IFACE and BRIDGE_NAME in n.name
    ]
    return _one(matches, nodes, f"rfbridge ({BRIDGE_VID:04x}:{BRIDGE_PID:04x} "
                                f"iface {BRIDGE_IFACE}, name {BRIDGE_NAME!r})")


def find_bt(nodes: list[HidNode], name_filter: str | None = None) -> HidNode:
    """The one Bluetooth HID node (optionally: name contains ``name_filter``)."""
    matches = [
        n for n in nodes
        if n.bus == BUS_BLUETOOTH
        and (name_filter is None or name_filter.lower() in n.name.lower())
    ]
    what = "Bluetooth HID device" + (f" with name containing {name_filter!r}" if name_filter else "")
    return _one(matches, nodes, what)


def _parse_vid_pid(vid_pid: str | tuple[int, int]) -> tuple[int, int]:
    if isinstance(vid_pid, str):
        vid, pid = (int(x, 16) for x in vid_pid.split(":"))
        return vid, pid
    vid, pid = vid_pid
    return int(vid), int(pid)


def find_dongle(
    nodes: list[HidNode], vid_pid: str | tuple[int, int], iface: int | None = None
) -> HidNode:
    """The USB dongle node with this ``vvvv:pppp`` (and interface, if several)."""
    vid, pid = _parse_vid_pid(vid_pid)
    matches = [
        n for n in nodes
        if n.bus == BUS_USB and n.vid == vid and n.pid == pid
        and (iface is None or n.iface == iface)
    ]
    what = f"USB dongle {vid:04x}:{pid:04x}" + ("" if iface is None else f" iface {iface}")
    return _one(matches, nodes, what)


# ----------------------------------------------------------------- transport


class Bridge:
    """Feature-report transport to the rfbridge image (hidraw, interface 1)."""

    def __init__(self, *, os_open=os.open, os_close=os.close, ioctl=fcntl.ioctl,
                 clock=time.monotonic, sleep=time.sleep, poll_interval=POLL_INTERVAL):
        self._open = os_open
        self._close = os_close
        self._ioctl = ioctl
        self._clock = clock
        self._sleep = sleep
        self._poll = poll_interval
        self._fd: int | None = None
        self._seq = 0
        self.path: str | None = None

    @property
    def is_open(self) -> bool:
        return self._fd is not None

    def open(self, node: HidNode) -> None:
        self.close()
        self.path = node.path
        try:
            self._fd = self._open(node.path, os.O_RDWR)
        except OSError as e:
            _reraise(node.path, e)
        # Start after the seq the firmware shows now, so a stale response
        # left by an earlier session is never taken for our first answer.
        try:
            self._seq = self._get().seq
        except BaseException:
            self.close()
            raise

    def close(self) -> None:
        fd, self._fd = self._fd, None
        if fd is not None:
            try:
                self._close(fd)
            except OSError:
                pass

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()

    def _call(self, req: int, buf: bytearray) -> None:
        if self._fd is None:
            raise DeviceGone(f"{self.path or 'bridge'}: not open")
        try:
            self._ioctl(self._fd, req, buf, True)
        except OSError as e:
            if e.errno in _GONE_ERRNOS:
                self.close()
            _reraise(self.path, e)

    def _get(self) -> Response:
        buf = bytearray(RESP_LEN + 1)
        buf[0] = RESP_ID
        self._call(HIDIOCGFEATURE(len(buf)), buf)
        return decode_response(bytes(buf))

    def _next_seq(self) -> int:
        self._seq = self._seq % 255 + 1  # 1..255, never 0 (the reset value)
        return self._seq

    def transact(self, op: Op | int, *params: int, timeout: float = DEFAULT_TIMEOUT) -> Response:
        """Send one request, then poll until its response is done.

        A response counts only when its seq is ours and its status is not
        BUSY. On timeout the request is NOT sent again: the firmware drops a
        request that arrives while another is still pending.
        """
        seq = self._next_seq()
        req = bytearray(encode_request(seq, op, *params))
        assert len(req) == REQ_LEN + 1 and req[0] == REQ_ID
        self._call(HIDIOCSFEATURE(len(req)), req)
        deadline = self._clock() + timeout
        while True:
            resp = self._get()
            if resp.seq == seq and resp.status != Status.BUSY:
                return resp
            if self._clock() >= deadline:
                raise Timeout(
                    f"{self.path}: no answer to {_name(op)} seq {seq} within {timeout:.2f} s "
                    f"(last response: seq {resp.seq} {_name(resp.status)} op {_name(resp.op)}). "
                    "Not resent: the firmware drops requests while one is pending; "
                    "wait, then send it again."
                )
            self._sleep(self._poll)

    def load(self, data: bytes) -> None:
        """Fill txbuf[0..len) with LOAD requests of 4 bytes (last one 0-padded)."""
        data = bytes(data)
        if len(data) > BUF_SIZE:
            raise ValueError(f"txbuf holds {BUF_SIZE} bytes, got {len(data)}")
        for off in range(0, len(data), 4):
            chunk = data[off:off + 4].ljust(4, b"\0")
            resp = self.transact(Op.LOAD, off, *chunk)
            if resp.status != Status.OK:
                raise RequestFailed(
                    f"LOAD offset {off}: status {_name(resp.status)}", resp
                )


def _name(v) -> str:
    return getattr(v, "name", None) or f"{int(v):#04x}"


# ----------------------------------------------------------------- listener


class Listener:
    """Reads input reports from a hidraw node; grabs its evdev nodes so the
    keys a test sends do not type on this host."""

    def __init__(self, *, os_open=os.open, os_close=os.close, ioctl=fcntl.ioctl,
                 os_read=os.read, select=_select.select, clock=time.monotonic):
        self._open = os_open
        self._close = os_close
        self._ioctl = ioctl
        self._read = os_read
        self._select = select
        self._clock = clock
        self._fd: int | None = None
        self._event_fds: list[tuple[str, int]] = []  # opened event nodes
        self._grabbed: list[tuple[str, int]] = []  # successfully grabbed
        self.path: str | None = None
        self.grabbed = False

    def open(self, node: HidNode, grab: bool = True) -> None:
        """Open ``node``; with ``grab``, EVIOCGRAB every event node of the
        node and of its HID siblings (``grab_nodes``), or raise ``GrabFailed``
        and leave nothing open or grabbed. ``grabbed`` stays False when there
        is no event node to grab: treat that as ungrabbed."""
        self.close()
        self.path = node.path
        try:
            self._fd = self._open(node.path, os.O_RDONLY)
        except OSError as e:
            _reraise(node.path, e)
        if not grab:
            return
        targets = list(dict.fromkeys([*node.event_nodes, *node.grab_nodes]))
        try:
            for ev in targets:
                try:
                    fd = self._open(ev, os.O_RDONLY)
                except OSError as e:
                    raise GrabFailed(f"cannot open {ev} to grab it: {e.strerror}. "
                                     "Run with access to /dev/input, or pass --no-grab") from e
                self._event_fds.append((ev, fd))
                try:
                    self._ioctl(fd, EVIOCGRAB, 1)
                except OSError as e:
                    raise GrabFailed(f"EVIOCGRAB on {ev} failed: {e.strerror} "
                                     "(another program holds it?). Pass --no-grab to listen "
                                     "without a grab; keys sent will then type on this host") from e
                self._grabbed.append((ev, fd))
        except GrabFailed:
            self.close()
            raise
        self.grabbed = bool(self._grabbed)

    def read(self, timeout: float) -> tuple[float, bytes] | None:
        """One input report as (monotonic time, bytes), or None after ``timeout`` s."""
        if self._fd is None:
            raise DeviceGone(f"{self.path or 'listener'}: not open")
        try:
            ready, _, _ = self._select([self._fd], [], [], timeout)
            if not ready:
                return None
            data = self._read(self._fd, _READ_SIZE)
        except OSError as e:
            _reraise(self.path, e)
        return self._clock(), bytes(data)

    def close(self) -> None:
        """Ungrab every grabbed node, then close every file, whatever fails."""
        grabbed, self._grabbed = self._grabbed, []
        events, self._event_fds = self._event_fds, []
        fd, self._fd = self._fd, None
        self.grabbed = False
        try:
            for _, efd in grabbed:
                try:
                    self._ioctl(efd, EVIOCGRAB, 0)
                except OSError:
                    pass  # gone: the kernel drops the grab with the file
        finally:
            for f in [efd for _, efd in events] + ([fd] if fd is not None else []):
                try:
                    self._close(f)
                except OSError:
                    pass

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()

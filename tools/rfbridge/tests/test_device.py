import errno
import os
from pathlib import Path

import pytest

from rfbridge import device as d
from rfbridge.protocol import Op, RESP_ID, REQ_ID, Status


# ---------------------------------------------------------------- fake sysfs


def _hid(
    root: Path,
    hidraw: str | None,
    bus: int,
    vid: int,
    pid: int,
    name: str,
    iface: int | None = None,
    events: tuple[str, ...] = (),
    inst: int = 1,
    phys: str = "1-2",
) -> None:
    """Build one HID device the way the kernel lays it out.

    USB:   devices/usb1/<phys>/<phys>:1.<iface>/BBBB:VVVV:PPPP.NNNN
           (the interface dir holds bInterfaceNumber; <phys> is the USB device)
    other: devices/bt/<phys>/BBBB:VVVV:PPPP.NNNN
    class/hidraw/hidrawN/device -> the HID dir (no hidraw entry if None).
    Event nodes: <HID dir>/input/inputK/eventM.
    """
    if iface is not None:
        parent = root / "devices" / "usb1" / phys / f"{phys}:1.{iface}"
    else:
        parent = root / "devices" / "bt" / phys
    hid_dir = parent / f"{bus:04X}:{vid:04X}:{pid:04X}.{inst:04X}"
    hid_dir.mkdir(parents=True)
    (hid_dir / "uevent").write_text(
        "DRIVER=hid-generic\n"
        f"HID_ID={bus:04X}:{vid:08X}:{pid:08X}\n"
        f"HID_NAME={name}\n"
        "HID_PHYS=\n"
    )
    if iface is not None:
        (parent / "bInterfaceNumber").write_text(f"{iface:02x}\n")
    for i, ev in enumerate(events):
        (hid_dir / "input" / f"input{20 + inst * 4 + i}" / ev).mkdir(parents=True)
    if hidraw is None:
        return
    cls = root / "class" / "hidraw" / hidraw
    cls.mkdir(parents=True)
    os.symlink(os.path.relpath(hid_dir, cls), cls / "device")


@pytest.fixture
def sysfs(tmp_path):
    _hid(tmp_path, "hidraw10", 3, 0x258A, 0x0049, "SINO WEALTH K530 Pro SMK", 1, inst=6)
    _hid(tmp_path, "hidraw2", 3, 0x258A, 0x0049, "SINO WEALTH K530 Pro SMK", 0, ("event3",), inst=5)
    _hid(tmp_path, "hidraw3", 5, 0x258A, 0x0049, "K530 Pro BT", None, ("event7", "event12"), inst=7,
         phys="hci0:256")
    return tmp_path


def _scan(root):
    return d.scan(sysfs_root=str(root / "class" / "hidraw"), dev_root="/dev")


def test_scan_parses_uevent_and_iface(sysfs):
    nodes = _scan(sysfs)
    assert [n.path for n in nodes] == ["/dev/hidraw2", "/dev/hidraw3", "/dev/hidraw10"]
    usb0, bt, usb1 = nodes
    assert (usb0.bus, usb0.vid, usb0.pid, usb0.iface) == (3, 0x258A, 0x0049, 0)
    assert usb0.name == "SINO WEALTH K530 Pro SMK"
    assert usb0.event_nodes == ["/dev/input/event3"]
    assert usb1.iface == 1 and usb1.event_nodes == []
    assert (bt.bus, bt.iface) == (5, None)
    assert bt.event_nodes == ["/dev/input/event7", "/dev/input/event12"]
    # every interface of the same USB device: iface 1 has no event node itself
    assert usb1.grab_nodes == ["/dev/input/event3"]
    assert usb0.grab_nodes == ["/dev/input/event3"]
    assert bt.grab_nodes == bt.event_nodes


def test_grab_nodes_stay_on_one_physical_device(sysfs):
    # another USB device and another BT device are not siblings
    _hid(sysfs, "hidraw4", 3, 0x258A, 0x0049, "SINO WEALTH K530 Pro SMK", 0, ("event30",), inst=11, phys="1-9")
    _hid(sysfs, "hidraw5", 5, 0x046D, 0xB023, "MX Keys", None, ("event9",), inst=8, phys="hci0:512")
    by_path = {n.path: n for n in _scan(sysfs)}
    assert by_path["/dev/hidraw10"].grab_nodes == ["/dev/input/event3"]
    assert by_path["/dev/hidraw3"].grab_nodes == ["/dev/input/event7", "/dev/input/event12"]
    assert by_path["/dev/hidraw5"].grab_nodes == ["/dev/input/event9"]


def test_grab_nodes_include_sibling_without_hidraw(sysfs):
    # a sibling HID interface has no hidraw entry (any driver): still grabbed
    _hid(sysfs, None, 3, 0x258A, 0x1007, "Dongle", 0, ("event13",), inst=9, phys="1-3")
    _hid(sysfs, "hidraw6", 3, 0x258A, 0x1007, "Dongle", 2, (), inst=10, phys="1-3")
    node = {n.path: n for n in _scan(sysfs)}["/dev/hidraw6"]
    assert node.event_nodes == [] and node.grab_nodes == ["/dev/input/event13"]


def test_scan_skips_entry_without_uevent(sysfs):
    (sysfs / "class" / "hidraw" / "hidraw9").mkdir()  # unplugged mid-scan
    assert len(_scan(sysfs)) == 3


def test_find_bridge_picks_iface1(sysfs):
    assert d.find_bridge(_scan(sysfs)).path == "/dev/hidraw10"


def test_find_bridge_not_found_lists_seen(sysfs):
    nodes = [n for n in _scan(sysfs) if n.iface != 1]
    with pytest.raises(d.NotFound) as e:
        d.find_bridge(nodes)
    assert "/dev/hidraw2" in str(e.value) and "/dev/hidraw3" in str(e.value)


def test_find_bridge_needs_smk_name(sysfs):
    nodes = [
        d.HidNode(n.path, n.bus, n.vid, n.pid, "SINO WEALTH Gaming KB", n.iface, n.event_nodes)
        for n in _scan(sysfs)
    ]
    with pytest.raises(d.NotFound):
        d.find_bridge(nodes)


def test_bt_ambiguous_requires_explicit_path(sysfs):
    _hid(sysfs, "hidraw4", 5, 0x046D, 0xB023, "MX Keys", None, ("event9",), inst=8, phys="hci0:512")
    nodes = _scan(sysfs)
    with pytest.raises(d.Ambiguous) as e:
        d.find_bt(nodes)
    msg = str(e.value)
    for text in ("/dev/hidraw3", "K530 Pro BT", "/dev/hidraw4", "MX Keys", "--hidraw"):
        assert text in msg
    assert d.find_bt(nodes, name_filter="k530").path == "/dev/hidraw3"


def test_find_bt_none(sysfs):
    with pytest.raises(d.NotFound):
        d.find_bt([n for n in _scan(sysfs) if n.bus != 5])


def test_find_dongle(sysfs):
    _hid(sysfs, "hidraw5", 3, 0x258A, 0x1007, "Dongle", 0, ("event13",), inst=9, phys="1-3")
    _hid(sysfs, "hidraw6", 3, 0x258A, 0x1007, "Dongle", 1, (), inst=10, phys="1-3")
    nodes = _scan(sysfs)
    with pytest.raises(d.Ambiguous) as e:
        d.find_dongle(nodes, "258a:1007")
    assert "--hidraw" in str(e.value)
    assert d.find_dongle(nodes, (0x258A, 0x1007), iface=0).path == "/dev/hidraw5"
    with pytest.raises(d.NotFound):
        d.find_dongle(nodes, "1234:5678")


# ------------------------------------------------------------ fake hidraw


class FakeHid:
    """Records feature SETs and answers GETs from a queue of responses."""

    def __init__(self, responses=None, initial=(0, Status.OK, 0xFF)):
        self.sets: list[bytes] = []
        self.gets = 0
        self.responses = list(responses or [])
        self.current = self._resp(*initial)
        self.opened: list[tuple[str, int]] = []
        self.closed: list[int] = []
        self.fail: OSError | None = None
        self.time = 0.0
        self.sleeps: list[float] = []

    @staticmethod
    def _resp(seq, status, op, data=b""):
        body = bytes([seq, int(status), int(op), len(data)]) + bytes(data)
        return bytes([RESP_ID]) + body + bytes(32 - len(body))

    def os_open(self, path, flags):
        self.opened.append((path, flags))
        return 42

    def os_close(self, fd):
        self.closed.append(fd)

    def ioctl(self, fd, req, buf, mutate=True):
        if self.fail:
            raise self.fail
        if req == d.HIDIOCSFEATURE(8):
            assert len(buf) == 8 and buf[0] == REQ_ID
            self.sets.append(bytes(buf))
        elif req == d.HIDIOCGFEATURE(33):
            assert len(buf) == 33 and buf[0] == RESP_ID
            self.gets += 1
            if self.responses:
                item = self.responses.pop(0)
                self.current = self._resp(*item(self) if callable(item) else item)
            buf[:] = self.current
        else:
            raise AssertionError(f"unexpected ioctl {req:#x}")
        return 0

    def clock(self):
        return self.time

    def sleep(self, s):
        self.sleeps.append(s)
        self.time += s


def _bridge(fake):
    b = d.Bridge(os_open=fake.os_open, os_close=fake.os_close, ioctl=fake.ioctl,
                 clock=fake.clock, sleep=fake.sleep)
    b.open(d.HidNode("/dev/hidraw10", 3, 0x258A, 0x0049, "K530 Pro SMK", 1, []))
    return b


def test_ioctl_numbers():
    assert d.HIDIOCSFEATURE(8) == 0xC0084806
    assert d.HIDIOCGFEATURE(33) == 0xC0214807
    assert d.EVIOCGRAB == 0x40044590


def test_open_reads_current_seq_and_starts_after_it():
    fake = FakeHid(initial=(7, Status.OK, Op.PING))
    b = _bridge(fake)
    seq_of = lambda f: f.sets[-1][1]
    fake.responses = [lambda f: (seq_of(f), Status.OK, Op.PING, b"\x01")]
    b.transact(Op.PING)
    assert fake.sets[-1][1] == 8
    assert fake.opened == [("/dev/hidraw10", os.O_RDWR)]


def test_seq_wraps_and_skips_zero():
    fake = FakeHid(initial=(254, Status.OK, Op.PING))
    b = _bridge(fake)
    seen = []
    for _ in range(3):
        fake.responses = [lambda f: (f.sets[-1][1], Status.OK, Op.PING)]
        b.transact(Op.PING)
        seen.append(fake.sets[-1][1])
    assert seen == [255, 1, 2]


def test_transact_polls_until_seq():
    fake = FakeHid()
    b = _bridge(fake)
    fake.responses = [
        lambda f: (f.sets[-1][1], Status.BUSY, Op.WATCH, b"\xde\xad"),
        lambda f: (f.sets[-1][1], Status.BUSY, Op.WATCH),
        lambda f: (f.sets[-1][1], Status.OK, Op.WATCH, b"\x05\x06"),
    ]
    r = b.transact(Op.WATCH, 10, 0, 7, timeout=1.0)
    assert fake.sets == [bytes([REQ_ID, 1, Op.WATCH, 10, 0, 7, 0, 0])]
    assert (r.seq, r.status, r.op, r.data) == (1, Status.OK, Op.WATCH, b"\x05\x06")
    assert fake.sleeps == [d.POLL_INTERVAL, d.POLL_INTERVAL]


def test_transact_times_out_on_stale_seq():
    # Review Focus 1: the firmware is still busy with an older request and
    # dropped ours; it keeps answering with the old seq. Never resend.
    fake = FakeHid(initial=(5, Status.BUSY, Op.WATCH))
    b = _bridge(fake)
    with pytest.raises(d.Timeout) as e:
        b.transact(Op.PING, timeout=0.1)
    assert len(fake.sets) == 1  # no automatic retry
    assert fake.time >= 0.1
    msg = str(e.value)
    assert "seq 6" in msg and "seq 5" in msg and "BUSY" in msg


def test_transact_rejects_stale_seq_with_ok_status():
    # A finished (OK) response to an older request is not ours either.
    fake = FakeHid(initial=(5, Status.OK, Op.PING))
    b = _bridge(fake)
    with pytest.raises(d.Timeout):
        b.transact(Op.PING, timeout=0.1)
    assert len(fake.sets) == 1


def test_transact_skips_stale_ok_then_returns_own():
    fake = FakeHid(initial=(5, Status.OK, Op.PINS))
    b = _bridge(fake)
    fake.responses = [
        (5, Status.OK, Op.PINS, b"\xaa\xbb"),
        (5, Status.OK, Op.PINS, b"\xaa\xbb"),
        lambda f: (f.sets[-1][1], Status.OK, Op.PING, b"\x01\x20rfb"),
    ]
    r = b.transact(Op.PING, timeout=1.0)
    assert (r.seq, r.op, r.data) == (6, Op.PING, b"\x01\x20rfb")
    assert fake.gets == 1 + 3  # open + 3 polls


def test_transact_returns_error_status():
    fake = FakeHid()
    b = _bridge(fake)
    fake.responses = [lambda f: (f.sets[-1][1], Status.BAD_ARG, Op.XFER)]
    assert b.transact(Op.XFER, 0).status == Status.BAD_ARG


@pytest.mark.parametrize("code", [errno.ENODEV, errno.EIO, errno.ENOENT])
def test_enodev_raises_device_gone(code):
    fake = FakeHid()
    b = _bridge(fake)
    fake.fail = OSError(code, os.strerror(code))
    with pytest.raises(d.DeviceGone) as e:
        b.transact(Op.PING)
    assert "/dev/hidraw10" in str(e.value)
    assert fake.closed == [42]
    assert not b.is_open


def test_open_enoent_raises_device_gone():
    def os_open(path, flags):
        raise FileNotFoundError(errno.ENOENT, "No such file", path)

    b = d.Bridge(os_open=os_open)
    with pytest.raises(d.DeviceGone):
        b.open(d.HidNode("/dev/hidraw10", 3, 0x258A, 0x0049, "K530 Pro SMK", 1, []))


def test_other_oserror_propagates():
    fake = FakeHid()
    b = _bridge(fake)
    fake.fail = OSError(errno.EPIPE, "Broken pipe")
    with pytest.raises(OSError) as e:
        b.transact(Op.PING)
    assert not isinstance(e.value, d.DeviceGone)


def test_load_chunks():
    fake = FakeHid()
    b = _bridge(fake)
    fake.responses = [lambda f: (f.sets[-1][1], Status.OK, Op.LOAD)] * 3
    b.load(bytes(range(1, 11)))
    assert [s[2:8] for s in fake.sets] == [
        bytes([Op.LOAD, 0, 1, 2, 3, 4]),
        bytes([Op.LOAD, 4, 5, 6, 7, 8]),
        bytes([Op.LOAD, 8, 9, 10, 0, 0]),
    ]


def test_load_rejects_bad_status_and_size():
    fake = FakeHid()
    b = _bridge(fake)
    fake.responses = [lambda f: (f.sets[-1][1], Status.BAD_ARG, Op.LOAD)]
    with pytest.raises(d.RequestFailed):
        b.load(b"\x01")
    with pytest.raises(ValueError):
        b.load(bytes(33))


def test_watch_timeout_rule():
    assert d.watch_timeout(2000) == pytest.approx(11.0)
    assert d.timeout_for(Op.WATCH, 0xD0, 0x07, 3) == pytest.approx(d.watch_timeout(2000))
    assert d.timeout_for(Op.PING) == d.DEFAULT_TIMEOUT


# ---------------------------------------------------------- fake evdev / listener


class FakeInput:
    def __init__(self, grab_error=None, read_error=None, ungrab_error=None):
        self.fds: dict[int, str] = {}
        self.next_fd = 10
        self.grabs: list[tuple[str, int]] = []
        self.closed: list[str] = []
        self.grab_error = grab_error
        self.read_error = read_error
        self.ungrab_error = ungrab_error
        self.reports = [b"\x01\x02\x03"]
        self.time = 5.0

    def os_open(self, path, flags):
        fd = self.next_fd
        self.next_fd += 1
        self.fds[fd] = path
        return fd

    def os_close(self, fd):
        self.closed.append(self.fds[fd])

    def ioctl(self, fd, req, arg):
        assert req == d.EVIOCGRAB
        path = self.fds[fd]
        if arg == 1 and self.grab_error and path == self.grab_error[0]:
            raise self.grab_error[1]
        if arg == 0 and self.ungrab_error:
            raise self.ungrab_error
        self.grabs.append((path, arg))
        return 0

    def select(self, r, w, x, timeout):
        return (r if self.reports or self.read_error else [], [], [])

    def os_read(self, fd, n):
        assert self.fds[fd].startswith("/dev/hidraw")
        if self.read_error:
            raise self.read_error
        return self.reports.pop(0)

    def clock(self):
        return self.time


BT = d.HidNode("/dev/hidraw3", 5, 0x258A, 0x0049, "K530 Pro BT", None,
               ["/dev/input/event7", "/dev/input/event12"])


def _listener(fake):
    return d.Listener(os_open=fake.os_open, os_close=fake.os_close, ioctl=fake.ioctl,
                      os_read=fake.os_read, select=fake.select, clock=fake.clock)


def test_listener_grabs_and_releases():
    fake = FakeInput()
    lst = _listener(fake)
    lst.open(BT)
    assert lst.grabbed
    assert fake.grabs == [("/dev/input/event7", 1), ("/dev/input/event12", 1)]
    assert lst.read(0.5) == (5.0, b"\x01\x02\x03")
    assert lst.read(0.0) is None
    lst.close()
    assert fake.grabs[2:] == [("/dev/input/event7", 0), ("/dev/input/event12", 0)]
    assert sorted(fake.closed) == sorted(["/dev/hidraw3", *BT.event_nodes])


def test_listener_releases_when_read_raises():
    fake = FakeInput(read_error=OSError(errno.EIO, "I/O error"))
    lst = _listener(fake)
    lst.open(BT)
    with pytest.raises(d.DeviceGone):
        lst.read(0.5)
    lst.close()
    assert ("/dev/input/event7", 0) in fake.grabs and ("/dev/input/event12", 0) in fake.grabs
    assert len(fake.closed) == 3


def test_listener_close_survives_ungrab_failure():
    fake = FakeInput(ungrab_error=OSError(errno.ENODEV, "No such device"))
    lst = _listener(fake)
    lst.open(BT)
    lst.close()
    assert len(fake.closed) == 3


def test_grab_failure_raises():
    fake = FakeInput(grab_error=("/dev/input/event12", OSError(errno.EBUSY, "Device or resource busy")))
    lst = _listener(fake)
    with pytest.raises(d.GrabFailed) as e:
        lst.open(BT)
    assert "/dev/input/event12" in str(e.value) and "--no-grab" in str(e.value)
    assert ("/dev/input/event7", 0) in fake.grabs  # the first grab is undone
    assert len(fake.closed) == 3


def test_listener_grabs_sibling_interface(sysfs):
    # vendor iface 1 of a dongle has no event node; its keys arrive through
    # the boot-keyboard iface 0, whose event node must be grabbed
    _hid(sysfs, "hidraw5", 3, 0x258A, 0x1007, "Dongle", 0, ("event13",), inst=9, phys="1-3")
    _hid(sysfs, "hidraw6", 3, 0x258A, 0x1007, "Dongle", 1, (), inst=10, phys="1-3")
    node = {n.path: n for n in _scan(sysfs)}["/dev/hidraw6"]
    fake = FakeInput()
    lst = _listener(fake)
    lst.open(node)
    assert lst.grabbed
    assert fake.grabs == [("/dev/input/event13", 1)]
    lst.close()
    assert fake.grabs[-1] == ("/dev/input/event13", 0)


def test_listener_no_event_nodes_is_not_grabbed(sysfs):
    _hid(sysfs, "hidraw6", 3, 0x258A, 0x1007, "Dongle", 1, (), inst=10, phys="1-3")
    node = {n.path: n for n in _scan(sysfs)}["/dev/hidraw6"]
    assert node.grab_nodes == []
    fake = FakeInput()
    lst = _listener(fake)
    lst.open(node)
    assert not lst.grabbed and fake.grabs == []
    lst.close()


def test_listener_without_grab_opens_no_event_nodes():
    fake = FakeInput()
    lst = _listener(fake)
    lst.open(BT, grab=False)
    assert not lst.grabbed and fake.grabs == []
    assert list(fake.fds.values()) == ["/dev/hidraw3"]
    lst.close()

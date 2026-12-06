import io
import os

import pytest

from fakes import BRIDGE_NODE, FakeBridge, FakeListener, nodes
from rfbridge import cli, sleeplog
from rfbridge import device as d
from rfbridge.protocol import (
    SLEEP_BT_SEQ,
    Op,
    SleepRecord,
    Status,
    TelemetryDecoder,
    TLOG_BASE_DEF,
    telemetry_keys,
)

USB_DEV = "devices/pci0000:00/0000:00:14.0/usb1/1-1/1-1.4"


def make_sysfs(root, control="on", status="active"):
    """A temp sysfs tree: hidraw10 -> HID dir under interface 1 of the
    258a USB device 1-1.4 (bus 1, dev 7), below a hub with another idVendor."""
    hub = root / "devices/pci0000:00/0000:00:14.0/usb1/1-1"
    hub.mkdir(parents=True)
    (hub / "idVendor").write_text("2109\n")
    dev = root / USB_DEV
    (dev / "power").mkdir(parents=True)
    (dev / "idVendor").write_text("258a\n")
    (dev / "busnum").write_text("1\n")
    (dev / "devnum").write_text("7\n")
    for name, v in (("control", control), ("runtime_status", status), ("wakeup", "disabled"),
                    ("autosuspend_delay_ms", "2000"), ("runtime_suspended_time", "1234")):
        (dev / "power" / name).write_text(v + "\n")
    hid = dev / "1-1.4:1.1" / "0003:258A:0049.0005"
    hid.mkdir(parents=True)
    (root / "class/hidraw/hidraw10").mkdir(parents=True)
    os.symlink(hid, root / "class/hidraw/hidraw10/device")
    return dev


def power(dev, name):
    return (dev / "power" / name).read_text().strip()


def run(argv, bridge=None, **kw):
    out, err = io.StringIO(), io.StringIO()
    bridge = bridge if bridge is not None else FakeBridge()
    rc = cli.main(argv, bridge=bridge, listener_factory=FakeListener, scan=nodes, out=out,
                  err=err, config_dir="/nonexistent/rfbridge-test", **kw)
    return rc, out.getvalue(), err.getvalue(), bridge


@pytest.fixture
def env(tmp_path, monkeypatch):
    sysfs = tmp_path / "sys"
    monkeypatch.setenv("RFBRIDGE_SYSFS_ROOT", str(sysfs))
    monkeypatch.setenv("RFBRIDGE_OUT_DIR", str(tmp_path / "out"))
    return sysfs, tmp_path / "out"


def test_usb_dir_found_from_hidraw(env):
    sysfs, _ = env
    dev = make_sysfs(sysfs)
    assert sleeplog.usb_dir("/dev/hidraw10") == os.path.realpath(dev)
    assert sleeplog.usb_dev_node(sleeplog.usb_dir("/dev/hidraw10")) == "/dev/bus/usb/001/007"
    with pytest.raises(d.NotFound):
        sleeplog.usb_dir("/dev/hidraw99")


def test_autosuspend_on_writes_sysfs(env):
    sysfs, out = env
    dev = make_sysfs(sysfs)
    rc, o, err, b = run(["autosuspend", "on"])
    assert rc == 0, err
    assert (power(dev, "autosuspend_delay_ms"), power(dev, "wakeup"), power(dev, "control")) \
        == ("2000", "enabled", "auto")
    assert b.calls == []  # no request to the firmware
    assert (out / "sleep-state.json").is_file()
    rc, o, err, b = run(["autosuspend", "on", "--delay-ms", "500", "--wakeup", "disabled"])
    assert rc == 0, err
    assert (power(dev, "autosuspend_delay_ms"), power(dev, "wakeup")) == ("500", "disabled")
    rc, o, err, b = run(["autosuspend", "off"])
    assert rc == 0, err
    assert power(dev, "control") == "on"


def test_autosuspend_status_reads(env):
    sysfs, _ = env
    make_sysfs(sysfs, control="auto", status="suspended")
    rc, o, err, b = run(["autosuspend", "status"])
    assert rc == 0, err
    for text in ("control auto", "runtime_status suspended", "wakeup disabled",
                 "autosuspend_delay_ms 2000", "runtime_suspended_time 1234"):
        assert text in o


def test_autosuspend_without_sysfs_is_device_error(env):
    rc, o, err, b = run(["autosuspend", "status"])
    assert rc == 1 and "hidraw10" in err


def test_autosuspend_watch_logs_changes(env, tmp_path):
    sysfs, out = env
    dev = make_sysfs(sysfs)
    kmsg = tmp_path / "kmsg"
    kmsg.write_text("6,1,1,-;old usb line\n")
    t = [0.0]
    said = []
    states = iter(["active", "active", "suspended", "suspended", "active"])

    def sleep(s):
        t[0] += s
        (dev / "power/runtime_status").write_text(next(states, "active") + "\n")

    s = sleeplog.watch(sleeplog.usb_dir("/dev/hidraw10"), 1.0, say=said.append,
                       clock=lambda: t[0], sleep=sleep, kmsg_path=str(kmsg))
    said_text = "\n".join(said)
    assert "suspended" in said_text and said_text.count("suspended -> active") == 1
    assert "old usb line" not in said_text  # kmsg read from its end
    assert s == 2  # two changes


def test_cycle_counts_pass_and_fail(env):
    sysfs, _ = env
    dev = make_sysfs(sysfs)
    t = [0.0]
    cycle_no = [0]
    b = FakeBridge()
    b.sleep_arm = 1

    def sleep(s):
        t[0] += s
        ctl = power(dev, "control")
        new = "suspended" if ctl == "auto" else "active"
        if power(dev, "runtime_status") == "suspended" and new == "active":
            # a resume: cycles 1 and 3 write a USB-resume record, cycle 2 none
            cycle_no[0] += 1
            if cycle_no[0] != 2:
                b.sleep_records = [*b.sleep_records,
                                   bytes([b.sleep_total, 2, 0x02]) + bytes(13)]
                b.sleep_total += 1
        (dev / "power/runtime_status").write_text(new + "\n")

    rc, o, err, b = run(["autosuspend", "cycle", "--count", "3", "--suspended-ms", "100"],
                        bridge=b, sleep=sleep, clock=lambda: t[0])
    assert rc == 1, err  # one failed cycle
    assert "pass 2 / fail 1" in o
    assert power(dev, "control") == "on"  # left resumed


def test_cycle_fails_on_wrong_wake(env):
    sysfs, _ = env
    dev = make_sysfs(sysfs)
    t = [0.0]
    b = FakeBridge()
    b.sleep_arm = 1

    def sleep(s):
        t[0] += s
        new = "suspended" if power(dev, "control") == "auto" else "active"
        if power(dev, "runtime_status") == "suspended" and new == "active":
            b.sleep_records = [bytes([b.sleep_total, 2, 0x04]) + bytes(13)]  # USB reset
            b.sleep_total += 1
        (dev / "power/runtime_status").write_text(new + "\n")

    rc, o, err, b = run(["autosuspend", "cycle", "--count", "1"], bridge=b, sleep=sleep,
                        clock=lambda: t[0])
    assert rc == 1 and "pass 0 / fail 1" in o


def test_usbreset_ioctl(env):
    sysfs, _ = env
    make_sysfs(sysfs)
    calls = []

    def os_open(path, flags):
        calls.append(("open", path))
        return 42

    def ioctl(fd, req, arg=0):
        calls.append(("ioctl", fd, req))
        return 0

    sleeplog.usb_reset(sleeplog.usb_dir("/dev/hidraw10"), os_open=os_open, ioctl=ioctl,
                       os_close=lambda fd: calls.append(("close", fd)))
    assert calls == [("open", "/dev/bus/usb/001/007"), ("ioctl", 42, 0x5514), ("close", 42)]
    assert d.USBDEVFS_RESET == 0x5514


def _sleep_reports(record: bytes, base=TLOG_BASE_DEF):
    """The key reports of the three telemetry messages carrying one record."""
    reps = []
    for i in range(3):
        chunk = (record[6 * i: 6 * i + 6]).ljust(6, b"\0")
        seq = SLEEP_BT_SEQ + record[0] * 4 + i
        for keys in telemetry_keys(seq, chunk, base):
            reps.append(bytes([0, 0]) + keys + bytes([0]))
    return reps


def test_telemetry_assembles_sleep_record():
    rec = bytes([7, 1, 0x01, 0x0D, 0x1E, 0xA5, 0x0E, 0x10, 0x27, 0, 0,
                 0x34, 0x12, 0x01, 0, 9])
    dec = TelemetryDecoder()
    got = [dec.feed(r) for r in _sleep_reports(rec)]
    assert all(g is None for g in got[:-1])
    assert got[-1] == SleepRecord(seq=7, mode=1, wake=1, pins=0x0D, rows=0x1E, cfg=0x0EA5,
                                  t_before=10000, t_after=0x11234, susp_irqs=9)


def test_telemetry_sleep_record_missing_chunk_is_not_returned():
    rec = bytes([3]) + bytes(15)
    reps = _sleep_reports(rec)
    dec = TelemetryDecoder()
    got = [dec.feed(r) for r in reps[:5] + reps[10:]]  # chunk 1 lost
    assert not any(isinstance(g, SleepRecord) for g in got)


def test_telemetry_listen_prints_sleep_record(env):
    rec = bytes([7, 2, 0x02, 0x0D, 0x1E, 0xA5, 0x0E]) + bytes(9)
    lis = FakeListener(reports=[(0.0, r) for r in _sleep_reports(rec)])
    t = [0.0]

    def sleep(s):
        t[0] += s

    def clock():
        t[0] += 0.1
        return t[0]

    s = cli.Session(bridge=FakeBridge(), listener_factory=lambda: lis, scan=nodes,
                    out=io.StringIO(), err=io.StringIO(), clock=clock, sleep=sleep,
                    config_dir="/nonexistent")
    from rfbridge import telemetry as tm
    _, out = env
    tm.listen(s, None, TLOG_BASE_DEF, out / "telemetry.csv", 5)
    text = s.out.getvalue()
    assert "sleep record seq 7" in text and "USB_RESUME" in text
    logs = list(out.glob("sleep-*.log"))
    assert logs and "seq 7" in logs[0].read_text()

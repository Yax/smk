"""Fakes of the Task 7 interfaces (device.Bridge, device.Listener) for the CLI tests.

No real device is ever opened: the CLI gets these through its injection points.
"""

from __future__ import annotations

from rfbridge import device as d
from rfbridge.protocol import BUF_SIZE, Op, Response, Status

BRIDGE_NODE = d.HidNode("/dev/hidraw10", d.BUS_USB, d.BRIDGE_VID, d.BRIDGE_PID,
                        "SINO WEALTH K530 Pro SMK", d.BRIDGE_IFACE)
BT_NODE = d.HidNode("/dev/hidraw3", d.BUS_BLUETOOTH, 0x258A, 0x0049, "K530 Pro BT", None,
                    ["/dev/input/event7"], ["/dev/input/event7"])


def nodes():
    return [BRIDGE_NODE, BT_NODE]


def pins_bytes(**lv) -> bytes:
    """PINS data with the given line levels (default: every line high)."""
    names = ("mot", "cs", "sck", "mosi", "miso", "ack", "cable", "charge")
    lvl = 0
    for i, n in enumerate(names):
        if lv.get(n, 1):
            lvl |= 1 << i
    lvl2 = (lv.get("miso_pullup", 0) << 2) | (lv.get("ack_pullup", 0) << 3)
    return bytes([lvl, lvl2, 0xA0, 0x00, 0x80, 0x00, 0x10, 0x10])


class FakeBridge:
    """Answers like the firmware. ``handler(bridge, op, params) -> (status, data)``
    overrides the default answers; return None from it to fall back to them."""

    def __init__(self, handler=None):
        self.handler = handler
        self.calls: list[tuple] = []  # ("load", bytes) or (Op, params)
        self.timeouts: list[float] = []
        self.opens: list[d.HidNode] = []
        self.closes = 0
        self.fail_next: list[BaseException] = []
        self.txbuf = bytearray(BUF_SIZE)
        self.rxbuf = bytearray(BUF_SIZE)
        self.pullup = {"miso": 0, "ack": 0}
        self._open = False

    @property
    def is_open(self) -> bool:
        return self._open

    def open(self, node):
        self.opens.append(node)
        self._open = True

    def close(self):
        self.closes += 1
        self._open = False

    def load(self, data: bytes):
        if not self._open:
            raise d.DeviceGone("fake: not open")
        data = bytes(data)
        self.calls.append(("load", data))
        self.txbuf[: len(data)] = data

    def ops(self):
        return [c[0] for c in self.calls]

    def transact(self, op, *params, timeout=d.DEFAULT_TIMEOUT):
        if not self._open:
            raise d.DeviceGone("fake: not open")
        if self.fail_next:
            raise self.fail_next.pop(0)
        op = Op(op)
        self.calls.append((op, params))
        self.timeouts.append(timeout)
        ans = self.handler(self, op, params) if self.handler else None
        if ans is None:
            ans = self.default(op, params)
        status, data = ans
        return Response(seq=1, status=Status(status), op=op, data=bytes(data))

    def default(self, op, params):
        if op == Op.PING:
            return Status.OK, bytes([1, 32]) + b"rfb"
        if op == Op.PULLUP:
            line = ("miso", "ack")[params[0]]
            self.pullup[line] = params[1]
        if op in (Op.PINS, Op.PULLUP, Op.DRIVE):
            return Status.OK, pins_bytes(miso_pullup=self.pullup["miso"],
                                         ack_pullup=self.pullup["ack"])
        if op == Op.LOAD:
            self.txbuf[params[0]: params[0] + 4] = bytes(params[1:5])
            return Status.OK, b""
        if op == Op.XFER:
            n = params[0]
            self.rxbuf[:n] = bytes([0xFF] * n)
            return Status.OK, bytes([1, 1]) + bytes(self.rxbuf[: min(n, 26)])
        if op == Op.FRAME:
            n = params[0]
            ln = n + 3
            self.rxbuf[:ln] = bytes([0xFF] * ln)
            return Status.OK, bytes([0, 1, ln, 0x00]) + bytes(self.rxbuf[: min(ln, 24)])
        if op == Op.RECV:
            c = params[0]
            self.rxbuf[:c] = bytes([0xFF] * c)
            return Status.OK, bytes([c]) + bytes(self.rxbuf[: min(c, 27)])
        if op == Op.RXREAD:
            off = params[0]
            return Status.OK, bytes(self.rxbuf[off: off + 28])
        if op == Op.WATCH:
            return Status.OK, bytes([0x03, 2, 0, 0xFF, 0xFF, 0, 0, 1, 0, 0x0C, 0x00])
        if op == Op.CONFIG:
            return Status.OK, bytes([0, 0, 3, 0, 100, 0, 200, 0, 0])
        if op == Op.LPD:
            return Status.OK, bytes([0x80, 0xFF, 7, 1])
        if op == Op.LPDLOG:
            if params[0] == 3:
                return Status.OK, bytes([1, 1, 0, 0, 0xFF, 0, 0, 0, 2, 0, 5, 6, 11, 0,
                                         1, 0, 7, 7, 7, 0, 0, 0, 0xFF, 0, 0, 0])
            if params[0] > 3:
                return Status.BAD_ARG, b""
            return Status.OK, bytes([1 if params[0] != 2 else 0, 3, 0, 5, 7, 0x40, 0x10, 6, 0,
                                     2, 0, 1, 0, 5, 6, 7, 7, 1, 0])
        if op == Op.P76:
            mode = params[0]
            if mode == 3:
                return Status.OK, bytes([3, 0, 0, params[1], params[2], params[3], 0, 0, 0])
            return Status.OK, bytes([2 if mode == 0xFF else mode, 1 if mode != 0 else 0, 0, 0, 0, 0, 0, 0, 0])
        if op == Op.TLOG:
            self.tlog = getattr(self, "tlog", None)
            if params[0] == 3:   # RECORDS: 10 records seq 0..9, 4 per answer
                seq = params[1] | params[2] << 8
                k = max(0, min(4, 10 - seq))
                recs = b"".join(bytes([15, 9, 8, 7, 3, 0x02] if i % 2 else [15] + [0xFF] * 4 + [0x02])
                                for i in range(k))
                return Status.OK, bytes([seq & 0xFF, seq >> 8, k]) + recs
            hdr = bytes([1 if params[0] in (1, 4, 5) else 0, params[4] if params[0] == 1 else 0,
                         params[3] if params[0] == 1 else 0, 100, 0, 10, 0, 0xE0, 0x01,
                         0xE8, 0x03, 0, 0, 0, 0, 0x68, 2, 0, 0, 0, 0, 6, 0xD0, 0x07, 50, 0])
            return Status.OK, hdr
        if op == Op.LEDS:
            return Status.OK, bytes([params[0], min(params[1], 255), params[0]])
        if op == Op.SLEEP:
            return self.sleep_default(params)
        if op == Op.INFO:
            return Status.OK, bytes.fromhex("A4E063C00F000088") + bytes(range(1, 21))
        return Status.BAD_OP, b""

    # SLEEP: a small model of the firmware (rfbridge_proto.h). Tests may set
    # sleep_records (16-byte records, oldest first) and sleep_total.
    sleep_cfg = bytes([1, 2, 0, 1, 0, 1, 1, 1, 1])  # packed 0x0EA5
    sleep_arm = 0
    sleep_records: list = []
    sleep_total = 0
    sleep_now = 1000  # 10 ms units

    def sleep_state(self) -> bytes:
        return bytes([self.sleep_arm, 0, len(self.sleep_records), self.sleep_total & 0xFF, 0,
                      *self.sleep_now.to_bytes(4, "little"), 0])

    def sleep_default(self, params):
        action = params[0]
        if action == 5:
            if params[1] != 0xFF:
                cfg = bytearray(self.sleep_cfg)
                cfg[params[1]] = params[2]
                self.sleep_cfg = bytes(cfg)
            return Status.OK, self.sleep_cfg
        if action == 6:
            held, idx = len(self.sleep_records), params[1]
            hdr = bytes([self.sleep_total & 0xFF, held, idx])
            return Status.OK, hdr + (bytes(self.sleep_records[idx]) if idx < held else b"")
        if action == 7:
            self.sleep_records = []
        if action == 2:
            self.sleep_arm = 1
        if action in (1, 4):
            self.sleep_arm = 0 if action == 1 else 3
        if action > 7:
            return Status.BAD_ARG, b""
        return Status.OK, self.sleep_state()


class FakeListener:
    """``reports``: list of (t, bytes), or an exception instance to raise.
    ``ready``: optional callable; while it returns False no report has arrived
    yet (read returns None), e.g. ``lambda: Op.FRAME in bridge.ops()`` for a
    report the BK3632 sends only after a frame."""

    def __init__(self, reports=(), grab_ok=True, has_events=True, ready=None):
        self.reports = list(reports)
        self.ready = ready
        self.grab_ok = grab_ok
        self.has_events = has_events
        self.grabbed = False
        self.opened: list[tuple] = []
        self.closed = 0
        self.reads: list[float] = []
        self.path = None
        self._open = False

    def open(self, node, grab=True):
        self.opened.append((node, grab))
        self.path = node.path
        if grab and not self.grab_ok:
            raise d.GrabFailed("EVIOCGRAB on /dev/input/event7 failed: busy")
        self._open = True
        self.grabbed = grab and self.has_events

    def read(self, timeout):
        self.reads.append(timeout)
        if not self.reports or (self.ready is not None and not self.ready()):
            return None
        r = self.reports.pop(0)
        if isinstance(r, BaseException):
            raise r
        return r

    def close(self):
        self.closed += 1
        self.grabbed = False
        self._open = False

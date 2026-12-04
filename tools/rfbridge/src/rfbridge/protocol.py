"""Wire protocol of the rfbridge image (feature reports 8 and 9 on interface 1).

The source of truth is the firmware header
``src/keyboards/redragon-k530-pro/layouts/rfbridge/rfbridge_proto.h``;
``tests/test_protocol.py`` checks that every constant here matches it.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import IntEnum

PROTO_VERSION = 1

REQ_ID = 8  # SET_REPORT(Feature) report ID
RESP_ID = 9  # GET_REPORT(Feature) report ID
REQ_LEN = 7  # bytes after the ID: [seq, op, p0..p4]
RESP_LEN = 32  # bytes after the ID: [seq, status, op, n, data[28]]
RESP_DATA_MAX = RESP_LEN - 4
REQ_PARAMS_MAX = REQ_LEN - 2
BUF_SIZE = 32  # txbuf / rxbuf size in the firmware

PINS_LEN = 8
CONFIG_LEN = 9

CFG_READ = 0xFF
CFG_US_MAX = 1000

WATCH_MS_MAX = 2000
WATCH_K_MAX = 6
WATCH_SATURATED = 0xFFFF  # edge counts and time stamps stop here

FRAME_MAGIC = 0xAA
FRAME_N_MAX = 29  # FRAME op: n = 1 + len(payload), 1..29


class Op(IntEnum):
    PING = 0x00
    PINS = 0x01
    PULLUP = 0x02
    LOAD = 0x03
    XFER = 0x04
    FRAME = 0x05
    RECV = 0x06
    DRIVE = 0x07
    WATCH = 0x08
    CONFIG = 0x09
    RXREAD = 0x0A


class Status(IntEnum):
    OK = 0
    BUSY = 1
    BAD_OP = 2
    BAD_ARG = 3


# DRIVE p0
LINES = {"mot": 0, "cs": 1, "sck": 2, "mosi": 3}
# PULLUP p0
PULLS = {"miso": 0, "ack": 1}
# CONFIG p0
CONFIG_KEYS = {
    "drive_mode": 0,
    "idle_mode": 1,
    "mot_cs_us": 2,
    "cs_first_us": 3,
    "query_read_us": 4,
    "sck_pad": 5,
}
DRIVE_MODES = {"opendrain": 0, "pushpull": 1}
IDLE_MODES = {"pullup": 0, "float": 1, "drive_high": 2}

# WATCH p2 mask bits, first_lvls bits and event pin numbers (bit index).
WATCH_LINES = ("miso", "ack", "mot")
WATCH_MASK = {name: 1 << i for i, name in enumerate(WATCH_LINES)}
WATCH_ALL = 0x07

# XFER p1 flags (bits above 0x0F are BAD_ARG)
XFER_MOT = 0x01
XFER_CS = 0x02
XFER_RELEASE = 0x04
XFER_CRITICAL = 0x08
# RECV p1 flags (bits above 0x01 are BAD_ARG)
RECV_SEND_FRAME = 0x01

# PINS lvl / lvl2 bits
PINS_LVL_BITS = ("mot", "cs", "sck", "mosi", "miso", "ack", "cable", "charge")
PINS_LVL2_BITS = ("k1a", "k1b", "miso_pullup", "ack_pullup")
PINS_REGS = ("P0CR", "P0PCR", "P4CR", "P4PCR", "P7CR", "P7PCR")


def _check_byte(name: str, value: int) -> int:
    if not isinstance(value, int) or not 0 <= value <= 0xFF:
        raise ValueError(f"{name} must be a byte (0..255), got {value!r}")
    return value


def encode_request(seq: int, op: Op | int, *params: int) -> bytes:
    """Return the 8-byte feature report (ID 8 + 7 bytes), params padded with 0."""
    if len(params) > REQ_PARAMS_MAX:
        raise ValueError(f"at most {REQ_PARAMS_MAX} params, got {len(params)}")
    _check_byte("seq", seq)
    _check_byte("op", int(op))
    for i, v in enumerate(params):
        _check_byte(f"p{i}", v)
    body = [seq, int(op), *params]
    body += [0] * (REQ_LEN - len(body))
    return bytes([REQ_ID, *body])


@dataclass(frozen=True)
class Response:
    seq: int
    status: Status | int  # an int only if the firmware sent an unknown value
    op: Op | int  # 0xFF after reset
    data: bytes


def _enum_or_int(enum: type[IntEnum], value: int):
    try:
        return enum(value)
    except ValueError:
        return value


def decode_response(buf: bytes) -> Response:
    """Decode a GET_REPORT buffer: 33 bytes with ID 9, or the 32 bytes after it."""
    buf = bytes(buf)
    if len(buf) == RESP_LEN + 1:
        if buf[0] != RESP_ID:
            raise ValueError(f"response report ID {buf[0]}, expected {RESP_ID}")
        buf = buf[1:]
    elif len(buf) != RESP_LEN:
        raise ValueError(f"response must be {RESP_LEN + 1} bytes with ID or {RESP_LEN} without, got {len(buf)}")
    seq, status, op, n = buf[0], buf[1], buf[2], buf[3]
    if n > RESP_DATA_MAX:
        raise ValueError(f"response n = {n} > {RESP_DATA_MAX}")
    return Response(seq, _enum_or_int(Status, status), _enum_or_int(Op, op), buf[4 : 4 + n])


def frame_checksum(prefix: bytes) -> int:
    """BK3632 frame checksum: 0x55 minus the sum of all previous bytes."""
    return (0x55 - sum(prefix)) & 0xFF


def build_frame(cmd: int, payload: bytes) -> bytes:
    """Return ``AA, n, cmd, payload..., chk`` with n = 1 + len(payload)."""
    _check_byte("cmd", cmd)
    payload = bytes(payload)
    n = 1 + len(payload)
    if n > FRAME_N_MAX:
        raise ValueError(f"payload too long: n = {n} > {FRAME_N_MAX}")
    prefix = bytes([FRAME_MAGIC, n, cmd]) + payload
    return prefix + bytes([frame_checksum(prefix)])


def _need(data: bytes, length: int, what: str) -> None:
    if len(data) < length:
        raise ValueError(f"{what} data needs {length} bytes, got {len(data)}")


def decode_pins(data: bytes) -> dict[str, int]:
    """Decode PINS / PULLUP / DRIVE data: line levels (0/1) and raw registers."""
    _need(data, PINS_LEN, "PINS")
    lvl, lvl2 = data[0], data[1]
    out = {name: (lvl >> i) & 1 for i, name in enumerate(PINS_LVL_BITS)}
    out.update({name: (lvl2 >> i) & 1 for i, name in enumerate(PINS_LVL2_BITS)})
    out.update(zip(PINS_REGS, data[2:PINS_LEN]))
    return out


def decode_config(data: bytes) -> dict[str, int]:
    """Decode CONFIG data: ``[drive_mode, idle_mode, mot_cs_us, cs_first_us,
    query_read_us (u16 LE each), sck_pad]``."""
    _need(data, CONFIG_LEN, "CONFIG")

    def u16(i: int) -> int:
        return data[i] | (data[i + 1] << 8)

    return {
        "drive_mode": data[0],
        "idle_mode": data[1],
        "mot_cs_us": u16(2),
        "cs_first_us": u16(4),
        "query_read_us": u16(6),
        "sck_pad": data[8],
    }


@dataclass(frozen=True)
class WatchEvent:
    line: str  # "miso", "ack" or "mot"
    t_10us: int  # time since the start of the watch, 10 us units

    @property
    def saturated(self) -> bool:
        return self.t_10us >= WATCH_SATURATED

    def time_str(self) -> str:
        ms = f"{self.t_10us / 100:.2f} ms"
        return f"≥ {ms}" if self.saturated else ms


@dataclass(frozen=True)
class WatchResult:
    first_levels: dict[str, int]  # only the watched lines
    edges: dict[str, int]  # 0xFFFF = saturated (≥ 65535)
    edges_saturated: dict[str, bool]
    events: list[WatchEvent]  # the first edges, in time order (at most 6)


def decode_watch(data: bytes, mask: int = WATCH_ALL) -> WatchResult:
    """Decode WATCH data. ``mask`` is the request's p2: the firmware reports
    first levels only for the watched lines, so the others are left out."""
    _need(data, 8, "WATCH")
    first = data[0]
    first_levels = {
        name: (first >> i) & 1 for i, name in enumerate(WATCH_LINES) if mask & (1 << i)
    }
    edges = {
        name: data[1 + 2 * i] | (data[2 + 2 * i] << 8) for i, name in enumerate(WATCH_LINES)
    }
    k = data[7]
    if k > WATCH_K_MAX:
        raise ValueError(f"WATCH k = {k} > {WATCH_K_MAX}")
    _need(data, 8 + 3 * k, "WATCH")
    events = []
    for j in range(k):
        pin, lo, hi = data[8 + 3 * j : 11 + 3 * j]
        if pin >= len(WATCH_LINES):
            raise ValueError(f"WATCH event {j}: unknown pin {pin}")
        events.append(WatchEvent(WATCH_LINES[pin], lo | (hi << 8)))
    return WatchResult(
        first_levels=first_levels,
        edges=edges,
        edges_saturated={name: v >= WATCH_SATURATED for name, v in edges.items()},
        events=events,
    )

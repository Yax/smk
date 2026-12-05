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

LPD_LEVELS = 16
LPD_LEN = 4
LPDLOG_LEN = 19
LPDLOG_PERIOD_MS = 100  # nominal; the firmware paces it with its main loop
LPDLOG_ACTIONS = {"read": 0, "start": 1, "stop": 2}
INFO_LEN = 28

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
    LPD = 0x0B
    LPDLOG = 0x0C
    INFO = 0x0D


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


# ------------------------------------------------------------------ LPD


def lpd_level_v(n: int) -> float:
    """LPD level n (0..15): 2.40 V + 0.15 V x n (SH68F90 LPDSEL)."""
    return round(2.40 + 0.15 * n, 2)


def lpd_k(mask: int) -> int:
    """Index of the lowest set bit of a sweep mask, 16 if none."""
    return next((n for n in range(LPD_LEVELS) if mask >> n & 1), LPD_LEVELS)


def lpd_monotonic(mask: int) -> bool:
    k = lpd_k(mask)
    return mask == ((0xFFFF << k) & 0xFFFF)


def lpd_range_str(k: int) -> str:
    """'VDD ≥ x V and < y V' for k (number of levels VDD is above)."""
    if k == 0:
        return f"VDD < {lpd_level_v(0):.2f} V"
    if k >= LPD_LEVELS:
        return f"VDD ≥ {lpd_level_v(LPD_LEVELS - 1):.2f} V"
    return f"VDD ≥ {lpd_level_v(k - 1):.2f} V and < {lpd_level_v(k):.2f} V"


@dataclass(frozen=True)
class LpdResult:
    mask: int
    k: int
    cable: int


def decode_lpd(data: bytes) -> LpdResult:
    _need(data, LPD_LEN, "LPD")
    return LpdResult(mask=data[0] | data[1] << 8, k=data[2], cable=data[3])


@dataclass(frozen=True)
class LpdLog:
    running: int
    count: int
    k_min: int  # 0xFF while there is no sample
    k_max: int
    last_mask: int
    last_k: int  # 0xFF before the first sample
    last_cable: int  # 0xFF before the first sample
    count_c0: int
    count_c1: int
    k_min_c0: int
    k_max_c0: int
    k_min_c1: int
    k_max_c1: int
    nonmono: int


def decode_lpdlog(data: bytes) -> LpdLog:
    _need(data, LPDLOG_LEN, "LPDLOG")

    def u16(i: int) -> int:
        return data[i] | (data[i + 1] << 8)

    return LpdLog(
        running=data[0], count=u16(1), k_min=data[3], k_max=data[4], last_mask=u16(5),
        last_k=data[7], last_cable=data[8], count_c0=u16(9), count_c1=u16(11),
        k_min_c0=data[13], k_max_c0=data[14], k_min_c1=data[15], k_max_c1=data[16],
        nonmono=u16(17),
    )


# ------------------------------------------------------------------ INFO

# (name, info block address, length), in INFO data order (smk sh68f90/diag_info.c).
INFO_FIELDS = (
    ("code_options_lo", 0x1006, 4),
    ("code_options_hi", 0x1100, 4),
    ("part_number", 0x1209, 5),
    ("id_code", 0x127B, 5),
    ("customer_id", 0x1000, 4),
    ("operation_number", 0x1004, 2),
    ("serial_number", 0x103C, 4),
)

LVR_LEVELS = {0: "4.1 V", 1: "3.7 V", 2: "2.8 V", 3: "2.1 V"}  # datasheet 8.11 OP_LVRLEVEL


def decode_info(data: bytes) -> dict[str, bytes]:
    _need(data, INFO_LEN, "INFO")
    out, off = {}, 0
    for name, _, ln in INFO_FIELDS:
        out[name] = bytes(data[off : off + ln])
        off += ln
    out["code_options"] = out["code_options_lo"] + out["code_options_hi"]
    return out


def decode_code_options(opt: bytes) -> dict[str, str]:
    """Decode the 8 code option bytes.

    The datasheet (8.11) gives the values, not the bit positions. The
    positions here are inferred from the E-YOOSO Z11 decode in smk
    docs/keyboards/nuphy-air60.md (``A4E063C00F000088``, fields listed MSB
    first per byte): byte 1 = LVREN b7, LVRLEVEL b6-5, SCM b4, OSC2SEL b3,
    IOV1 b2, IOV0 b1; byte 2 = OSC b3-0; byte 3 = WDT b3-0 (least sure).
    Treat them as a guess; the raw bytes are the record."""
    if len(opt) != 8:
        raise ValueError(f"code options are 8 bytes, got {len(opt)}")
    b1, b2, b3 = opt[1], opt[2], opt[3]
    lvren = b1 >> 7 & 1
    osc = b2 & 0x0F
    wdt = b3 & 0x0F
    return {
        "LVR": ("on" if lvren else "off") + f", level {LVR_LEVELS[b1 >> 5 & 3]}",
        "OSC2SEL": "24 MHz RC" if b1 >> 3 & 1 else "12 MHz RC",
        "IOV1 (P7.1-P7.4)": "VDDR 3.3 V" if b1 >> 2 & 1 else "VUSB",
        "IOV0 (P5.5/P5.6)": "VDDR 3.3 V" if b1 >> 1 & 1 else "VUSB",
        "OSC": f"{osc:04b} " + ("(128 kHz RC + 24 MHz RC)" if osc == 0b0011 else "(24 MHz RC)"),
        "WDT": f"{wdt:04b} " + ("(off)" if wdt == 0b0101 else "(on)"),
    }

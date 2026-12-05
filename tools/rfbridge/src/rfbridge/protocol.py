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
LPDLOG_LEN = 20
LPDLOG_LEN_V1 = 19  # before last_p76 (images without the P76 op)
LPDLOG_BKT_LEN = 26
LPDLOG_BUCKETS_N = 4
LPDLOG_PERIOD_MS = 100  # nominal; the firmware paces it with its main loop
LPDLOG_ACTIONS = {"read": 0, "start": 1, "stop": 2, "buckets": 3}

# P76 (P7.6 LDO_CTRL control)
P76_MODES = {"low": 0, "high": 1, "mirror": 2, "pulse": 3, "read": 0xFF}
P76_LEN = 9

# TLOG (time series + BT telemetry)
TLOG_ACTIONS = {"read": 0, "start": 1, "stop": 2, "records": 3, "btcfg": 4, "sample": 5,
                "probecfg": 6}
TLOG_FLAGS = {"bt": 0x01, "always": 0x02, "link_once": 0x04, "link_each": 0x08, "wake": 0x10}
TLOG_F_ALL = 0x1F
TLOG_RFLAGS = {"cable": 0x01, "p76": 0x02, "leds": 0x04, "pulse": 0x08, "bt": 0x10,
               "ack": 0x20, "nonmon": 0x40}
TLOG_CAP = 400
TLOG_REC_LEN = 6
TLOG_READ_MAX = 4
TLOG_HDR_LEN = 26
TLOG_PROBE_MAX = 200
TLOG_PERIOD_DEF = 100  # ticks
TLOG_BASE_DEF = 0x68
TLOG_BASE_MIN = 0x04
TLOG_BASE_MAX = 0xF0
TLOG_LINK_DEF = 2
TLOG_GAP_MS = 20
TLOG_MARK = 11
TLOG_FRAMES = 5
TLOG_BLANK_DEF = 2000  # ms
TLOG_BLANK_MAX = 5000
TLOG_MID_DEF = 50  # ms

# LEDS (LED drain)
LEDS_OFF = 0
LEDS_ON = 1
LEDS_LEN = 3
LEDS_BRIGHTNESS_MAX = 255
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
    P76 = 0x0E
    TLOG = 0x0F
    LEDS = 0x10


class Status(IntEnum):
    OK = 0
    BUSY = 1
    BAD_OP = 2
    BAD_ARG = 3
    POWER = 4  # LEDS on refused: on battery with P76 mode low (boost held off)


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
    last_p76: int = 0xFF  # P7.6 during the last sweep; 0xFF before it (or an older image)


def decode_lpdlog(data: bytes) -> LpdLog:
    _need(data, LPDLOG_LEN_V1, "LPDLOG")

    def u16(i: int) -> int:
        return data[i] | (data[i + 1] << 8)

    return LpdLog(
        running=data[0], count=u16(1), k_min=data[3], k_max=data[4], last_mask=u16(5),
        last_k=data[7], last_cable=data[8], count_c0=u16(9), count_c1=u16(11),
        k_min_c0=data[13], k_max_c0=data[14], k_min_c1=data[15], k_max_c1=data[16],
        nonmono=u16(17), last_p76=data[19] if len(data) > 19 else 0xFF,
    )


@dataclass(frozen=True)
class LpdBucket:
    cable: int
    p76: int
    count: int
    k_min: int  # 0xFF while empty
    k_max: int
    k_sum: int  # stops at 0xFFFF

    @property
    def k_mean(self) -> float | None:
        if not self.count or self.k_sum >= 0xFFFF:
            return None
        return self.k_sum / self.count


def decode_lpdlog_buckets(data: bytes) -> tuple[int, int, list[LpdBucket]]:
    """BUCKETS data -> (running, last_p76, buckets cable x 2 + p76)."""
    _need(data, LPDLOG_BKT_LEN, "LPDLOG buckets")
    out = []
    for b in range(LPDLOG_BUCKETS_N):
        o = 2 + 6 * b
        out.append(LpdBucket(cable=b >> 1, p76=b & 1, count=data[o] | data[o + 1] << 8,
                             k_min=data[o + 2], k_max=data[o + 3],
                             k_sum=data[o + 4] | data[o + 5] << 8))
    return data[0], data[1], out


# ------------------------------------------------------------------ P76


@dataclass(frozen=True)
class P76State:
    mode: int
    level: int
    cable: int
    low: int
    period: int
    count_left: int
    done: int
    tick: int

    @property
    def mode_name(self) -> str:
        return next((k for k, v in P76_MODES.items() if v == self.mode), f"mode {self.mode}")


def decode_p76(data: bytes) -> P76State:
    _need(data, P76_LEN, "P76")
    return P76State(mode=data[0], level=data[1], cable=data[2], low=data[3], period=data[4],
                    count_left=data[5], done=data[6] | data[7] << 8, tick=data[8])


# ------------------------------------------------------------------ TLOG


@dataclass(frozen=True)
class TlogHeader:
    running: int
    flags: int
    probe_ms: int
    period: int  # ticks
    total: int
    cap: int
    ticks: int
    next_in: int
    base: int
    link: int
    bursts: int
    acks: int
    rec_len: int
    blank_ms: int = 0
    mid_ms: int = 0

    @property
    def oldest(self) -> int:
        return max(0, self.total - self.cap)


def decode_tlog_header(data: bytes) -> TlogHeader:
    _need(data, TLOG_HDR_LEN, "TLOG")

    def u16(i: int) -> int:
        return data[i] | data[i + 1] << 8

    return TlogHeader(running=data[0], flags=data[1], probe_ms=data[2], period=u16(3),
                      total=u16(5), cap=u16(7), ticks=u16(9) | u16(11) << 16, next_in=u16(13),
                      base=data[15], link=data[16], bursts=u16(17), acks=u16(19),
                      rec_len=data[21], blank_ms=u16(22) if len(data) >= 24 else 0,
                      mid_ms=u16(24) if len(data) >= 26 else 0)


@dataclass(frozen=True)
class TlogRecord:
    seq: int
    k_now: int     # LPD k with P7.6 as driven
    k_lit: int     # always 0xFF: not measured (LEDs are never lit with the boost off)
    k_blank0: int  # LEDs blanked, then P7.6 = 0 for probe_ms
    k_blank50: int  # ... mid_ms after P7.6 = 0
    k_blank2: int  # ... blank_ms after P7.6 = 0
    rflags: int

    def flag(self, name: str) -> int:
        return 1 if self.rflags & TLOG_RFLAGS[name] else 0

    @property
    def ks(self) -> tuple[int, int, int, int, int]:
        return (self.k_now, self.k_lit, self.k_blank0, self.k_blank50, self.k_blank2)


K_FIELDS = ("k_now", "k_lit", "k_blank0", "k_blank50", "k_blank2")


def decode_tlog_records(data: bytes) -> list[TlogRecord]:
    _need(data, 3, "TLOG records")
    seq, k = data[0] | data[1] << 8, data[2]
    n = TLOG_REC_LEN
    _need(data, 3 + k * n, "TLOG records")
    return [TlogRecord(seq + i, *data[3 + n * i: 3 + n * (i + 1)]) for i in range(k)]


def telemetry_bytes(seq: int, rec) -> bytes:
    """The 10 telemetry bytes of one record: [seq u16, the 6 record bytes
    (k_now, k_lit, k_blank0, k_blank50, k_blank2, rflags), 0, chk]."""
    b = [seq & 0xFF, seq >> 8 & 0xFF, *rec, 0]
    c = 0x5A
    for x in b:
        c ^= x
    return bytes(b + [c])


def telemetry_keys(seq: int, rec, base: int = TLOG_BASE_DEF) -> list[bytes]:
    """The k1..k5 of the five telemetry key frames (as the firmware sends)."""
    b = telemetry_bytes(seq, rec)
    return [bytes([base + TLOG_MARK + f, base + (b[2 * f] >> 4), base + (b[2 * f] & 15),
                   base + (b[2 * f + 1] >> 4), base + (b[2 * f + 1] & 15)])
            for f in range(TLOG_FRAMES)]


def find_telemetry_keys(report: bytes, base: int = TLOG_BASE_DEF) -> tuple[int, bytes] | None:
    """(frame index 0..4, its two data bytes) if ``report`` (a raw input
    report from the wireless side) holds a telemetry key frame, else None.
    The five keys are searched at any offset (report ID and layout of the
    BLE report are not assumed)."""
    for o in range(len(report) - 4):
        f = report[o] - base - TLOG_MARK
        if not 0 <= f < TLOG_FRAMES:
            continue
        nib = [x - base for x in report[o + 1: o + 5]]
        if all(0 <= x < 16 for x in nib):
            return f, bytes([nib[0] << 4 | nib[1], nib[2] << 4 | nib[3]])
    return None


class TelemetryDecoder:
    """Feeds raw reports; returns a TlogRecord (or a ValueError text) when the
    five frames of one record are complete. A frame out of order restarts."""

    def __init__(self, base: int = TLOG_BASE_DEF):
        self.base = base
        self._parts: list[bytes] = []

    def feed(self, report: bytes) -> TlogRecord | str | None:
        hit = find_telemetry_keys(report, self.base)
        if hit is None:
            return None
        f, two = hit
        if f == 0:
            self._parts = [two]
        elif f == len(self._parts):
            self._parts.append(two)
        else:
            self._parts = []
            return f"frame {f} out of order"
        if len(self._parts) < TLOG_FRAMES:
            return None
        b, self._parts = b"".join(self._parts), []
        c = 0x5A
        for x in b[:-1]:
            c ^= x
        if c != b[-1]:
            return f"checksum mismatch in {b.hex()}"
        return TlogRecord(b[0] | b[1] << 8, *b[2:8])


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
